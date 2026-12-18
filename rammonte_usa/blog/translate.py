"""Automatic translation of articles into the site's other languages.

Uses the same OpenAI setup as subtitle translation (``OPENAI_API_KEY`` +
``SUBTITLE_TRANSLATE_MODEL``; set ``BLOG_TRANSLATE_MODEL`` to override),
falling back to Google Translate's keyless web endpoint when no OpenAI key
is configured or the OpenAI call fails — so switching language always
produces a translation on a normally-connected server.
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
import re
import threading
import urllib.error
import urllib.parse
import urllib.request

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
    """On-demand translation is on unless explicitly disabled; the Google
    fallback needs no key, so absence of ``OPENAI_API_KEY`` no longer means
    "no translation" (which silently left articles in the original)."""
    return bool(getattr(settings, "BLOG_TRANSLATE_ENABLED", True))


def _openai_configured():
    return bool(getattr(settings, "OPENAI_API_KEY", ""))


def _target_language_name(code):
    return dict(settings.LANGUAGES).get(code, code)


def _translate_fields_openai(article, target_language):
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


GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_HTML_SEPARATOR = "\n⁂\n"


def _google_translate_text(text, source_language, target_language):
    """Translate one block of plain text via Google's keyless endpoint."""
    query = urllib.parse.urlencode(
        {
            "client": "gtx",
            "sl": source_language,
            "tl": target_language,
            "dt": "t",
            "q": text,
        }
    )
    request = urllib.request.Request(
        f"{GOOGLE_TRANSLATE_URL}?{query}",
        headers={"User-Agent": "Mozilla/5.0 DMWM-USA blog translation"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8", "ignore"))
    chunks = data[0] if data else []
    translated = "".join(chunk[0] for chunk in chunks if chunk and chunk[0])
    if not translated.strip():
        raise ValueError("Google Translate returned no text.")
    return translated


def _google_translate_html(content, source_language, target_language):
    """Translate only the text nodes of ``content``, preserving all markup."""
    parts = re.split(r"(<[^>]+>)", content or "")
    text_indexes = [
        i for i, part in enumerate(parts) if i % 2 == 0 and part.strip()
    ]
    if not text_indexes:
        return content or ""
    joined = _HTML_SEPARATOR.join(parts[i].strip() for i in text_indexes)
    translated_joined = _google_translate_text(
        joined, source_language, target_language
    )
    translated_parts = translated_joined.split(_HTML_SEPARATOR.strip())
    if len(translated_parts) != len(text_indexes):
        translated_parts = [
            _google_translate_text(parts[i], source_language, target_language)
            for i in text_indexes
        ]
    for index, translated in zip(text_indexes, translated_parts):
        leading = parts[index][: len(parts[index]) - len(parts[index].lstrip())]
        trailing = parts[index][len(parts[index].rstrip()) :]
        parts[index] = f"{leading}{translated.strip()}{trailing}"
    return "".join(parts)


def _translate_fields_google(article, target_language):
    from .sanitize import sanitize_html

    source = article.language

    def text(value):
        value = value or ""
        return _google_translate_text(value, source, target_language) if value.strip() else ""

    return {
        "title": text(article.title)[:200],
        "subtitle": text(article.subtitle)[:300],
        "excerpt": text(article.excerpt)[:400],
        "content": sanitize_html(
            _google_translate_html(article.content, source, target_language)
        ),
        "references": text(article.references),
        "meta_description": text(article.meta_description),
    }


def _translate_fields(article, target_language):
    """Best available provider: OpenAI when configured, else Google."""
    errors = []
    if _openai_configured():
        try:
            return _translate_fields_openai(article, target_language)
        except Exception as exc:  # noqa: BLE001 - fall through to Google
            logger.warning(
                "OpenAI article translation failed (%s); trying Google.", exc
            )
            errors.append(exc)
    try:
        return _translate_fields_google(article, target_language)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Google article translation failed: %s", exc)
        errors.append(exc)
    raise RuntimeError(f"All translation providers failed: {errors[-1]!r}")


def translate_article(article, *, force=False, languages=None):
    """Generate missing (or, with ``force``, fresh) translations.

    Returns how many languages were (re)generated. Does nothing only when
    article translation is explicitly disabled (``BLOG_TRANSLATE_ENABLED=0``).
    """
    if not translations_enabled():
        logger.info("Article translation skipped for %s: disabled by settings.", article.pk)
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

