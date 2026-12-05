from unittest import mock

import mapbox_vector_tile
from django.contrib.gis.geos import LineString, Point, Polygon
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from vectortiles.backends.postgis.functions import TileEnvelope

from mapentity.layers import MapEntityVectorLayer
from mapentity.settings import app_settings
from mapentity.views.api import MapEntityViewSet
from test_project.test_app.models import City, DummyModel, Road
from test_project.test_app.tests.factories import DummyModelFactory
from test_project.test_shapes.models import (
    MultiPointModel,
    SingleLineStringModel,
    SinglePointModel,
    SinglePolygonModel,
)


class MapEntityVectorLayerTestCase(TestCase):
    def test_defaults(self):
        layer = MapEntityVectorLayer(model=Road, id="road")
        self.assertEqual(layer.get_id_field(), "id")
        self.assertEqual(layer.simplify_tolerance, 2)
        self.assertEqual(layer.simplify_max_zoom, 12)
        self.assertTrue(layer.clear_ordering)

    def test_simplify_tolerance_applied_below_max_zoom_for_lines_and_polygons(self):
        for model in (Road, City, SingleLineStringModel, SinglePolygonModel):
            layer = MapEntityVectorLayer(model=model, id=model.__name__.lower())
            self.assertAlmostEqual(
                layer.get_simplify_tolerance(5),
                layer.get_tile_resolution(5) * 2,
            )
            self.assertAlmostEqual(
                layer.get_simplify_tolerance(11),
                layer.get_tile_resolution(11) * 2,
            )
            self.assertIsNone(layer.get_simplify_tolerance(12))
            self.assertIsNone(layer.get_simplify_tolerance(16))

    def test_simplify_tolerance_skipped_for_point_models(self):
        for model in (DummyModel, SinglePointModel, MultiPointModel):
            layer = MapEntityVectorLayer(model=model, id=model.__name__.lower())
            self.assertIsNone(layer.get_simplify_tolerance(5))
            self.assertIsNone(layer.get_simplify_tolerance(11))

    def test_simplify_tolerance_opt_out_and_custom_max_zoom(self):
        disabled = MapEntityVectorLayer(model=Road, id="road", simplify_tolerance=None)
        self.assertIsNone(disabled.get_simplify_tolerance(5))

        always = MapEntityVectorLayer(
            model=Road, id="road", simplify_tolerance=3, simplify_max_zoom=None
        )
        self.assertAlmostEqual(
            always.get_simplify_tolerance(15),
            always.get_tile_resolution(15) * 3,
        )

    def test_is_point_geom_field_without_model_or_queryset(self):
        layer = MapEntityVectorLayer(id="empty")
        self.assertFalse(layer._is_point_geom_field())
        self.assertAlmostEqual(
            layer.get_simplify_tolerance(5),
            layer.get_tile_resolution(5) * 2,
        )

    def test_is_point_geom_field_resolves_model_from_queryset(self):
        point_layer = MapEntityVectorLayer(queryset=DummyModel.objects.all(), id="pts")
        self.assertTrue(point_layer._is_point_geom_field())
        self.assertIsNone(point_layer.get_simplify_tolerance(5))

        line_layer = MapEntityVectorLayer(queryset=Road.objects.all(), id="roads")
        self.assertFalse(line_layer._is_point_geom_field())
        self.assertAlmostEqual(
            line_layer.get_simplify_tolerance(5),
            line_layer.get_tile_resolution(5) * 2,
        )

    def test_is_point_geom_field_handles_non_model_geom_field(self):
        layer = MapEntityVectorLayer(
            model=Road, id="road_annotated", geom_field="annotated_geom"
        )
        self.assertFalse(layer._is_point_geom_field())
        self.assertAlmostEqual(
            layer.get_simplify_tolerance(5),
            layer.get_tile_resolution(5) * 2,
        )


class MapEntityViewSetVectorTilesConfigTestCase(TestCase):
    def setUp(self):
        caches[app_settings["GEOJSON_LAYERS_CACHE_BACKEND"]].clear()

    def test_default_layer_configuration(self):
        class CustomRoadViewSet(MapEntityViewSet):
            model = Road
            vector_tiles_fields = ("name",)
            vector_tiles_min_zoom = 6
            vector_tiles_max_zoom = 18
            vector_tiles_spatial_lookup = "intersects"
            vector_tiles_filter_geom_field = "geom"
            vector_tiles_simplify_tolerance = 1.5
            vector_tiles_simplify_max_zoom = 14
            vector_tiles_tile_buffer = 128
            vector_tiles_queryset_limit = 500
            vector_tiles_description = "Road network"

            def get_vector_tiles_queryset(self):
                return Road.objects.filter(name__startswith="GR")

        viewset = CustomRoadViewSet()
        layers = viewset.get_layers()
        self.assertEqual(len(layers), 1)
        layer = layers[0]
        self.assertIsInstance(layer, MapEntityVectorLayer)
        self.assertEqual(layer.get_id(), "road")
        self.assertEqual(layer.get_id_field(), "id")
        self.assertEqual(layer.get_tile_fields(), ("name",))
        self.assertEqual(layer.get_min_zoom(), 6)
        self.assertEqual(layer.get_max_zoom(), 18)
        self.assertEqual(layer.get_spatial_lookup(), "intersects")
        self.assertEqual(layer.get_filter_geom_field(), "geom")
        self.assertEqual(layer.simplify_tolerance, 1.5)
        self.assertEqual(layer.simplify_max_zoom, 14)
        self.assertEqual(layer.get_tile_buffer(), 128)
        self.assertEqual(layer.get_queryset_limit(), 500)
        self.assertEqual(layer.get_description(), "Road network")
        self.assertIsNotNone(layer.queryset)

    def test_explicit_layer_classes_attribute_is_respected(self):
        class CustomLayer(MapEntityVectorLayer):
            model = Road
            id = "custom_road"
            tile_fields = ("name",)

        class CustomViewSet(MapEntityViewSet):
            model = Road
            layer_classes = [CustomLayer]

        layers = CustomViewSet().get_layers()
        self.assertEqual(len(layers), 1)
        self.assertIsInstance(layers[0], CustomLayer)
        self.assertEqual(layers[0].get_id(), "custom_road")

    def test_get_layer_classes_and_layers_when_model_is_none(self):
        class ModelLessViewSet(MapEntityViewSet):
            model = None

        viewset = ModelLessViewSet()
        self.assertEqual(viewset.get_layer_classes(), [])
        self.assertEqual(viewset.get_layers(), [])

    def test_explicit_layers_attribute_is_respected(self):
        explicit_layer = MapEntityVectorLayer(model=Road, id="explicit_road")

        class ExplicitLayersViewSet(MapEntityViewSet):
            model = Road
            layers = [explicit_layer]

        self.assertEqual(ExplicitLayersViewSet().get_layers(), [explicit_layer])

    def test_get_name_resolution(self):
        class NamedViewSet(MapEntityViewSet):
            model = Road
            name = "Custom Roads"

        class ModelNamedViewSet(MapEntityViewSet):
            model = Road
            name = None

        class UnnamedViewSet(MapEntityViewSet):
            model = None
            name = None

        self.assertEqual(NamedViewSet().get_name(), "Custom Roads")
        self.assertEqual(
            ModelNamedViewSet().get_name(), str(Road._meta.verbose_name_plural)
        )
        self.assertIsNone(UnnamedViewSet().get_name())

    def test_mvt_emits_native_feature_id_and_excludes_id_from_properties(self):
        road = Road.objects.create(
            name="Chemin des crêtes",
            geom=LineString((1.4, 43.6), (1.5, 43.7), srid=4326),
        )
        # Tile covering (1.45, 43.65) at zoom 10: x=516, y=373
        url = reverse("test_app:road-drf-mvt", kwargs={"z": 10, "x": 516, "y": 373})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        decoded = mapbox_vector_tile.decode(response.content)
        self.assertIn("road", decoded)
        features = decoded["road"]["features"]
        self.assertEqual(len(features), 1)
        self.assertEqual(features[0]["id"], road.pk)
        self.assertEqual(features[0]["properties"], {"name": "Chemin des crêtes"})
        self.assertNotIn("id", features[0]["properties"])

    def test_dummy_layer_emits_native_feature_id(self):
        dummy = DummyModelFactory.create(name="Point Zero", geom=Point(0, 0, srid=4326))
        url = reverse(
            "test_app:dummymodel-drf-mvt", kwargs={"z": 10, "x": 512, "y": 512}
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        decoded = mapbox_vector_tile.decode(response.content)
        self.assertIn("dummymodel", decoded)
        features = decoded["dummymodel"]["features"]
        self.assertEqual(len(features), 1)
        self.assertEqual(features[0]["id"], dummy.pk)
        self.assertIn("color", features[0]["properties"])
        self.assertNotIn("id", features[0]["properties"])

    def test_tilejson_infers_fields_without_id(self):
        url = reverse("test_app:road-drf-tilejson")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["tilejson"], "3.0.0")
        self.assertEqual(data["minzoom"], 0)
        self.assertEqual(data["maxzoom"], 22)
        self.assertEqual(len(data["vector_layers"]), 1)
        layer_info = data["vector_layers"][0]
        self.assertEqual(layer_info["id"], "road")
        self.assertEqual(layer_info["fields"], {"name": "String"})
        self.assertNotIn("id", layer_info["fields"])

    def test_polygon_simplification_at_low_zoom_produces_valid_tile(self):
        city = City.objects.create(
            name="Toulouse",
            geom=Polygon(
                ((1.3, 43.5), (1.6, 43.5), (1.6, 43.7), (1.3, 43.7), (1.3, 43.5)),
                srid=4326,
            ),
        )
        # Zoom 6 (< simplify_max_zoom=12): tile covering Toulouse is (32, 23)
        url = reverse("test_app:city-drf-mvt", kwargs={"z": 6, "x": 32, "y": 23})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        decoded = mapbox_vector_tile.decode(response.content)
        self.assertEqual(decoded["city"]["features"][0]["id"], city.pk)


class LatestUpdatedPostGISBranchTestCase(TestCase):
    def test_latest_updated_with_count_uses_tile_envelope_and_bboverlaps_on_postgis(
        self,
    ):
        mock_qs = mock.MagicMock()
        mock_qs.filter.return_value = mock_qs
        mock_qs.aggregate.return_value = {"latest": None, "count": 0}

        with (
            mock.patch("mapentity.models.connection") as mocked_conn,
            mock.patch.object(DummyModel.objects, "all", return_value=mock_qs),
        ):
            mocked_conn.vendor = "postgresql"
            latest, count = DummyModel.latest_updated_with_count(z=10, x=512, y=512)

        self.assertIsNone(latest)
        self.assertEqual(count, 0)
        mock_qs.filter.assert_called_once()
        filter_kwargs = mock_qs.filter.call_args.kwargs
        self.assertIn("geom__bboverlaps", filter_kwargs)
        self.assertIsInstance(filter_kwargs["geom__bboverlaps"], TileEnvelope)

    def test_latest_updated_with_count_skips_transform_when_srid_is_3857(self):
        mock_qs = mock.MagicMock()
        mock_qs.filter.return_value = mock_qs
        mock_qs.aggregate.return_value = {"latest": None, "count": 0}
        mock_field = mock.MagicMock(srid=3857)

        with (
            mock.patch("mapentity.models.connection") as mocked_conn,
            mock.patch.object(DummyModel.objects, "all", return_value=mock_qs),
            mock.patch.object(DummyModel._meta, "get_field", return_value=mock_field),
        ):
            mocked_conn.vendor = "sqlite"
            latest, count = DummyModel.latest_updated_with_count(z=10, x=512, y=512)

        self.assertIsNone(latest)
        self.assertEqual(count, 0)
        mock_qs.filter.assert_called_once()
        extent = mock_qs.filter.call_args.kwargs["geom__intersects"]
        self.assertEqual(extent.srid, 3857)
