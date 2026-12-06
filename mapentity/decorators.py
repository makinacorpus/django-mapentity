import hashlib
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.core.cache import caches
from django.core.exceptions import PermissionDenied
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control
from django.views.decorators.http import last_modified as cache_last_modified
from django.views.generic.detail import BaseDetailView
from django.views.generic.edit import BaseUpdateView
from vectortiles.mixins import BaseVectorTileView
from vectortiles.rest_framework.renderers import MVTRenderer

from . import models as mapentity_models
from .helpers import user_has_perm
from .renderers import GeoJSONRenderer
from .settings import app_settings


def view_permission_required(login_url=None, raise_exception=None):
    if raise_exception is None:
        raise_exception = login_url is None

    def check_perms(request, user, perm):
        # Check both authenticated and anonymous
        if user_has_perm(user, perm):
            return True

        if not user.is_anonymous and raise_exception:
            raise PermissionDenied

        # As the last resort, redirects
        msg = _(
            "Access to the requested resource is restricted. You have been redirected."
        )
        messages.warning(request, msg)
        return False

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(self, request, *args, **kwargs):
            perm = self.get_view_perm()

            redirect_url = login_url
            if login_url in mapentity_models.ENTITY_KINDS:
                is_handle_object = issubclass(
                    self.__class__, (BaseDetailView, BaseUpdateView)
                )
                if is_handle_object:
                    view_subject = self.get_object()
                else:
                    view_subject = self.model
                get_url_method = getattr(view_subject, f"get_{login_url}_url")
                redirect_url = get_url_method()

            has_perm_decorator = user_passes_test(
                lambda u: check_perms(request, u, perm),
                login_url=redirect_url,
                redirect_field_name=None,
            )
            cbv_user_has_perm = method_decorator(has_perm_decorator)

            @cbv_user_has_perm
            def decorated(self, request, *args, **kwargs):
                return view_func(self, request, *args, **kwargs)

            return decorated(self, request, *args, **kwargs)

        return _wrapped_view

    return decorator


def view_cache_latest():
    def decorator(view_func):
        def _wrapped_view(self, request, *args, **kwargs):
            if not kwargs.get("format", None):
                kwargs["format"] = "datatables"
                return view_func(self, request, *args, **kwargs)
            if kwargs.get("format") == "datatables":
                # don't cache dataTables
                return view_func(self, request, *args, **kwargs)
            view_model = self.model
            cache_latest = cache_last_modified(lambda x: view_model.latest_updated())
            cbv_cache_latest = method_decorator(cache_latest)

            @method_decorator(cache_control(max_age=0, must_revalidate=True))
            @cbv_cache_latest
            def decorated(self, request, *args, **kwargs):
                return view_func(self, request, *args, **kwargs)

            return decorated(self, request, *args)

        return _wrapped_view

    return decorator


def _get_mvt_latest_updated_with_count(model_cls, z, x, y, raw_request=None):
    cache_key = (model_cls, z, x, y)
    if raw_request is not None:
        mvt_cache = getattr(raw_request, "_mvt_latest_cache", None)
        if mvt_cache is not None and cache_key in mvt_cache:
            return mvt_cache[cache_key]

    ttl = app_settings.get("MVT_ETAG_CACHE_TIMEOUT") or 0
    meta_cache = None
    meta_key = None
    if ttl > 0:
        meta_cache = caches["default"]
        meta_key = (
            f"mapentity_mvt_meta:{model_cls._meta.app_label}"
            f"_{model_cls._meta.model_name}:{z}:{x}:{y}"
        )
        cached = meta_cache.get(meta_key)
        if cached is not None:
            if raw_request is not None:
                if not hasattr(raw_request, "_mvt_latest_cache"):
                    raw_request._mvt_latest_cache = {}
                raw_request._mvt_latest_cache[cache_key] = cached
            return cached

    result = model_cls.latest_updated_with_count(z=z, x=x, y=y)
    if meta_cache is not None and meta_key is not None:
        meta_cache.set(meta_key, result, timeout=ttl)
    if raw_request is not None:
        if not hasattr(raw_request, "_mvt_latest_cache"):
            raw_request._mvt_latest_cache = {}
        raw_request._mvt_latest_cache[cache_key] = result
    return result


def view_cache_response_content():
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_method(self, *args, **kwargs):
            # Check if this is an MVT endpoint (has z, x, y parameters)
            is_mvt = all(k in kwargs for k in ["z", "x", "y"])

            if is_mvt:
                try:
                    zi = int(kwargs["z"])
                    xi = int(kwargs["x"])
                    yi = int(kwargs["y"])
                except (TypeError, ValueError):
                    return view_func(self, *args, **kwargs)
                if not BaseVectorTileView.validate_tile_coordinates(zi, xi, yi):
                    return view_func(self, *args, **kwargs)

            # Do not cache if filters presents of datatables format
            params = self.request.GET.keys()
            with_filters = all([not p.startswith("_") for p in params])
            if (
                (len(params) > 0 and with_filters)
                or kwargs.get("format") == "datatables"
                or "datatables" in self.request.build_absolute_uri()
            ):
                return view_func(self, *args, **kwargs)

            # Restore from cache or store view result
            geojson_lookup = ""
            if hasattr(self, "view_cache_key"):
                geojson_lookup = self.view_cache_key()

            if (
                is_mvt or not self.request.GET
            ):  # For MVT, always cache; for others, do not cache filtered responses
                view_model = self.model
                language = self.request.LANGUAGE_CODE
                z, x, y = kwargs.get("z"), kwargs.get("x"), kwargs.get("y")
                raw_request = getattr(self.request, "_request", self.request)
                if is_mvt:
                    latest_saved, count = _get_mvt_latest_updated_with_count(
                        view_model, z, x, y, raw_request=raw_request
                    )
                else:
                    latest_saved, count = view_model.latest_updated_with_count(
                        z=z, x=x, y=y
                    )

                if is_mvt:
                    # Add MVT-specific cache key with tile coordinates (also caches empty 204 tiles)
                    latest_stamp = (
                        latest_saved.strftime("%y%m%d%H%M%S%f") if latest_saved else "0"
                    )
                    geojson_lookup += (
                        f"{language}_{view_model._meta.model_name}_{latest_stamp}"
                        f"_{count}_{z}_{x}_{y}_mvt_tile"
                    )
                elif latest_saved:
                    geojson_lookup += "{}_{}_{}_{}_json_layer".format(
                        language,
                        view_model._meta.model_name,
                        latest_saved.strftime("%y%m%d%H%M%S%f"),
                        count,
                    )

            geojson_cache = caches[app_settings["GEOJSON_LAYERS_CACHE_BACKEND"]]
            if geojson_lookup:
                content = geojson_cache.get(geojson_lookup)
                if content is not None:
                    return content

            response = view_func(self, *args, **kwargs)
            if geojson_lookup and response.status_code in (200, 204):
                if not is_mvt:
                    # Set renderer for GeoJSON
                    response.accepted_renderer = GeoJSONRenderer()
                    response.accepted_media_type = "application/json"
                    response.renderer_context = {}
                    # Render the response before caching (required for pickling)
                    if not response.is_rendered:
                        response.render()
                    geojson_cache.set(geojson_lookup, response)
                else:
                    # Set renderer for MVT
                    if MVTRenderer:
                        renderer = MVTRenderer()
                        response.accepted_renderer = renderer
                        response.accepted_media_type = renderer.media_type
                        response.renderer_context = {}
                        # Render the response before caching (required for pickling)
                        if not response.is_rendered:
                            response.render()
                        geojson_cache.set(geojson_lookup, response)
            return response

        return _wrapped_method

    return decorator


def save_history():
    """
    A decorator for class-based views, which save navigation history in
    session.
    """

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(self, request, *args, **kwargs):
            result = view_func(self, request, *args, **kwargs)

            # Stack list of request paths
            history = request.session.get("history", [])
            # Remove previous visits of this page
            history = [h for h in history if h["path"] != request.path]
            # Add this one and remove extras
            model = self.model or self.queryset.model
            history.insert(
                0,
                dict(
                    title=self.get_title(),
                    path=request.path,
                    modelname=model._meta.object_name.lower(),
                ),
            )
            if len(history) > app_settings["HISTORY_ITEMS_MAX"]:
                history.pop()
            request.session["history"] = history

            return result

        return _wrapped_view

    return decorator


def mvt_etag(request, *args, **kwargs):
    view = request.parser_context["view"]

    z = kwargs.get("z")
    x = kwargs.get("x")
    y = kwargs.get("y")

    if z is None or x is None or y is None:
        return None

    try:
        zi, xi, yi = int(z), int(x), int(y)
    except (TypeError, ValueError):
        return None

    if not BaseVectorTileView.validate_tile_coordinates(zi, xi, yi):
        return None

    try:
        qs = view.filter_queryset(view.get_queryset())
    except Exception:
        return None
    raw_request = getattr(request, "_request", request)
    max_updated, count = _get_mvt_latest_updated_with_count(
        qs.model, z, x, y, raw_request=raw_request
    )
    raw = f"{max_updated.timestamp() if max_updated else '0'}:{count}"
    return hashlib.md5(raw.encode()).hexdigest()
