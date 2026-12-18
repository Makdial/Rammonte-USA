"""Automatic translation of articles into the site's other languages.

Uses the same OpenAI setup as subtitle translation (``OPENAI_API_KEY`` +
``SUBTITLE_TRANSLATE_MODEL``; set ``BLOG_TRANSLATE_MODEL`` to override).
Translations are generated on demand: the first time a reader opens an
article in a language it has not been translated into yet, that one
language is translated and cached in the database, so switching languages
on the article page (or the site switcher) shows the translation
immediately from then on. Background scheduling (``schedule_article_translation``)
is kept for the admin Retranslate action and the backfill command.

Accuracy measures: temperature 0, a faithful-translation system prompt,
HTML structure/URLs preserved verbatim (only visible text is translated),
Arabic-script Quran/Hadith quotations left exactly as written, and the
result re-sanitized before storage. Machine translation is still machine
translation — administrators can preview any language before publishing
and use the Retranslate action after editing the original.
"""

import json
import logging
import threading

from django.conf import settings

from .models import Article

logger = logging.getLogger(__name__)

_inflight = set()
_inflight_lock = threading.Lock()

SYSTEM_PROMPT = (
    "You are a professional translator for an Islamic educational website. "
    "Translate the JSON object values faithfully and accurately into the "
    "target language, preserving the meaning, tone and religious "
    "terminology. Keep every HTML tag, attribute, URL and link target "
    "exactly unchanged and translate only the visible text. Leave "
    "Arabic-script Quranic and Hadith quotations exactly as they are "
    "written — do not translate or transliterate them. Respond with ONLY "
    "a JSON object with the same keys and translated string values."
)


def translations_enabled():
    return bool(getattr(settings, "OPENAI_API_KEY", ""))


def _target_language_name(code):
    return dict(settings.LANGUAGES).get(code, code)


def _translate_fields(article, target_language):
    import openai

    model = (
        getattr(settings, "BLOG_TRANSLATE_MODEL", "")
        or getattr(settings, "SUBTITLE_TRANSLATE_MODEL", "")
        or "gpt-4o-mini"
    )
    payload = {
        "title": article.title,
        "subtitle": article.subtitle,
        "excerpt": article.excerpt,
        "content": article.content,
        "references": article.references,
        "meta_description": article.meta_description,
    }
    client = openai.OpenAI(api_key=settings.OPENAI_API_KEY)
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Target language: {_target_language_name(target_language)} ({target_language}).\n"
                    + json.dumps(payload, ensure_ascii=False)
                ),
            },
        ],
    )
    raw = response.choices[0].message.content or ""
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("Translation response was not JSON.")
    data = json.loads(raw[start : end + 1])
    from .sanitize import sanitize_html

    return {
        "title": str(data.get("title") or "")[:200],
        "subtitle": str(data.get("subtitle") or "")[:300],
        "excerpt": str(data.get("excerpt") or "")[:400],
        "content": sanitize_html(str(data.get("content") or "")),
        "references": str(data.get("references") or ""),
        "meta_description": str(data.get("meta_description") or ""),
    }


def translate_article(article, *, force=False, languages=None):
    """Generate missing (or, with ``force``, fresh) translations.

    Returns how many languages were (re)generated. Silently does nothing
    when no translation provider is configured.
    """
    if not translations_enabled():
        logger.info("Article translation skipped for %s: no OPENAI_API_KEY.", article.pk)
        return 0
    targets = languages or [
        code for code, _name in Article.LANGUAGE_CHOICES if code != article.language
    ]
    translated = 0
    for language in targets:
        if not force and article.translations.filter(language=language).exists():
            continue
        try:
            data = _translate_fields(article, language)
        except Exception:  # noqa: BLE001 - one language failing must not block the rest
            logger.exception("Translating article %s to %s failed", article.pk, language)
            continue
        if not data["title"] and not data["content"]:
            continue
        article.translations.update_or_create(language=language, defaults=data)
        translated += 1
    return translated


def schedule_article_translation(article_id, *, force=False):
    """Translate in a background thread; returns False if already running."""
    with _inflight_lock:
        if article_id in _inflight:
            return False
        _inflight.add(article_id)

    def worker():
        try:
            article = Article.objects.get(pk=article_id)
            translate_article(article, force=force)
        except Article.DoesNotExist:
            pass
        except Exception:  # noqa: BLE001
            logger.exception("Background translation failed for article %s", article_id)
        finally:
            with _inflight_lock:
                _inflight.discard(article_id)

    threading.Thread(target=worker, daemon=True).start()
    return True

