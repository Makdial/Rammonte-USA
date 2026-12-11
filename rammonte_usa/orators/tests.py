"""Orators pages, mirroring fazakkirdmwm.com/orators/."""

from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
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


class OratorNameOnCardTests(TestCase):
    """The orator's name is visible on the video card."""

    def setUp(self):
        self.user = make_user("uploader")
        self.orator = Orator.objects.get(slug="moustapha-sy")
        self.assigned = make_video(self.user, "Diourbel talk")
        self.assigned.orators.add(self.orator)
        self.unassigned = make_video(self.user, "Anonymous talk")

    def test_home_card_shows_orator_name_once(self):
        response = self.client.get(reverse("videos:list"))
        self.assertContains(response, "Serigne Moustapha Sy", count=1)
        self.assertContains(response, "/orators/moustapha-sy/")

    def test_channel_and_search_cards_show_orator_name(self):
        channel = self.client.get(reverse("videos:channel", args=["uploader"]))
        self.assertContains(channel, "Serigne Moustapha Sy")
        search = self.client.get(reverse("videos:search"), {"q": "Diourbel"})
        self.assertContains(search, "Serigne Moustapha Sy")


class DashboardOratorTests(TestCase):
    """Admins can add, edit and delete orators from the dashboard."""

    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.video = make_video(self.admin, "Linked talk")

    def login_admin(self):
        self.client.login(username="root", password="pw12345678")

    def test_admin_creates_orator(self):
        self.login_admin()
        response = self.client.post(
            reverse("dashboard:orators"),
            {
                "name": "New Speaker",
                "slug": "new speaker",
                "tagline": "A voice",
                "order": "5",
            },
        )
        self.assertRedirects(response, reverse("dashboard:orators"))
        orator = Orator.objects.get(name="New Speaker")
        self.assertEqual(orator.slug, "new-speaker")
        self.assertEqual(orator.order, 5)

    def test_member_cannot_create_orator(self):
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        self.client.post(
            reverse("dashboard:orators"), {"name": "Sneaky", "slug": "sneaky"}
        )
        self.assertFalse(Orator.objects.filter(slug="sneaky").exists())

    def test_admin_edits_orator_on_its_page(self):
        orator = Orator.objects.get(slug="sy-capitaine")
        self.login_admin()
        url = reverse("dashboard:orator_edit", args=[orator.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, orator.name)
        response = self.client.post(
            url,
            {"name": orator.name, "slug": orator.slug, "tagline": "Updated tagline", "order": "9"},
        )
        self.assertRedirects(response, reverse("dashboard:orators"))
        orator.refresh_from_db()
        self.assertEqual((orator.tagline, orator.order), ("Updated tagline", 9))

    def test_edit_by_writing_names_creates_new_orator(self):
        self.login_admin()
        video = make_video(self.admin, "Talk")
        self.client.post(
            reverse("videos:edit", args=[video.id]),
            {
                "title": "Talk",
                "description": "",
                "orators": "Serigne Moustapha Sy, Brand New Speaker",
            },
        )
        names = sorted(video.orators.values_list("name", flat=True))
        self.assertEqual(names, ["Brand New Speaker", "Serigne Moustapha Sy"])
        created = Orator.objects.get(name="Brand New Speaker")
        self.assertEqual(created.slug, "brand-new-speaker")

    def test_written_name_reuses_existing_orator_case_insensitively(self):
        self.login_admin()
        video = make_video(self.admin, "Talk")
        before = Orator.objects.count()
        self.client.post(
            reverse("videos:edit", args=[video.id]),
            {
                "title": "Talk",
                "description": "",
                "orators": "serigne moustapha sy\nSERIGNE MOUSTAPHA SY",
            },
        )
        self.assertEqual(Orator.objects.count(), before)
        self.assertEqual(video.orators.count(), 1)

    def test_clearing_orator_names_unlinks_them(self):
        self.login_admin()
        video = make_video(self.admin, "Talk")
        video.orators.add(Orator.objects.get(slug="moustapha-sy"))
        self.client.post(
            reverse("videos:edit", args=[video.id]),
            {"title": "Talk", "description": "", "orators": ""},
        )
        self.assertEqual(video.orators.count(), 0)

    def test_upload_page_suggests_existing_orator_names(self):
        self.login_admin()
        response = self.client.get(reverse("videos:upload"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="orator-names"')
        self.assertContains(response, 'value="Serigne Moustapha Sy"')

    @mock.patch("videos.views.get_duration", return_value=0.0)
    @mock.patch("videos.views.upload_audio")
    def test_upload_by_writing_a_new_orator_name(self, upload_audio, _duration):
        self.login_admin()
        upload_audio.return_value = {"path": "audio/talk.mp3", "url": ""}
        response = self.client.post(
            reverse("videos:upload_submit"),
            {
                "media_type": "audio",
                "title": "Written orator upload",
                "description": "",
                "orators": "Written Speaker",
                "audio_file": SimpleUploadedFile(
                    "talk.mp3", b"ID3\x03\x00fake", content_type="audio/mpeg"
                ),
            },
        )
        self.assertTrue(response.json()["success"])
        video = Video.objects.get(title="Written orator upload")
        self.assertEqual([o.name for o in video.orators.all()], ["Written Speaker"])

    def test_admin_deletes_orator_but_keeps_video(self):
        orator = Orator.objects.get(slug="moustapha-sy")
        self.video.orators.add(orator)
        self.login_admin()
        response = self.client.post(
            reverse("dashboard:orator_delete"), {"id": str(orator.id)}
        )
        self.assertRedirects(response, reverse("dashboard:orators"))
        self.assertFalse(Orator.objects.filter(id=orator.id).exists())
        self.assertTrue(Video.objects.filter(id=self.video.id).exists())
        self.assertEqual(self.video.orators.count(), 0)
