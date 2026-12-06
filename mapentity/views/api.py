import logging

from django.conf import settings
from django.contrib.gis.db.models.functions import Transform
from django.template import loader
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control
from django.views.decorators.http import condition
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import renderers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework_datatables.filters import DatatablesFilterBackend
from rest_framework_datatables.renderers import DatatablesRenderer
from vectortiles.mixins import BaseTileJSONView, BaseVectorTileView
from vectortiles.rest_framework.renderers import MVTRenderer

from .. import serializers as mapentity_serializers
from ..decorators import mvt_etag, view_cache_latest, view_cache_response_content
from ..filters import MapEntityFilterSet
from ..layers import MapEntityVectorLayer
from ..pagination import MapentityDatatablePagination
from ..renderers import GeoJSONRenderer
from ..settings import API_SRID

logger = logging.getLogger(__name__)


class MapEntityViewSet(BaseTileJSONView, BaseVectorTileView, viewsets.ModelViewSet):
    model = None
    renderer_classes = [
        DatatablesRenderer,
        renderers.JSONRenderer,
        GeoJSONRenderer,
        renderers.BrowsableAPIRenderer,
    ]
    geojson_serializer_class = None
    pagination_class = MapentityDatatablePagination
    filter_backends = [DatatablesFilterBackend, DjangoFilterBackend]
    filterset_class = MapEntityFilterSet
    vector_tiles_layer_class = MapEntityVectorLayer
    vector_tiles_fields = ("name",)
    vector_tiles_id_field = "id"
    vector_tiles_geom_field = None
    vector_tiles_filter_geom_field = None
    vector_tiles_spatial_lookup = None
    vector_tiles_clear_ordering = True
    vector_tiles_simplify_tolerance = 2
    vector_tiles_simplify_max_zoom = 12
    vector_tiles_tile_extent = None
    vector_tiles_tile_buffer = None
    vector_tiles_clip_geom = None
    vector_tiles_queryset_limit = None
    vector_tiles_min_zoom = None
    vector_tiles_max_zoom = None
    vector_tiles_layer_fields = None
    vector_tiles_description = ""

    def get_vector_tiles_queryset(self):
        """Override to customize the base queryset used for vector tile generation."""
        return None

    def get_vector_tiles_layer_kwargs(self):
        kwargs = {
            "model": self.model,
            "id": f"{self.model.__name__.lower()}",
            "geom_field": self.vector_tiles_geom_field or self.model.main_geom_field,
            "tile_fields": self.vector_tiles_fields,
            "id_field": self.vector_tiles_id_field,
            "clear_ordering": self.vector_tiles_clear_ordering,
            "simplify_tolerance": self.vector_tiles_simplify_tolerance,
            "simplify_max_zoom": self.vector_tiles_simplify_max_zoom,
        }
        queryset = self.get_vector_tiles_queryset()
        if queryset is not None:
            kwargs["queryset"] = queryset
        optional_attrs = {
            "filter_geom_field": self.vector_tiles_filter_geom_field,
            "spatial_lookup": self.vector_tiles_spatial_lookup,
            "tile_extent": self.vector_tiles_tile_extent,
            "tile_buffer": self.vector_tiles_tile_buffer,
            "clip_geom": self.vector_tiles_clip_geom,
            "queryset_limit": self.vector_tiles_queryset_limit,
            "min_zoom": self.vector_tiles_min_zoom,
            "max_zoom": self.vector_tiles_max_zoom,
            "layer_fields": self.vector_tiles_layer_fields,
            "description": self.vector_tiles_description or None,
        }
        for key, value in optional_attrs.items():
            if value is not None:
                kwargs[key] = value
        return kwargs

    def get_layer_classes(self):
        if self.layer_classes:
            return self.layer_classes
        if self.model is None:
            return []
        return [self.vector_tiles_layer_class]

    def get_layers(self):
        if self.layers:
            return self.layers
        layer_classes = self.get_layer_classes()
        extra_kwargs = self.get_layer_class_kwargs()
        default_kwargs = (
            self.get_vector_tiles_layer_kwargs() if self.model is not None else {}
        )
        layers = []
        for layer_class in layer_classes:
            if layer_class is MapEntityVectorLayer:
                layers.append(layer_class(**{**default_kwargs, **extra_kwargs}))
            else:
                layers.append(layer_class(**extra_kwargs))
        return layers

    def get_name(self):
        if self.name:
            return self.name
        if self.model is not None:
            return str(self.model._meta.verbose_name_plural)
        return None

    def get_view_perm(self):
        """use by view_permission_required decorator"""
        return self.model.get_permission_codename("layer")

    def get_serializer_class(self):
        """Use specific Serializer for GeoJSON"""
        renderer, media_type = self.perform_content_negotiation(self.request)
        if getattr(renderer, "format") == "geojson":
            if self.geojson_serializer_class:
                return self.geojson_serializer_class
            else:
                _model = self.serializer_class.Meta.model

                class MapentityGeometrySerializer(
                    mapentity_serializers.MapentityGeojsonModelSerializer
                ):
                    class Meta(
                        mapentity_serializers.MapentityGeojsonModelSerializer.Meta
                    ):
                        model = _model

            return MapentityGeometrySerializer

        elif getattr(renderer, "format") == "datatables":
            # dynamic override of serializer class to match datatable content
            class DatatablesSerializer(
                mapentity_serializers.MapentityDatatableSerializer,
                self.serializer_class,
            ):
                class Meta(self.serializer_class.Meta):
                    if self.serializer_class.Meta.fields != "__all__":
                        combined_fields = (
                            mapentity_serializers.MapentityDatatableSerializer.Meta.fields
                            + self.serializer_class.Meta.fields
                        )
                        # Remove duplicates while preserving order
                        fields = list(dict.fromkeys(combined_fields))
                    else:
                        fields = "__all__"

            return DatatablesSerializer
        else:
            return self.serializer_class

    @property
    def queryset(self):
        return self.model.objects.all()

    def get_queryset(self):
        """Transform projection for geojson"""
        renderer, media_type = self.perform_content_negotiation(self.request)
        qs = super().get_queryset()
        if getattr(renderer, "format") == "geojson":
            return qs.annotate(api_geom=Transform("geom", API_SRID)).defer("geom")
        return qs

    def get_filter_count_infos(self, qs):
        """Override this method to change count info in List dropdown menu"""
        return qs.count()

    @action(detail=False, methods=["get"])
    def filter_infos(self, request, *args, **kwargs):
        """List of all object primary keys according filters"""
        qs = self.get_queryset()
        qs = self.filter_queryset(qs)
        data = {
            "count": self.get_filter_count_infos(qs),
        }
        if request.GET.get("count_only") not in ("1", "true"):
            data["pk_list"] = qs.values_list("pk", flat=True)
        return Response(data)

    @view_cache_latest()
    @view_cache_response_content()
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(
        detail=True,
        methods=["get"],
        url_path="popup-content",
        renderer_classes=[renderers.JSONRenderer],
    )
    def popup_content(self, request, *args, **kwargs):
        obj = self.get_object()
        model_name = self.model.__name__.lower()
        label_config = getattr(settings, "POPUP_CONTENT", {})
        fields = label_config.get(model_name, []).copy()

        context = {
            "button_label": _("Detail sheet"),
            "detail_url": obj.get_detail_url(),
            "attributes": [],
            "title": str(obj),
        }

        for field_name in fields:
            try:
                value = mapentity_serializers.field_as_string(obj, field_name)
            except AttributeError:
                # ignore fields that are not available without raising an error
                value = None

            # add field name for boolean field for readability
            if value in [_("yes"), _("no")]:
                value = f"{obj._meta.get_field(field_name).verbose_name}: {value}"

            if value:
                context["attributes"].append(value)

        template = loader.get_template("mapentity/mapentity_popup_content.html")
        return Response(template.render(context))

    @method_decorator(cache_control(max_age=0, must_revalidate=True))
    @method_decorator(condition(etag_func=mvt_etag))
    @action(
        detail=False,
        methods=["get"],
        renderer_classes=(MVTRenderer,),
        url_path=r"mvt/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)",
        url_name="mvt",
    )
    @view_cache_response_content()
    def mvt(self, request, *args, **kwargs):
        z, x, y = int(kwargs.get("z")), int(kwargs.get("x")), int(kwargs.get("y"))
        content, status = self.get_content_status(z, x, y)
        return Response(content, status=status)

    @action(
        detail=False,
        methods=["get"],
        renderer_classes=(renderers.JSONRenderer,),
        url_path="tilejson",
        url_name="tilejson",
    )
    def tilejson(self, request, *args, **kwargs):
        # Build the tile URL template from the mvt endpoint
        mvt_url = self.reverse_action("mvt", kwargs={"z": 0, "x": 0, "y": 0})
        tile_url = mvt_url.replace("0/0/0", "{z}/{x}/{y}")
        tilejson = self.get_tilejson(tile_url)
        return Response(tilejson)
