from datetime import datetime, timezone
from unittest import mock

from django.conf import settings
from django.core.cache import caches
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse
from rest_framework.response import Response

from mapentity.decorators import (
    mvt_etag,
    view_cache_response_content,
    view_permission_required,
)
from mapentity.registry import app_settings
from mapentity.settings import app_settings as mapentity_settings


class ViewPermissionRequiredTestCase(SimpleTestCase):
    def setUp(self):
        # Fake request and its positional and keywords arguments.
        self.request = RequestFactory().get("/toto/")
        self.request._messages = mock.MagicMock()
        self.request.user = mock.MagicMock()
        type(self.request.user).is_anonymous = mock.PropertyMock(return_value=False)
        self.request_args = ["fake_arg"]
        self.request_kwargs = {"fake": "kwarg"}
        self.mocked_view = mock.MagicMock()

    def run_decorated_view(self, raise_exception=None, login_url=None):
        """Setup, decorate and call view, then return response."""
        decorator = view_permission_required(
            raise_exception=raise_exception, login_url=login_url
        )
        decorated_view = decorator(self.mocked_view)
        # Return response.
        return decorated_view(
            self.mocked_view, self.request, *self.request_args, **self.request_kwargs
        )

    def test_anonymous_are_redirected_to_login(self):
        type(self.request.user).is_anonymous = mock.PropertyMock(return_value=True)
        self.request.user.has_perm.return_value = False
        response = self.run_decorated_view()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(settings.LOGIN_URL))

    def test_unauthorized_is_rendered_if_missing_perm(self):
        type(self.request.user).is_anonymous = mock.PropertyMock(return_value=False)
        self.request.user.has_perm.return_value = False
        self.assertRaises(PermissionDenied, self.run_decorated_view)

    def test_unauthorized_is_not_rendered_if_login_url_is_provided(self):
        type(self.request.user).is_anonymous = mock.PropertyMock(return_value=False)
        self.request.user.has_perm.return_value = False
        response = self.run_decorated_view(login_url="login")
        self.assertEqual(response.status_code, 302)

    def test_permission_is_taken_from_view(self):
        type(self.request.user).is_anonymous = mock.PropertyMock(return_value=False)
        self.mocked_view.get_view_perm.return_value = "view-perm"
        self.run_decorated_view()
        self.request.user.has_perm.assert_called_once_with("view-perm")

    def test_anonymous_may_be_authorized_from_settings(self):
        type(self.request.user).is_authenticated = mock.PropertyMock(return_value=False)
        type(self.request.user).is_anonymous = mock.PropertyMock(return_value=True)
        self.request.user.has_perm.return_value = False
        self.mocked_view.get_view_perm.return_value = "view-perm"
        with mock.patch.dict(app_settings, {"ANONYMOUS_VIEWS_PERMS": ("view-perm",)}):
            response = self.run_decorated_view()
        self.mocked_view.assert_called_once_with(
            self.mocked_view, self.request, *self.request_args, **self.request_kwargs
        )
        self.assertEqual(response, self.mocked_view.return_value)

    def test_a_message_is_show_when_user_is_redirected(self):
        self.request.user.has_perm.return_value = False
        with mock.patch("django.contrib.messages.warning") as patched:
            self.run_decorated_view(raise_exception=False)
            patched.assert_called_once_with(
                self.request,
                "Access to the requested resource is restricted. You have been redirected.",
            )

    def test_it_redirects_to_the_specified_view(self):
        self.request.user.has_perm.return_value = False
        response = self.run_decorated_view(
            raise_exception=False, login_url="test_app:dummymodel_list"
        )
        self.assertEqual(response.status_code, 302)
        dummylist_url = reverse("test_app:dummymodel_list")
        self.assertTrue(dummylist_url in response["Location"])


class MVTEtagAndCacheTestCase(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        caches[mapentity_settings["GEOJSON_LAYERS_CACHE_BACKEND"]].clear()

    def _build_mock_view(self, model_cls, raw_request):
        view = mock.MagicMock()
        del view.view_cache_key
        view.model = model_cls
        view.filter_queryset.return_value = mock.MagicMock(model=model_cls)

        drf_request = mock.MagicMock()
        drf_request._request = raw_request
        drf_request.GET = raw_request.GET
        drf_request.LANGUAGE_CODE = "en"
        drf_request.build_absolute_uri.return_value = "http://testserver/mvt/10/512/512"
        view.request = drf_request
        return view

    def test_mvt_etag_populates_request_cache_and_view_cache_reuses_it(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/10/512/512")
        model_cls = mock.MagicMock()
        model_cls._meta.model_name = "dummymodel"
        updated_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        model_cls.latest_updated_with_count.return_value = (updated_at, 3)

        view = self._build_mock_view(model_cls, raw_request)
        raw_request.parser_context = {"view": view}

        etag = mvt_etag(raw_request, z="10", x="512", y="512")
        self.assertIsNotNone(etag)
        self.assertEqual(
            raw_request._mvt_latest_cache[(model_cls, "10", "512", "512")],
            (updated_at, 3),
        )

        @view_cache_response_content()
        def mvt_action(self, request, *args, **kwargs):
            return Response(b"tile-bytes")

        response = mvt_action(view, view.request, z="10", x="512", y="512")
        self.assertEqual(response.content, b"tile-bytes")
        # latest_updated_with_count was only called once (by mvt_etag)
        model_cls.latest_updated_with_count.assert_called_once_with(
            z="10", x="512", y="512"
        )

    def test_view_cache_falls_back_when_request_cache_missing(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/10/512/512")
        model_cls = mock.MagicMock()
        model_cls._meta.model_name = "dummymodel"
        updated_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        model_cls.latest_updated_with_count.return_value = (updated_at, 1)

        view = self._build_mock_view(model_cls, raw_request)

        @view_cache_response_content()
        def mvt_action(self, request, *args, **kwargs):
            return Response(b"tile-bytes")

        response = mvt_action(view, view.request, z="10", x="512", y="512")
        self.assertEqual(response.content, b"tile-bytes")
        model_cls.latest_updated_with_count.assert_called_once_with(
            z="10", x="512", y="512"
        )

    def test_mvt_etag_accepts_zero_coordinates(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/0/0/0")
        model_cls = mock.MagicMock()
        model_cls._meta.model_name = "dummymodel"
        model_cls.latest_updated_with_count.return_value = (None, 0)

        view = self._build_mock_view(model_cls, raw_request)
        raw_request.parser_context = {"view": view}

        etag = mvt_etag(raw_request, z=0, x=0, y=0)
        self.assertIsNotNone(etag)
        model_cls.latest_updated_with_count.assert_called_once_with(z=0, x=0, y=0)

    def test_mvt_etag_returns_none_for_invalid_coordinates(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/2/99/0")
        model_cls = mock.MagicMock()
        view = self._build_mock_view(model_cls, raw_request)
        raw_request.parser_context = {"view": view}

        etag = mvt_etag(raw_request, z="2", x="99", y="0")
        self.assertIsNone(etag)
        model_cls.latest_updated_with_count.assert_not_called()

    def test_view_cache_skips_caching_for_400_response(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/2/99/0")
        model_cls = mock.MagicMock()
        model_cls._meta.model_name = "dummymodel"
        view = self._build_mock_view(model_cls, raw_request)

        @view_cache_response_content()
        def mvt_action(self, request, *args, **kwargs):
            return Response(b"", status=400)

        response = mvt_action(view, view.request, z="2", x="99", y="0")
        self.assertEqual(response.status_code, 400)
        model_cls.latest_updated_with_count.assert_not_called()

    def test_view_cache_bypasses_cache_for_non_integer_coordinates(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/bad/0/0")
        model_cls = mock.MagicMock()
        model_cls._meta.model_name = "dummymodel"
        view = self._build_mock_view(model_cls, raw_request)

        @view_cache_response_content()
        def mvt_action(self, request, *args, **kwargs):
            return Response(b"", status=400)

        for bad_z in ("not-an-int", None):
            response = mvt_action(view, view.request, z=bad_z, x="0", y="0")
            self.assertEqual(response.status_code, 400)
        model_cls.latest_updated_with_count.assert_not_called()

    def test_mvt_etag_returns_none_for_missing_coordinates(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/")
        model_cls = mock.MagicMock()
        view = self._build_mock_view(model_cls, raw_request)
        raw_request.parser_context = {"view": view}

        self.assertIsNone(mvt_etag(raw_request, z=None, x="0", y="0"))
        self.assertIsNone(mvt_etag(raw_request, z="0", x=None, y="0"))
        self.assertIsNone(mvt_etag(raw_request, z="0", x="0", y=None))
        model_cls.latest_updated_with_count.assert_not_called()

    def test_mvt_etag_returns_none_for_non_integer_coordinates(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/abc/0/0")
        model_cls = mock.MagicMock()
        view = self._build_mock_view(model_cls, raw_request)
        raw_request.parser_context = {"view": view}

        self.assertIsNone(mvt_etag(raw_request, z="abc", x="0", y="0"))
        model_cls.latest_updated_with_count.assert_not_called()

    def test_mvt_etag_returns_none_when_filter_queryset_raises(self):
        raw_request = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/10/512/512")
        model_cls = mock.MagicMock()
        view = self._build_mock_view(model_cls, raw_request)
        view.filter_queryset.side_effect = RuntimeError("filter error")
        raw_request.parser_context = {"view": view}

        self.assertIsNone(mvt_etag(raw_request, z="10", x="512", y="512"))
        model_cls.latest_updated_with_count.assert_not_called()

    def test_mvt_etag_uses_default_cache_when_timeout_configured(self):
        caches["default"].clear()
        model_cls = mock.MagicMock()
        model_cls._meta.app_label = "test_app"
        model_cls._meta.model_name = "dummymodel"
        updated_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        model_cls.latest_updated_with_count.return_value = (updated_at, 5)

        req1 = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/10/512/512")
        view1 = self._build_mock_view(model_cls, req1)
        req1.parser_context = {"view": view1}

        req2 = self.factory.get("/api/dummymodel/drf/dummymodels/mvt/10/512/512")
        view2 = self._build_mock_view(model_cls, req2)
        req2.parser_context = {"view": view2}

        with mock.patch.dict(mapentity_settings, {"MVT_ETAG_CACHE_TIMEOUT": 10}):
            etag1 = mvt_etag(req1, z="10", x="512", y="512")
            etag2 = mvt_etag(req2, z="10", x="512", y="512")

        self.assertIsNotNone(etag1)
        self.assertEqual(etag1, etag2)
        model_cls.latest_updated_with_count.assert_called_once_with(
            z="10", x="512", y="512"
        )
