from django.apps import AppConfig
from django.db.models.signals import post_migrate

from mapentity.signals import migrate_tiles


class MapEntityConfig(AppConfig):
    name = "mapentity"
    verbose_name = "MapEntity"

    def ready(self):
        # Eagerly import layers so that when VECTOR_TILES_BACKEND uses the
        # Python backend (shapely), its bundled libgeos is loaded before
        # SpatiaLite's mod_spatialite loads an older system libgeos with
        # RTLD_GLOBAL (which otherwise corrupts shapely's has_m detection
        # under forkserver workers on Python 3.14 + Django 6.1).
        from . import checks, layers  # noqa: F401

        post_migrate.connect(migrate_tiles, sender=self)
