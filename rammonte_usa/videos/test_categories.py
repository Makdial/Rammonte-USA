"""Categories as on fazakkirdmwm.com: seeding, filtering, assignment, dashboard CRUD."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orators.models import Orator

from .models import Category, Video


def make_user(username, password="pw12345678", **kwargs):
    return User.objects.create_user(username, password=password, **kwargs)


def make_video(user, title="Video", **kwargs):
    defaults = {
        "file_id": "videos/sample.mp4",
        "video_url": "https://example.com/sample.mp4",
    }
    defaults.update(kwargs)
    return Video.objects.create(user=user, title=title, **defaults)


EXPECTED_CATEGORIES = [
    ("Mawlid", "mawlid"),
    ("UR", "ur"),
    ("Eveil", "eveil"),
    ("Nafar Ndund", "nafar-ndund"),
    ("Unicite de Dieu", "unicite-de-dieu"),
    ("Yawmoul Mourchid", "yawmoul-mourchid"),
    ("Conferences", "conferences"),
    ("Extraits < 30 mns", "extraits-30-mns"),
]


class CategorySeedTests(TestCase):
    def test_default_categories_match_fazakkirdmwm(self):
        categories = list(Category.objects.order_by("order").values_list("name", "slug"))
        self.assertEqual(categories, EXPECTED_CATEGORIES)


class CategoryFilterTests(TestCase):
    def setUp(self):
        self.user = make_user("uploader")
        self.mawlid = Category.objects.get(slug="mawlid")
        self.ur = Category.objects.get(slug="ur")
        self.mawlid_video = make_video(self.user, "Mawlid talk")
        self.mawlid_video.categories.add(self.mawlid)
        self.ur_video = make_video(self.user, "UR talk")
        self.ur_video.categories.add(self.ur)

    def test_query_param_filter(self):
        response = self.client.get(reverse("videos:list") + "?category=mawlid")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mawlid talk")
        self.assertNotContains(response, "UR talk")

    def test_category_url_filter(self):
        response = self.client.get(reverse("videos:category", args=["ur"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "UR talk")
        self.assertNotContains(response, "Mawlid talk")

    def test_filter_bar_lists_all_categories(self):
        response = self.client.get(reverse("videos:list"))
        for name, _slug in EXPECTED_CATEGORIES:
            # "Extraits < 30 mns" is HTML-escaped in the filter bar.
            self.assertContains(response, name.replace("<", "&lt;"))

    def test_detail_page_shows_category_chip(self):
        response = self.client.get(reverse("videos:detail", args=[self.mawlid_video.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mawlid")


class CategoryAssignmentTests(TestCase):
    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.client.login(username="root", password="pw12345678")
        self.video = make_video(self.admin, "Uncategorised")

    def test_edit_form_assigns_categories_and_orators(self):
        mawlid = Category.objects.get(slug="mawlid")
        orator = Orator.objects.get(slug="moustapha-sy")
        response = self.client.post(
            reverse("videos:edit", args=[self.video.id]),
            {
                "title": "Now categorised",
                "description": "",
                "categories": [str(mawlid.id)],
                "orators": [str(orator.id)],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(self.video.categories.all()), [mawlid])
        self.assertEqual(list(self.video.orators.all()), [orator])


class DashboardCategoryTests(TestCase):
    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.member = make_user("member")
        self.video = make_video(self.admin, "Categorised video")
        self.mawlid = Category.objects.get(slug="mawlid")
        self.video.categories.add(self.mawlid)

    def login_admin(self):
        self.client.login(username="root", password="pw12345678")

    def test_member_cannot_open_categories_page(self):
        self.client.login(username="member", password="pw12345678")
        response = self.client.get(reverse("dashboard:categories"))
        self.assertNotEqual(response.status_code, 200)

    def test_admin_sees_categories_page(self):
        self.login_admin()
        response = self.client.get(reverse("dashboard:categories"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mawlid")

    def test_admin_creates_category(self):
        self.login_admin()
        response = self.client.post(
            reverse("dashboard:categories"),
            {"name": "New Talks", "slug": "new talks", "description": "d", "order": "9"},
        )
        self.assertRedirects(response, reverse("dashboard:categories"))
        category = Category.objects.get(name="New Talks")
        self.assertEqual(category.slug, "new-talks")
        self.assertEqual(category.order, 9)

    def test_admin_edits_category(self):
        self.login_admin()
        self.client.post(
            reverse("dashboard:categories"),
            {
                "id": str(self.mawlid.id),
                "name": "Mawlid Updated",
                "slug": "mawlid",
                "description": "",
                "order": "1",
            },
        )
        self.mawlid.refresh_from_db()
        self.assertEqual(self.mawlid.name, "Mawlid Updated")

    def test_member_cannot_create_category(self):
        self.client.login(username="member", password="pw12345678")
        self.client.post(
            reverse("dashboard:categories"),
            {"name": "Sneaky", "slug": "sneaky", "description": "", "order": "9"},
        )
        self.assertFalse(Category.objects.filter(slug="sneaky").exists())

    def test_admin_deletes_category_but_keeps_video(self):
        self.login_admin()
        response = self.client.post(
            reverse("dashboard:delete_category"), {"id": str(self.mawlid.id)}
        )
        self.assertTrue(response.json()["success"])
        self.assertFalse(Category.objects.filter(slug="mawlid").exists())
        self.assertTrue(Video.objects.filter(id=self.video.id).exists())
        self.assertEqual(self.video.categories.count(), 0)
