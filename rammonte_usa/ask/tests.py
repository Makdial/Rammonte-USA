"""Ask DMWM page, sourced answers (no AI key needed), and feedback."""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from videos.models import Video

from .models import AskFeedback, AskInteraction


def make_user(username, password="pw12345678", **kwargs):
    return User.objects.create_user(username, password=password, **kwargs)


def make_video(user, title="Video", **kwargs):
    defaults = {
        "file_id": "videos/sample.mp4",
        "video_url": "https://example.com/sample.mp4",
    }
    defaults.update(kwargs)
    return Video.objects.create(user=user, title=title, **defaults)


@override_settings(OPENAI_API_KEY="", PUTER_AUTH_TOKEN="", ASK_MODEL="")
class AskDmwmTests(TestCase):
    def setUp(self):
        self.user = make_user("uploader")
        make_video(
            self.user,
            "Serigne Moustapha Sy talk on patience",
            description="A talk about patience and gratitude.",
        )

    def test_page_shows_suggested_questions(self):
        response = self.client.get(reverse("ask:page"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ask DMWM")
        self.assertContains(response, "Who is Serigne Cheikh Ahmad Tidiane Sy Al Maktoum?")

    def test_send_answers_with_sources(self):
        response = self.client.post(
            reverse("ask:send"),
            {
                "question": "What did Serigne Moustapha Sy teach about patience?",
                "language": "en",
                "history": "[]",
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertTrue(data["answer"])
        kinds = {source["kind"] for source in data["sources"]}
        self.assertTrue(kinds & {"orator", "video"})
        self.assertTrue(AskInteraction.objects.filter(id=data["interaction_id"]).exists())

    def test_send_empty_question_rejected(self):
        response = self.client.post(reverse("ask:send"), {"question": "  "})
        self.assertEqual(response.status_code, 400)

    def test_feedback_is_stored(self):
        interaction = AskInteraction.objects.create(question="Q?", answer="A.")
        response = self.client.post(
            reverse("ask:feedback"),
            {
                "interaction_id": str(interaction.id),
                "helpful": "0",
                "comment": "Incomplete.",
                "suggested_answer": "A fuller answer.",
            },
        )
        self.assertTrue(response.json()["success"])
        feedback = AskFeedback.objects.get(interaction=interaction)
        self.assertFalse(feedback.helpful)
        self.assertEqual(feedback.suggested_answer, "A fuller answer.")

    def test_feedback_unknown_interaction_404(self):
        response = self.client.post(
            reverse("ask:feedback"), {"interaction_id": "999999", "helpful": "1"}
        )
        self.assertEqual(response.status_code, 404)

    def test_history_payload_is_tolerated(self):
        # The send payload round-trips the client-side conversation as JSON.
        response = self.client.post(
            reverse("ask:send"),
            {
                "question": "Tell me about patience.",
                "history": json.dumps([{"role": "user", "text": "hi"}]),
            },
        )
        self.assertTrue(response.json()["success"])
