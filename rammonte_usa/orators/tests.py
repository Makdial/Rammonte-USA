"""Orators pages, mirroring fazakkirdmwm.com/orators/."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from videos.models import Video

from .models import Orator


def make_user(username, password="pw12345678", **kwargs):
    return User.objects.create_user(username, password=password, **kwargs)


def make_video(user, title="Video", **kwargs):
    defaults = {
        "file_id": "videos/sample.mp4",
        "video_url": "https://example.com/sample.mp4",
    }
    defaults.update(kwargs)
    return Video.objects.create(user=user, title=title, **defaults)


class OratorSeedTests(TestCase):
    def test_three_prod_orators_seeded_in_order(self):
        slugs = list(Orator.objects.order_by("order").values_list("slug", flat=True))
        self.assertEqual(slugs, ["sy-al-maktoum", "moustapha-sy", "sy-capitaine"])

    def test_seeded_orator_has_bio_and_achievements(self):
        orator = Orator.objects.get(slug="moustapha-sy")
        self.assertTrue(orator.biography_paragraphs)
        self.assertTrue(orator.achievement_list)
        self.assertIn("wikipedia.org", orator.wikipedia_url)


class OratorPageTests(TestCase):
    def setUp(self):
        self.user = make_user("uploader")
        self.orator = Orator.objects.get(slug="moustapha-sy")
        self.video = make_video(self.user, "Serigne Moustapha Sy Diourbel 2000")
        self.orator.videos.add(self.video)

    def test_list_page_shows_orators_with_counts(self):
        response = self.client.get(reverse("orators:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Serigne Moustapha Sy")
        self.assertContains(response, "View profile")

    def test_detail_page_shows_assigned_videos(self):
        response = self.client.get(
            reverse("orators:detail", args=[self.orator.slug])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Serigne Moustapha Sy Diourbel 2000")
        self.assertContains(response, "About")
        self.assertEqual(response.context["video_count"], 1)

    def test_unknown_orator_404(self):
        response = self.client.get(reverse("orators:detail", args=["nobody"]))
        self.assertEqual(response.status_code, 404)
