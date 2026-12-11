"""Categories as on fazakkirdmwm.com: seeding, filtering, assignment, dashboard CRUD."""

from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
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
            reverse("dashboard:delete_category"),
            {"id": str(self.mawlid.id), "via": "ajax"},
        )
        self.assertTrue(response.json()["success"])
        self.assertFalse(Category.objects.filter(slug="mawlid").exists())
        self.assertTrue(Video.objects.filter(id=self.video.id).exists())
        self.assertEqual(self.video.categories.count(), 0)


class RestoreDefaultCategoriesTests(TestCase):
    """Bringing the same Fazakkir categories back after they were removed."""

    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)

    def test_seed_defaults_recreates_missing_ones(self):
        Category.objects.filter(slug__in=["mawlid", "conferences"]).delete()
        created, existing = Category.seed_defaults()
        self.assertEqual((created, existing), (2, 6))
        conferences = Category.objects.get(slug="conferences")
        self.assertEqual((conferences.name, conferences.order), ("Conferences", 7))
        # Idempotent: a second run recreates nothing.
        self.assertEqual(Category.seed_defaults(), (0, 8))

    def test_seed_defaults_keeps_custom_categories_and_names(self):
        custom = Category.objects.create(name="My Talks", slug="my-talks", order=42)
        mawlid = Category.objects.get(slug="mawlid")
        mawlid.name = "Mawlid Renamed"
        mawlid.order = 99
        mawlid.save(update_fields=["name", "order"])

        Category.seed_defaults()

        self.assertTrue(Category.objects.filter(id=custom.id).exists())
        mawlid.refresh_from_db()
        self.assertEqual(mawlid.name, "Mawlid Renamed")  # admin's name kept
        self.assertEqual(mawlid.order, 1)  # published order put back

    def test_dashboard_restore_button_brings_them_back(self):
        Category.objects.filter(slug__in=["ur", "eveil"]).delete()
        self.client.login(username="root", password="pw12345678")
        response = self.client.post(reverse("dashboard:restore_default_categories"))
        self.assertRedirects(response, reverse("dashboard:categories"))
        for slug in ("ur", "eveil"):
            self.assertTrue(Category.objects.filter(slug=slug).exists(), slug)

    def test_member_cannot_restore_defaults(self):
        Category.objects.filter(slug="ur").delete()
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        self.client.post(reverse("dashboard:restore_default_categories"))
        self.assertFalse(Category.objects.filter(slug="ur").exists())

    def test_categories_page_offers_restore_to_admins(self):
        self.client.login(username="root", password="pw12345678")
        response = self.client.get(reverse("dashboard:categories"))
        self.assertContains(response, "Restore the default Fazakkir categories")

    def test_seedcategories_command(self):
        Category.objects.filter(slug="eveil").delete()
        out = StringIO()
        call_command("seedcategories", stdout=out)
        self.assertTrue(Category.objects.filter(slug="eveil").exists())
        self.assertIn("Restored 1", out.getvalue())


class CategoryEditPageTests(TestCase):
    """The dedicated edit page and the no-JavaScript delete form."""

    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.category = Category.objects.get(slug="mawlid")

    def test_edit_page_prefilled_for_admin(self):
        self.client.login(username="root", password="pw12345678")
        response = self.client.get(
            reverse("dashboard:category_edit", args=[self.category.id])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mawlid")
        self.assertContains(response, "Save category")

    def test_edit_page_saves_changes(self):
        self.client.login(username="root", password="pw12345678")
        response = self.client.post(
            reverse("dashboard:category_edit", args=[self.category.id]),
            {
                "name": "Mawlid Night",
                "slug": "mawlid night",
                "description": "Evening talks",
                "order": "3",
            },
        )
        self.assertRedirects(response, reverse("dashboard:categories"))
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Mawlid Night")
        self.assertEqual(self.category.slug, "mawlid-night")
        self.assertEqual(self.category.order, 3)

    def test_member_cannot_open_or_save_edit_page(self):
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        url = reverse("dashboard:category_edit", args=[self.category.id])
        self.assertNotEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"name": "Hacked", "slug": "hacked", "order": "1"})
        self.category.refresh_from_db()
        self.assertEqual(self.category.name, "Mawlid")

    def test_plain_form_delete_redirects_and_deletes(self):
        self.client.login(username="root", password="pw12345678")
        response = self.client.post(
            reverse("dashboard:delete_category"), {"id": str(self.category.id)}
        )
        self.assertRedirects(response, reverse("dashboard:categories"))
        self.assertFalse(Category.objects.filter(id=self.category.id).exists())

    def test_member_cannot_delete(self):
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        self.client.post(
            reverse("dashboard:delete_category"), {"id": str(self.category.id)}
        )
        self.assertTrue(Category.objects.filter(id=self.category.id).exists())
