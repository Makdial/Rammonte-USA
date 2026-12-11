"""Ascending/descending ordering of videos and audios (?sort=...)."""

from datetime import datetime, timezone as dt_timezone

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orators.models import Orator
from shorts.models import Short

from .models import Category, Video


def make_user(username, password="pw12345678", **kwargs):
    return User.objects.create_user(username, password=password, **kwargs)


def make_video(user, title, *, created, views, duration, position=0, **kwargs):
    defaults = {
        "file_id": f"videos/{title}.mp4",
        "video_url": "https://example.com/sample.mp4",
    }
    defaults.update(kwargs)
    video = Video.objects.create(
        user=user,
        title=title,
        views=views,
        duration_seconds=duration,
        position=position,
        **defaults,
    )
    Video.objects.filter(id=video.id).update(created_at=created)
    video.refresh_from_db()
    return video


def dt(year, month):
    return datetime(year, month, 1, tzinfo=dt_timezone.utc)


class VideoSortingTests(TestCase):
    def setUp(self):
        self.user = make_user("uploader")
        # Featured (home) order follows position; Charlie is audio-only to
        # prove audios sort in the same lists as videos.
        self.bravo = make_video(
            self.user, "Bravo talk", created=dt(2024, 1), views=10, duration=600, position=2
        )
        self.alpha = make_video(
            self.user, "Alpha talk", created=dt(2024, 6), views=100, duration=60, position=1
        )
        self.charlie = make_video(
            self.user,
            "Charlie audio",
            created=dt(2023, 1),
            views=50,
            duration=3600,
            position=0,
            media_type="audio",
            file_id="",
            video_url="",
            audio_file_id="audio/charlie.mp3",
            audio_url="https://example.com/charlie.mp3",
            audio_status="ready",
        )

    def titles(self, response):
        return [video.title for video in response.context["videos"]]

    def sorted_titles(self, sort):
        response = self.client.get(reverse("videos:list"), {"sort": sort})
        self.assertEqual(response.status_code, 200)
        return self.titles(response)

    def test_featured_is_the_default_home_order(self):
        response = self.client.get(reverse("videos:list"))
        self.assertEqual(
            self.titles(response), ["Charlie audio", "Alpha talk", "Bravo talk"]
        )

    def test_newest_and_oldest(self):
        self.assertEqual(
            self.sorted_titles("newest"), ["Alpha talk", "Bravo talk", "Charlie audio"]
        )
        self.assertEqual(
            self.sorted_titles("oldest"), ["Charlie audio", "Bravo talk", "Alpha talk"]
        )

    def test_most_and_least_viewed(self):
        self.assertEqual(
            self.sorted_titles("views_desc"),
            ["Alpha talk", "Charlie audio", "Bravo talk"],
        )
        self.assertEqual(
            self.sorted_titles("views_asc"),
            ["Bravo talk", "Charlie audio", "Alpha talk"],
        )

    def test_title_ascending_and_descending(self):
        self.assertEqual(
            self.sorted_titles("title_asc"),
            ["Alpha talk", "Bravo talk", "Charlie audio"],
        )
        self.assertEqual(
            self.sorted_titles("title_desc"),
            ["Charlie audio", "Bravo talk", "Alpha talk"],
        )

    def test_longest_and_shortest(self):
        self.assertEqual(
            self.sorted_titles("duration_desc"),
            ["Charlie audio", "Bravo talk", "Alpha talk"],
        )
        self.assertEqual(
            self.sorted_titles("duration_asc"),
            ["Alpha talk", "Bravo talk", "Charlie audio"],
        )

    def test_unknown_sort_falls_back_to_featured(self):
        self.assertEqual(
            self.sorted_titles("nonsense"),
            ["Charlie audio", "Alpha talk", "Bravo talk"],
        )

    def test_sort_combines_with_category_filter(self):
        mawlid = Category.objects.get(slug="mawlid")
        self.bravo.categories.add(mawlid)
        self.alpha.categories.add(mawlid)
        response = self.client.get(
            reverse("videos:list"), {"category": "mawlid", "sort": "title_desc"}
        )
        self.assertEqual(self.titles(response), ["Bravo talk", "Alpha talk"])

    def test_channel_page_sorts(self):
        response = self.client.get(
            reverse("videos:channel", args=["uploader"]), {"sort": "oldest"}
        )
        self.assertEqual(
            self.titles(response), ["Charlie audio", "Bravo talk", "Alpha talk"]
        )

    def test_search_page_sorts(self):
        response = self.client.get(
            reverse("videos:search"), {"q": "talk", "sort": "views_asc"}
        )
        self.assertEqual(self.titles(response), ["Bravo talk", "Alpha talk"])

    def test_trending_defaults_to_most_viewed_but_can_sort(self):
        response = self.client.get(reverse("videos:trending"))
        self.assertEqual(self.titles(response)[0], "Alpha talk")
        response = self.client.get(reverse("videos:trending"), {"sort": "oldest"})
        self.assertEqual(self.titles(response)[0], "Charlie audio")


class OratorAndDashboardSortingTests(TestCase):
    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.bravo = make_video(
            self.admin, "Bravo talk", created=dt(2024, 1), views=10, duration=600
        )
        self.alpha = make_video(
            self.admin, "Alpha talk", created=dt(2024, 6), views=100, duration=60
        )

    def test_orator_profile_sorts(self):
        orator = Orator.objects.get(slug="moustapha-sy")
        orator.videos.add(self.bravo, self.alpha)
        response = self.client.get(
            reverse("orators:detail", args=[orator.slug]), {"sort": "title_asc"}
        )
        titles = [video.title for video in response.context["videos"]]
        self.assertEqual(titles, ["Alpha talk", "Bravo talk"])

    def test_dashboard_videos_sort(self):
        self.client.login(username="root", password="pw12345678")
        response = self.client.get(
            reverse("dashboard:videos"), {"sort": "views_asc"}
        )
        self.assertEqual(response.status_code, 200)
        titles = [row["video"].title for row in response.context["rows"]]
        self.assertEqual(titles, ["Bravo talk", "Alpha talk"])


class ShortSortingTests(TestCase):
    def test_shorts_sort_without_duration_options(self):
        user = make_user("uploader")
        bravo = Short.objects.create(user=user, title="Bravo", views=5)
        alpha = Short.objects.create(user=user, title="Alpha", views=50)
        Short.objects.filter(id=bravo.id).update(created_at=dt(2024, 1))
        Short.objects.filter(id=alpha.id).update(created_at=dt(2024, 6))

        response = self.client.get(reverse("shorts:list"), {"sort": "views_asc"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [short.title for short in response.context["shorts"]], ["Bravo", "Alpha"]
        )
        option_values = [value for value, _label in response.context["sort_options"]]
        self.assertNotIn("duration_asc", option_values)
        self.assertIn("title_desc", option_values)
