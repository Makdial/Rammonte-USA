"""Ask DMWM: answers drawn from the site's own content.

The page mirrors fazakkirdmwm.com/ask/. When an AI key is configured
(OpenAI, or Puter via ``PUTER_AUTH_TOKEN``) the answer is generated from the
retrieved sources; without one, the answer is assembled from those same
sources so the feature still works and every claim carries its citation.
Visitors can rate an answer and suggest a correction, as on the live site.
"""

import json
import logging
import re

from django.conf import settings
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import get_language
from django.views.decorators.http import require_POST

from library.models import Book
from orators.models import Orator
from videos.models import SubtitleTrack, Video

from .models import AskFeedback, AskInteraction

logger = logging.getLogger(__name__)

SUGGESTED_QUESTIONS = [
    "Who is Serigne Cheikh Ahmad Tidiane Sy Al Maktoum?",
    "What are the main teachings of Serigne Moustapha Sy?",
    "Tell me about the speeches available on the site.",
    "Which books are available in the library?",
    "What do the books say about patience?",
]

# Function words (English/French) that carry no retrieval value.
STOPWORDS = {
    "about", "what", "which", "tell", "with", "from", "this", "that", "have",
    "does", "their", "there", "were", "will", "your", "site", "videos",
    "video", "books", "book", "available", "main", "please", "tell",
    "quels", "quelles", "quel", "quelle", "sont", "dans", "pour", "avec",
    "livres", "livre", "disponibles", "principaux", "principales",
    "enseignement", "enseignements",
}

_ORATOR_TOKENS = {
    "sy-al-maktoum": {"maktoum", "macthoum"},
    "moustapha-sy": {"moustapha"},
    "sy-capitaine": {"capitaine"},
}

_VTT_TIMESTAMP = re.compile(r"^\d{2}:\d{2}:\d{2}\.\d{3}.*$")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def _keywords(question):
    words = []
    for word in _WORD.findall(question.lower()):
        if len(word) >= 4 and word not in STOPWORDS and word not in words:
            words.append(word)
    return words


def _excerpt_around(text, keywords, width=170):
    """A window of ``text`` around the first keyword hit, whitespace-flattened."""
    flat = " ".join((text or "").split())
    lowered = flat.lower()
    for keyword in keywords:
        index = lowered.find(keyword)
        if index >= 0:
            start = max(0, index - width)
            end = min(len(flat), index + width)
            prefix = "…" if start else ""
            suffix = "…" if end < len(flat) else ""
            return f"{prefix}{flat[start:end]}{suffix}"
    return flat[: width * 2]


def _plain_vtt(content):
    lines = []
    for line in (content or "").splitlines():
        line = line.strip()
        if not line or line == "WEBVTT" or line.startswith("NOTE"):
            continue
        if _VTT_TIMESTAMP.match(line) or "-->" in line:
            continue
        lines.append(line)
    return " ".join(lines)


def _retrieve(question):
    """Site content relevant to the question, as citable sources."""
    keywords = _keywords(question)
    lowered = question.lower()
    sources = []

    for orator in Orator.objects.all():
        tokens = _ORATOR_TOKENS.get(orator.slug, set())
        if orator.name.lower() in lowered or any(
            token in lowered for token in tokens
        ):
            sources.append(
                {
                    "kind": "orator",
                    "title": orator.name,
                    "url": reverse("orators:detail", args=[orator.slug]),
                    "excerpt": orator.summary or orator.tagline,
                }
            )

    if keywords:
        clause = Q()
        for keyword in keywords:
            clause |= Q(title__icontains=keyword) | Q(description__icontains=keyword)
        for video in Video.objects.filter(clause).order_by("-views")[:5]:
            sources.append(
                {
                    "kind": "video",
                    "title": video.title,
                    "url": reverse("videos:detail", args=[video.id]),
                    "excerpt": (video.description or "")[:300],
                }
            )

        track_clause = Q()
        for keyword in keywords:
            track_clause |= Q(content__icontains=keyword)
        seen_videos = set()
        for track in (
            SubtitleTrack.objects.filter(track_clause)
            .select_related("video")
            .order_by("video__title")[:30]
        ):
            if track.video_id in seen_videos or len(seen_videos) >= 3:
                continue
            seen_videos.add(track.video_id)
            sources.append(
                {
                    "kind": "passage",
                    "title": track.video.title,
                    "url": reverse("videos:detail", args=[track.video_id]),
                    "excerpt": _excerpt_around(
                        _plain_vtt(track.content), keywords
                    ),
                }
            )

        book_clause = Q()
        for keyword in keywords:
            book_clause |= (
                Q(title__icontains=keyword)
                | Q(author__icontains=keyword)
                | Q(description__icontains=keyword)
                | Q(content__icontains=keyword)
            )
        for book in Book.objects.filter(is_public=True).filter(book_clause)[:3]:
            sources.append(
                {
                    "kind": "book",
                    "title": book.title,
                    "url": reverse("library:detail", args=[book.id]),
                    "excerpt": _excerpt_around(
                        book.content or book.description, keywords
                    ),
                }
            )

    return sources[:10], keywords


def _language_name(code):
    return dict(settings.LANGUAGES).get(code or "", "") or code or "the visitor's language"


def _ai_answer(question, language, history, sources):
    """Generate an answer with the configured AI back end, or "" if none."""
    context = "\n\n".join(
        f"[{index}] ({source['kind']}) {source['title']}: {source['excerpt']}"
        for index, source in enumerate(sources, start=1)
    )
    system = (
        "You are Ask DMWM, answering questions about Islam and the teachings "
        "preserved on the Fazakkir site, whose orators are Serigne Cheikh "
        "Ahmad Tidiane Sy Al Maktoum, Serigne Moustapha Sy and Serigne Cheikh "
        "Ahmad Tidiane Sy Capitaine. "
        f"Answer in {_language_name(language)}. "
        "Ground the answer only in the numbered sources below and cite them "
        "like [1], [2]. If the sources do not contain the answer, say so "
        "plainly and point the visitor to the orator profiles, videos or "
        "books instead of inventing facts. Be concise and warm.\n\n"
        f"Sources:\n{context or '(none retrieved)'}"
    )
    messages = [{"role": "system", "content": system}]
    for turn in history[-6:]:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        messages.append({"role": role, "content": str(turn.get("text") or "")[:1000]})
    messages.append({"role": "user", "content": question})

    token = (getattr(settings, "OPENAI_API_KEY", "") or "").strip()
    if token:
        try:
            import httpx

            response = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "model": getattr(settings, "ASK_MODEL", "") or "gpt-4o-mini",
                    "messages": messages,
                    "temperature": 0.2,
                },
                timeout=60,
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"].strip()
        except Exception:  # noqa: BLE001 - fall back to sourced excerpts
            logger.warning("Ask DMWM OpenAI call failed", exc_info=True)
            return ""

    token = (getattr(settings, "PUTER_AUTH_TOKEN", "") or "").strip()
    if token:
        try:
            from videos.transcription import (
                _puter_chat_request,
                _puter_message_text,
                puter_translate_model,
            )

            payload = _puter_chat_request(
                token,
                {
                    "messages": messages,
                    "model": puter_translate_model(),
                    "temperature": 0.2,
                },
            )
            return _puter_message_text(payload).strip()
        except Exception:  # noqa: BLE001 - fall back to sourced excerpts
            logger.warning("Ask DMWM Puter call failed", exc_info=True)
            return ""

    return ""


def _extractive_answer(sources):
    if not sources:
        return (
            "I could not find that in the site's videos, speeches or books. "
            "Try asking about Serigne Cheikh Ahmad Tidiane Sy Al Maktoum, "
            "Serigne Moustapha Sy or Serigne Cheikh Ahmad Tidiane Sy "
            "Capitaine, or browse the Orators, videos and Library pages."
        )
    lines = ["Here is what the site's own content says:"]
    for index, source in enumerate(sources, start=1):
        label = {
            "orator": "Orator",
            "video": "Video",
            "passage": "From the transcript of",
            "book": "Book",
        }.get(source["kind"], "Source")
        excerpt = " ".join((source["excerpt"] or "").split())
        lines.append("")
        lines.append(f"[{index}] {label}: {source['title']}")
        if excerpt:
            lines.append(excerpt)
    return "\n".join(lines)


def ask_page(request):
    return render(
        request,
        "ask/ask.html",
        {
            "orators": Orator.objects.all(),
            "suggested_questions": SUGGESTED_QUESTIONS,
            "initial_q": (request.GET.get("q") or "").strip()[:500],
            "current_language": get_language() or "",
            "languages": settings.LANGUAGES,
        },
    )


@require_POST
def ask_send(request):
    question = (request.POST.get("question") or "").strip()[:2000]
    if not question:
        return JsonResponse(
            {"success": False, "error": "Ask a question first."}, status=400
        )

    language = (request.POST.get("language") or "").strip()
    valid_languages = {code for code, _name in settings.LANGUAGES}
    if language not in valid_languages:
        language = ""

    try:
        history = json.loads(request.POST.get("history") or "[]")
        if not isinstance(history, list):
            history = []
    except (TypeError, ValueError):
        history = []

    sources, _keywords_found = _retrieve(question)
    answer = _ai_answer(question, language, history, sources) or _extractive_answer(
        sources
    )

    interaction = AskInteraction.objects.create(
        question=question,
        answer=answer,
        language=language,
        sources=sources,
        user=request.user if request.user.is_authenticated else None,
    )
    return JsonResponse(
        {
            "success": True,
            "interaction_id": interaction.id,
            "answer": answer,
            "sources": sources,
        }
    )


@require_POST
def ask_feedback(request):
    try:
        interaction = AskInteraction.objects.get(id=request.POST.get("interaction_id"))
    except (AskInteraction.DoesNotExist, TypeError, ValueError):
        return JsonResponse(
            {"success": False, "error": "Unknown answer."}, status=404
        )

    AskFeedback.objects.create(
        interaction=interaction,
        helpful=(request.POST.get("helpful") or "") in ("1", "true", "True", "yes"),
        comment=(request.POST.get("comment") or "").strip()[:2000],
        suggested_answer=(request.POST.get("suggested_answer") or "").strip()[:4000],
    )
    return JsonResponse({"success": True})
