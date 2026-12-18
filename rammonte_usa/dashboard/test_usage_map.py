"""Admin usage map (where the app is being used), geo lookup, grouped nav."""

import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse

from videos.models import Video

from . import geo
from .models import ActivityLog


def make_user(username, password="pw12345678", **kwargs):
    return User.objects.create_user(username, password=password, **kwargs)


class GeoLookupTests(TestCase):
    def setUp(self):
        geo._lookup.cache_clear()
        self.factory = RequestFactory()

    def test_client_ip_prefers_forwarded_for(self):
        request = self.factory.get("/", HTTP_X_FORWARDED_FOR="203.0.113.9, 10.0.0.1")
        self.assertEqual(geo.client_ip(request), "203.0.113.9")

    def test_client_ip_prefers_first_public_hop(self):
        # A proxy that prepends its own private address must not hide the
        # real visitor behind it (that was yielding no country at all).
        request = self.factory.get(
            "/", HTTP_X_FORWARDED_FOR="192.168.1.1, 8.8.8.8, 10.0.0.1",
            REMOTE_ADDR="127.0.0.1",
        )
        self.assertEqual(geo.client_ip(request), "8.8.8.8")

    def test_client_ip_falls_back_to_remote_addr(self):
        request = self.factory.get("/", REMOTE_ADDR="198.51.100.4")
        self.assertEqual(geo.client_ip(request), "198.51.100.4")

    def test_client_ip_rejects_garbage(self):
        request = self.factory.get("/", REMOTE_ADDR="not-an-ip")
        self.assertIsNone(geo.client_ip(request))

    def test_private_ip_never_calls_the_lookup_service(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            self.assertEqual(
                geo.resolve_location("192.168.1.20"), ("", "Local network", "")
            )
            urlopen.assert_not_called()

    def test_public_ip_resolves_country(self):
        payload = json.dumps(
            {"status": "success", "country": "Senegal", "countryCode": "SN", "city": "Dakar"}
        ).encode()
        response = mock.MagicMock()
        response.read.return_value = payload
        response.__enter__.return_value = response
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(
                geo.resolve_location("8.8.8.8"), ("SN", "Senegal", "Dakar")
            )


class ActivityRecordTests(TestCase):
    def test_record_stores_resolved_location(self):
        user = make_user("root", is_staff=True, is_superuser=True)
        with mock.patch.object(
            geo, "location_for_request", return_value=("203.0.113.5", "SN", "Senegal", "Dakar")
        ):
            log = ActivityLog.record(
                kind=ActivityLog.KIND_VIEW, user=user, request=mock.Mock()
            )
        self.assertEqual(log.ip_address, "203.0.113.5")
        self.assertEqual(log.country_code, "SN")
        self.assertEqual(log.city, "Dakar")

    def test_record_without_request_leaves_location_blank(self):
        log = ActivityLog.record(kind=ActivityLog.KIND_AUDIO)
        self.assertIsNone(log.ip_address)
        self.assertEqual(log.country_code, "")

    def test_admin_sign_in_is_recorded(self):
        make_user("boss", is_staff=True, is_superuser=True)
        self.client.post(
            reverse("accounts:login"), {"username": "boss", "password": "pw12345678"}
        )
        log = ActivityLog.objects.filter(kind=ActivityLog.KIND_LOGIN).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.user.username, "boss")


class UsageMapTests(TestCase):
    def setUp(self):
        self.admin = make_user("root", is_staff=True, is_superuser=True)
        self.video = Video.objects.create(
            user=self.admin,
            title="Sample",
            file_id="videos/sample.mp4",
            video_url="https://example.com/sample.mp4",
        )
        ActivityLog.objects.create(
            kind=ActivityLog.KIND_VIEW, user=self.admin, video=self.video,
            country_code="SN", country_name="Senegal", city="Dakar",
        )
        ActivityLog.objects.create(
            kind=ActivityLog.KIND_AUDIO, user=self.admin, video=self.video,
            country_code="SN", country_name="Senegal", city="Dakar",
        )
        ActivityLog.objects.create(
            kind=ActivityLog.KIND_VIEW, user=self.admin, video=self.video,
            country_code="US", country_name="United States", city="New York",
        )

    def test_usage_page_shows_map_and_country_rows(self):
        self.client.login(username="root", password="pw12345678")
        response = self.client.get(reverse("dashboard:usage"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Where the app is being used")
        self.assertContains(response, 'id="usage-map"')
        # Exactly one map, always showing the whole world (never zoomed to the points).
        self.assertEqual(response.content.decode().count('id="usage-map"'), 1)
        self.assertContains(response, "minZoom: 2")
        self.assertNotContains(response, "fitBounds")
        # Leaflet is self-hosted first, then CDN fallbacks — never a silent blank box.
        self.assertContains(response, "vendor/leaflet/leaflet")
        self.assertContains(response, "cdnjs.cloudflare.com/ajax/libs/leaflet")
        # Self-hosted world landmass (no tile server) and permanent count
        # labels on the markers.
        self.assertContains(response, "vendor/world/land-110m")
        self.assertNotContains(response, "tile.openstreetmap.org")
        self.assertNotContains(response, "basemaps.cartocdn.com")
        self.assertContains(response, "bindTooltip")
        self.assertContains(response, "usage-map-label")
        self.assertContains(response, "cdn.jsdelivr.net/npm/leaflet")
        self.assertContains(response, "map could not be loaded")
        self.assertContains(response, "Senegal")
        self.assertContains(response, "United States")
        self.assertContains(response, "Dakar")

    def test_usage_page_hidden_from_members(self):
        make_user("member")
        self.client.login(username="member", password="pw12345678")
        response = self.client.get(reverse("dashboard:usage"))
        self.assertNotEqual(response.status_code, 200)


class GroupedNavTests(TestCase):
    def test_guest_sees_browse_dropdown_but_no_admin_menu(self):
        response = self.client.get(reverse("videos:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-dropdown")
        self.assertContains(response, "Browse")
        self.assertContains(response, "Playlists")
        self.assertNotContains(response, reverse("dashboard:categories"))

    def test_admin_sees_admin_dropdown_with_categories_and_usage(self):
        make_user("root", is_staff=True, is_superuser=True)
        self.client.login(username="root", password="pw12345678")
        response = self.client.get(reverse("videos:list"))
        self.assertContains(response, "Admin")
        self.assertContains(response, reverse("dashboard:categories"))
        self.assertContains(response, reverse("dashboard:usage"))

    def test_upload_page_links_to_category_creation(self):
        make_user("root", is_staff=True, is_superuser=True)
        self.client.login(username="root", password="pw12345678")
        response = self.client.get(reverse("videos:upload"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("dashboard:categories"))
        self.assertContains(response, "Add new category")
