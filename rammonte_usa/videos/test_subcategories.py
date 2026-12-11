"""Optional subcategories under every category: CRUD, assignment, filtering."""

from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Category, SubCategory, Video


def make_user(username, password="pw12345678", **kwargs):
    return User.objects.create_user(username, password=password, **kwargs)


def make_video(user, title="Video", **kwargs):
    defaults = {
        "file_id": "videos/sample.mp4",
        "video_url": "https://example.com/sample.mp4",
    }
    defaults.update(kwargs)
    return Video.objects.create(user=user, title=title, **defaults)


class SubCategoryModelTests(TestCase):
    def test_str_names_parent_and_subcategory(self):
        ziaara = SubCategory.objects.create(
            category=Category.objects.get(slug="mawlid"), name="Ziaara", slug="ziaara"
        )
        self.assertEqual(str(ziaara), "Mawlid — Ziaara")

    def test_same_slug_allowed_under_different_categories(self):
        mawlid = Category.objects.get(slug="mawlid")
        ur = Category.objects.get(slug="ur")
        SubCategory.objects.create(category=mawlid, name="2024", slug="2024")
        other = SubCategory.objects.create(category=ur, name="2024", slug="2024")
        self.assertEqual(other.category, ur)

    def test_assignment_is_optional(self):
        user = make_user("uploader")
        video = make_video(user)
        self.assertEqual(video.subcategories.count(), 0)


class DashboardSubCategoryTests(TestCase):
    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.mawlid = Category.objects.get(slug="mawlid")
        self.ur = Category.objects.get(slug="ur")

    def login_admin(self):
        self.client.login(username="root", password="pw12345678")

    def test_admin_creates_subcategory_under_any_category(self):
        self.login_admin()
        response = self.client.post(
            reverse("dashboard:subcategory_create"),
            {"category_id": str(self.ur.id), "name": "Ramadan 1997", "slug": "ramadan 1997", "order": "1"},
        )
        self.assertRedirects(response, reverse("dashboard:categories"))
        sub = SubCategory.objects.get(category=self.ur)
        self.assertEqual(sub.slug, "ramadan-1997")

    def test_duplicate_subcategory_in_same_category_rejected(self):
        SubCategory.objects.create(category=self.mawlid, name="Ziaara", slug="ziaara")
        self.login_admin()
        self.client.post(
            reverse("dashboard:subcategory_create"),
            {"category_id": str(self.mawlid.id), "name": "Ziaara", "slug": "ziaara"},
        )
        self.assertEqual(SubCategory.objects.filter(category=self.mawlid).count(), 1)

    def test_member_cannot_create_subcategory(self):
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        self.client.post(
            reverse("dashboard:subcategory_create"),
            {"category_id": str(self.mawlid.id), "name": "Nope", "slug": "nope"},
        )
        self.assertFalse(SubCategory.objects.filter(slug="nope").exists())

    def test_edit_page_moves_subcategory_to_another_category(self):
        sub = SubCategory.objects.create(
            category=self.mawlid, name="Ziaara", slug="ziaara"
        )
        self.login_admin()
        url = reverse("dashboard:subcategory_edit", args=[sub.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ziaara")
        response = self.client.post(
            url,
            {"category_id": str(self.ur.id), "name": "Ziaara Nights", "slug": "ziaara", "order": "2"},
        )
        self.assertRedirects(response, reverse("dashboard:categories"))
        sub.refresh_from_db()
        self.assertEqual((sub.category, sub.name, sub.order), (self.ur, "Ziaara Nights", 2))

    def test_member_cannot_open_edit_page(self):
        sub = SubCategory.objects.create(
            category=self.mawlid, name="Ziaara", slug="ziaara"
        )
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        response = self.client.get(reverse("dashboard:subcategory_edit", args=[sub.id]))
        self.assertNotEqual(response.status_code, 200)

    def test_delete_plain_and_ajax(self):
        sub = SubCategory.objects.create(
            category=self.mawlid, name="Ziaara", slug="ziaara"
        )
        self.login_admin()
        # AJAX path returns JSON.
        response = self.client.post(
            reverse("dashboard:subcategory_delete"),
            {"id": str(sub.id), "via": "ajax"},
        )
        self.assertTrue(response.json()["success"])
        self.assertFalse(SubCategory.objects.filter(id=sub.id).exists())

        sub2 = SubCategory.objects.create(
            category=self.mawlid, name="Khadr", slug="khadr"
        )
        # Plain form post redirects back to the list.
        response = self.client.post(
            reverse("dashboard:subcategory_delete"), {"id": str(sub2.id)}
        )
        self.assertRedirects(response, reverse("dashboard:categories"))
        self.assertFalse(SubCategory.objects.filter(id=sub2.id).exists())

    def test_categories_page_lists_subcategories(self):
        SubCategory.objects.create(
            category=self.mawlid, name="Ziaara", slug="ziaara"
        )
        self.login_admin()
        response = self.client.get(reverse("dashboard:categories"))
        self.assertContains(response, "Ziaara")
        self.assertContains(response, "Subcategories")


class SubCategoryAssignmentAndFilterTests(TestCase):
    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.client.login(username="root", password="pw12345678")
        mawlid = Category.objects.get(slug="mawlid")
        self.ziaara = SubCategory.objects.create(
            category=mawlid, name="Ziaara", slug="ziaara"
        )
        self.with_sub = make_video(self.admin, "Ziaara talk")
        self.with_sub.subcategories.add(self.ziaara)
        self.with_sub.categories.add(mawlid)
        self.without_sub = make_video(self.admin, "Plain Mawlid talk")
        self.without_sub.categories.add(mawlid)

    def test_edit_assigns_subcategory_and_adds_parent_automatically(self):
        video = make_video(self.admin, "Uncategorised")
        self.client.post(
            reverse("videos:edit", args=[video.id]),
            {
                "title": "Categorised by subcategory",
                "description": "",
                "subcategories": [str(self.ziaara.id)],
            },
        )
        video.refresh_from_db()
        self.assertEqual(list(video.subcategories.all()), [self.ziaara])
        self.assertEqual([c.slug for c in video.categories.all()], ["mawlid"])

    def test_filter_by_category_and_subcategory(self):
        response = self.client.get(
            reverse("videos:list"), {"category": "mawlid", "subcategory": "ziaara"}
        )
        titles = [v.title for v in response.context["videos"]]
        self.assertEqual(titles, ["Ziaara talk"])

    def test_filter_by_subcategory_alone(self):
        response = self.client.get(reverse("videos:subcategory", args=["ziaara"]))
        titles = [v.title for v in response.context["videos"]]
        self.assertEqual(titles, ["Ziaara talk"])

    def test_subcategory_chips_offered_under_selected_category(self):
        response = self.client.get(reverse("videos:list"), {"category": "mawlid"})
        self.assertContains(response, "Ziaara")
        self.assertContains(response, "subcategory=ziaara")
        # A category without subcategories shows no second filter bar.
        response = self.client.get(reverse("videos:list"), {"category": "ur"})
        self.assertNotContains(response, "subcategory-filters")

    def test_detail_page_shows_subcategory_chip(self):
        response = self.client.get(reverse("videos:detail", args=[self.with_sub.id]))
        self.assertContains(response, "Ziaara")
        self.assertContains(response, "subcategory=ziaara")


class BulkCategorizeTests(TestCase):
    """Dashboard bulk categorize for existing videos."""

    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.client.login(username="root", password="pw12345678")
        self.mawlid = Category.objects.get(slug="mawlid")
        self.ur = Category.objects.get(slug="ur")
        self.ziaara = SubCategory.objects.create(
            category=self.mawlid, name="Ziaara", slug="ziaara"
        )
        self.one = make_video(self.admin, "One")
        self.two = make_video(self.admin, "Two")
        self.three = make_video(self.admin, "Three")

    def bulk(self, ids, **extra):
        payload = {"video_ids": [str(i) for i in ids]}
        payload.update(extra)
        return self.client.post(reverse("dashboard:bulk_categorize"), payload)

    def test_add_category_and_subcategory_to_selected_only(self):
        response = self.bulk(
            [self.one.id, self.two.id],
            action="add",
            category_id=str(self.mawlid.id),
            subcategory_id=str(self.ziaara.id),
        )
        self.assertRedirects(response, reverse("dashboard:videos"))
        for video in (self.one, self.two):
            self.assertEqual([c.slug for c in video.categories.all()], ["mawlid"])
            self.assertEqual(list(video.subcategories.all()), [self.ziaara])
        self.assertEqual(self.three.categories.count(), 0)

    def test_replace_with_only_subcategory_adds_parent(self):
        self.one.categories.add(self.ur)
        self.bulk([self.one.id], action="replace", subcategory_id=str(self.ziaara.id))
        self.one.refresh_from_db()
        self.assertEqual([c.slug for c in self.one.categories.all()], ["mawlid"])
        self.assertEqual(list(self.one.subcategories.all()), [self.ziaara])

    def test_remove_subcategory_then_category(self):
        self.one.categories.add(self.mawlid)
        self.one.subcategories.add(self.ziaara)
        self.bulk([self.one.id], action="remove", subcategory_id=str(self.ziaara.id))
        self.assertEqual(self.one.subcategories.count(), 0)
        self.assertEqual([c.slug for c in self.one.categories.all()], ["mawlid"])

        self.one.subcategories.add(self.ziaara)
        self.bulk([self.one.id], action="remove", category_id=str(self.mawlid.id))
        self.assertEqual(self.one.categories.count(), 0)
        self.assertEqual(self.one.subcategories.count(), 0)

    def test_no_selection_changes_nothing(self):
        self.bulk([], action="add", category_id=str(self.mawlid.id))
        self.assertEqual(self.one.categories.count(), 0)

    def test_member_cannot_bulk_categorize(self):
        self.client.logout()
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        self.bulk([self.one.id], action="add", category_id=str(self.mawlid.id))
        self.assertEqual(self.one.categories.count(), 0)


class UploadCategorizationTests(TestCase):
    """Category/subcategory choices made on the upload form are kept."""

    def setUp(self):
        self.admin = make_user("uploader", is_staff=True, is_superuser=True)
        self.client.login(username="uploader", password="pw12345678")
        self.mawlid = Category.objects.get(slug="mawlid")
        self.ur = Category.objects.get(slug="ur")
        self.ziaara = SubCategory.objects.create(
            category=self.mawlid, name="Ziaara", slug="ziaara"
        )

    def audio_post(self, **extra):
        payload = {
            "media_type": "audio",
            "title": "Categorised upload",
            "description": "",
            "audio_file": SimpleUploadedFile(
                "talk.mp3", b"ID3\x03\x00fake", content_type="audio/mpeg"
            ),
        }
        payload.update(extra)
        return self.client.post(reverse("videos:upload_submit"), payload)

    @mock.patch("videos.views.get_duration", return_value=0.0)
    @mock.patch("videos.views.upload_audio")
    def test_upload_keeps_category_and_subcategory(self, upload_audio, _duration):
        upload_audio.return_value = {"path": "audio/talk.mp3", "url": ""}
        response = self.audio_post(
            categories=[str(self.ur.id)], subcategories=[str(self.ziaara.id)]
        )
        self.assertTrue(response.json()["success"])
        video = Video.objects.get()
        self.assertEqual(list(video.subcategories.all()), [self.ziaara])
        # The subcategory's parent (Mawlid) is added alongside the chosen UR.
        self.assertEqual(
            sorted(c.slug for c in video.categories.all()), ["mawlid", "ur"]
        )

    @mock.patch("videos.views.get_duration", return_value=0.0)
    @mock.patch("videos.views.upload_audio")
    def test_upload_without_categories_is_fine(self, upload_audio, _duration):
        upload_audio.return_value = {"path": "audio/talk.mp3", "url": ""}
        response = self.audio_post()
        self.assertTrue(response.json()["success"])
        video = Video.objects.get()
        self.assertEqual(video.categories.count(), 0)
        self.assertEqual(video.subcategories.count(), 0)
