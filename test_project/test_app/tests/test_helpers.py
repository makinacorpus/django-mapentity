from unittest import mock

from django.core.files.storage import default_storage
from django.test import TestCase

from mapentity.helpers import (
    capture_map_image,
    capture_url,
    convertit_mimetype,
    convertit_url,
    download_content,
    user_has_perm,
)
from mapentity.registry import app_settings


class MapEntityCaptureHelpersTest(TestCase):
    def test_capture_url_uses_setting(self):
        orig = app_settings["CAPTURE_SERVER"]
        app_settings["CAPTURE_SERVER"] = "https://vlan"
        url = capture_url("")
        self.assertTrue(url.startswith("https://vlan"))
        app_settings["CAPTURE_SERVER"] = orig

    def test_capture_url_is_escaped(self):
        url = capture_url("http://geotrek.fr")
        self.assertIn("http%3A//geotrek.fr", url)

    @mock.patch("mapentity.helpers.capture_image")
    def test_capture_url_has_auth_token(self, mocked_capture):
        mocked_capture.return_value = b"*"
        capture_map_image("", default_storage.get_available_name("test.png"))
        url = mocked_capture.call_args[0][0]
        self.assertIn("auth_token", url)

    def test_capture_url_with_no_params(self):
        url = capture_url("http://geotrek.fr")
        self.assertNotIn("width", url)
        self.assertNotIn("height", url)
        self.assertNotIn("selector", url)

    def test_capture_url_with_width_params(self):
        url = capture_url("http://geotrek.fr", width=800)
        self.assertIn("width=800", url)

    def test_capture_url_with_selector_params(self):
        url = capture_url("http://geotrek.fr", selector="#bazinga")
        self.assertIn("%23bazinga", url)


class MapEntityConvertHelpersTest(TestCase):
    def test_convert_url_uses_setting(self):
        orig = app_settings["CONVERSION_SERVER"]
        app_settings["CONVERSION_SERVER"] = "https://vlan"
        url = convertit_url("")
        self.assertTrue(url.startswith("https://vlan"))
        app_settings["CONVERSION_SERVER"] = orig

    def test_convert_url_is_escaped(self):
        url = convertit_url("http://geotrek.fr")
        self.assertIn("http%3A//geotrek.fr", url)

    def test_convert_url_default_is_pdf(self):
        url = convertit_url("")
        self.assertIn("to=application/pdf", url)
        url = convertit_url("", to_type=None)
        self.assertIn("to=application/pdf", url)

    def test_convert_url_default_no_from(self):
        url = convertit_url("")
        self.assertNotIn("from=", url)

    def test_convert_url_format_extension_becomes_mimetype(self):
        url = convertit_url("", to_type="doc")
        self.assertIn("to=application/msword", url)

    def test_convert_url_from_is_escaped(self):
        url = convertit_url("", from_type="application/#bb")
        self.assertIn("from=application/%23bb", url)

    def test_convertit_mimetype(self):
        self.assertEqual(convertit_mimetype(), "application/pdf")
        self.assertEqual(convertit_mimetype("image/png"), "image/png")
        self.assertEqual(convertit_mimetype("doc"), "application/msword")
        self.assertEqual(convertit_mimetype(".pdf"), "application/pdf")


class UserHasPermTest(TestCase):
    def setUp(self):
        self.user = mock.MagicMock()

    def test_return_true_if_anonymous_has_perm(self):
        orig = app_settings["ANONYMOUS_VIEWS_PERMS"]
        app_settings["ANONYMOUS_VIEWS_PERMS"] = ("view-perm",)
        self.assertTrue(user_has_perm(self.user, "view-perm"))
        app_settings["ANONYMOUS_VIEWS_PERMS"] = orig


class DownloadStreamTest(TestCase):
    @mock.patch("mapentity.helpers.requests.get")
    def test_headers_can_be_specified_for_download(self, get_mocked):
        # Required to specified language for example
        get_mocked.return_value.status_code = 200
        get_mocked.return_value.content = "x"
        download_content(
            "http://google.com", silent=True, headers={"Accept-language": "fr"}
        )
        get_mocked.assert_called_with(
            "http://google.com", headers={"Accept-language": "fr"}
        )
