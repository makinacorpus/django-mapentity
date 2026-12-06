from datetime import datetime, timezone
from unittest import mock

from django.contrib.gis.geos import Point
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from freezegun import freeze_time

from mapentity.settings import app_settings
from test_project.test_app.models import DummyModel
from test_project.test_app.tests.factories import DummyModelFactory


class MVTCacheTest(TestCase):
    def setUp(self):
        self.cache = caches[app_settings["GEOJSON_LAYERS_CACHE_BACKEND"]]
        self.cache.clear()

    def test_mvt_spatial_cache_invalidation(self):
        """Test if MVT cache is only invalidated by objects inside the tile"""
        # Use zoom 10 where we can distinguish different tiles
        # Point(0, 0) is in tile (512, 512, 10)
        # Point(0.527, -0.176) is in tile (513, 512, 10)
        self.z, self.x, self.y = 10, 512, 512
        self.url = reverse(
            "test_app:dummymodel-drf-mvt",
            kwargs={"z": self.z, "x": self.x, "y": self.y},
        )

        with freeze_time(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)) as frozen:
            # Create object INSIDE tile (512, 512, 10)
            obj_in = DummyModelFactory.create(
                name="Inside", geom=Point(0, 0, srid=4326)
            )
            # Create object OUTSIDE tile (512, 512, 10), in tile (513, 512, 10)
            obj_out = DummyModelFactory.create(
                name="Outside", geom=Point(0.527, -0.176, srid=4326)
            )

            # First request to get initial ETag
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 200)
            self.assertIn("ETag", response)
            etag_initial = response["ETag"]

            # Request with If-None-Match should return 304
            response2 = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag_initial)
            self.assertEqual(response2.status_code, 304)

            # Update object OUTSIDE the tile
            frozen.tick(delta=2)
            obj_out.name = "Updated Outside"
            obj_out.save()

            # Request should still return 304 - cache should NOT be invalidated
            response3 = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag_initial)
            self.assertEqual(
                response3.status_code,
                304,
                "Cache should NOT be invalidated by update outside tile",
            )

            # Update object INSIDE the tile
            frozen.tick(delta=2)
            obj_in.name = "Updated Inside"
            obj_in.save()

            # Request should return 200 - cache SHOULD be invalidated
            response4 = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag_initial)
            self.assertEqual(
                response4.status_code,
                200,
                "Cache SHOULD be invalidated by update inside tile",
            )
            self.assertNotEqual(response4["ETag"], etag_initial)

    def test_mvt_cache_key_includes_coords(self):
        """Test if different tiles have different cache entries"""
        # Point(-90, 45) is in tile (0, 0, 1); Point(90, -45) is in tile (1, 1, 1)
        DummyModelFactory.create(name="NW", geom=Point(-90, 45, srid=4326))

        url1 = reverse("test_app:dummymodel-drf-mvt", kwargs={"z": 1, "x": 0, "y": 0})
        res1 = self.client.get(url1)
        self.assertEqual(res1.status_code, 200)

        url2 = reverse("test_app:dummymodel-drf-mvt", kwargs={"z": 1, "x": 1, "y": 1})
        res2 = self.client.get(url2)
        self.assertEqual(res2.status_code, 204)

        # Tile (0,0,1) contains the point while tile (1,1,1) is empty; they must not share cache entries
        self.assertNotEqual(res1.content, res2.content)
        self.assertEqual(res2.content, b"")
        self.assertNotEqual(res1.get("ETag"), res2.get("ETag"))

    def test_mvt_empty_tile_is_cached(self):
        """Empty tiles (HTTP 204) should be cached and avoid re-running tile generation."""
        url = reverse("test_app:dummymodel-drf-mvt", kwargs={"z": 5, "x": 0, "y": 0})
        res1 = self.client.get(url)
        self.assertEqual(res1.status_code, 204)
        self.assertEqual(res1.content, b"")

        with mock.patch(
            "test_project.test_app.layers.DummyLayer.get_tile"
        ) as mocked_get_tile:
            res2 = self.client.get(url)

        self.assertEqual(res2.status_code, 204)
        mocked_get_tile.assert_not_called()

    def test_mvt_invalid_coordinates_return_400_without_db_query(self):
        """Out-of-bounds (z, x, y) coordinates return HTTP 400 without querying the database."""
        url = reverse("test_app:dummymodel-drf-mvt", kwargs={"z": 2, "x": 99, "y": 0})
        with mock.patch.object(
            DummyModel, "latest_updated_with_count"
        ) as mocked_latest:
            response = self.client.get(url)

        self.assertEqual(response.status_code, 400)
        mocked_latest.assert_not_called()

    def test_mvt_request_avoids_duplicate_latest_updated_query(self):
        """Ensure mvt_etag and view_cache_response_content only compute latest_updated_with_count once per request."""
        DummyModelFactory.create(name="Inside", geom=Point(0, 0, srid=4326))
        url = reverse(
            "test_app:dummymodel-drf-mvt", kwargs={"z": 10, "x": 512, "y": 512}
        )

        original = DummyModel.latest_updated_with_count
        with mock.patch.object(
            DummyModel,
            "latest_updated_with_count",
            wraps=original,
        ) as mocked_latest:
            response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mocked_latest.call_count, 1)
