from . import *  # NOQA
import os

INTERNAL_IPS = []  # disable django-debug-toolbar
INSTALLED_APPS = tuple(app for app in INSTALLED_APPS if app != "debug_toolbar")  # NOQA: F405
MIDDLEWARE = tuple(  # NOQA: F405
    mw
    for mw in MIDDLEWARE  # NOQA: F405
    if mw != "debug_toolbar.middleware.DebugToolbarMiddleware"
)
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.spatialite",
        "NAME": os.path.join(BASE_DIR, "database_e2e.db"),  # NOQA: F405
    }
}
VECTOR_TILES_BACKEND = "vectortiles.backends.python"
