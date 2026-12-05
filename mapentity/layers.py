from django.contrib.gis.db import models as gis_models
from django.core.exceptions import FieldDoesNotExist
from vectortiles import VectorLayer


class MapEntityVectorLayer(VectorLayer):
    """Default VectorLayer for MapEntityViewSet taking advantage of django-vectortiles 2.0.

    - Populates native MVT feature IDs via ``id_field = "id"`` (enables MapLibre
      ``setFeatureState`` and ``['id']`` expressions without ``promoteId`` or
      duplicating ``id`` in feature properties).
    - Applies topology-preserving geometry simplification below
      ``simplify_max_zoom`` (automatically skipped on point geometry fields).
    """

    id_field = "id"
    simplify_tolerance = 2
    simplify_max_zoom = 12

    def _is_point_geom_field(self):
        model = self.model or (
            self.queryset.model if self.queryset is not None else None
        )
        if model is None:
            return False
        try:
            field = model._meta.get_field(self.get_geom_field())
        except FieldDoesNotExist:
            return False
        return isinstance(field, (gis_models.PointField, gis_models.MultiPointField))

    def get_simplify_tolerance(self, z):
        if not self.simplify_tolerance:
            return None
        if self.simplify_max_zoom is not None and z >= self.simplify_max_zoom:
            return None
        if self._is_point_geom_field():
            return None
        return super().get_simplify_tolerance(z)
