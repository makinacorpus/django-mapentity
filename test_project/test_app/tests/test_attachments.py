from unittest import mock

from crispy_forms.bootstrap import FormActions
from crispy_forms.layout import Button, Submit
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from paperclip.settings import get_attachment_model, get_filetype_model

from mapentity.forms import AttachmentForm
from mapentity.tests.factories import UserFactory
from mapentity.views.generic import MapEntityDetail

from ..models import DummyModel


def add_url_for_obj(obj):
    return reverse(
        "add_attachment",
        kwargs={
            "app_label": obj._meta.app_label,
            "model_name": obj._meta.model_name,
            "pk": obj.pk,
        },
    )


class EntityAttachmentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserFactory()
        cls.object = DummyModel.objects.create()
        call_command("update_permissions_mapentity", verbosity=0)

    def createRequest(self):
        request = RequestFactory().get("/dummy")
        request.session = {}
        request.user = self.user
        return request

    def createAttachment(self, obj):
        uploaded = SimpleUploadedFile(
            "file.odt",
            b"*" * 128,
            content_type="application/vnd.oasis.opendocument.text",
        )
        kwargs = {
            "content_type": ContentType.objects.get_for_model(obj),
            "object_id": obj.pk,
            "filetype": get_filetype_model().objects.create(),
            "creator": self.user,
            "title": "Attachment title",
            "legend": "Attachment legend",
            "attachment_file": uploaded,
        }
        return get_attachment_model().objects.create(**kwargs)

    def test_list_attachments_in_details(self):
        self.createAttachment(self.object)
        self.user.user_permissions.add(
            Permission.objects.get(codename="read_dummymodel")
        )
        self.user.user_permissions.add(
            Permission.objects.get(codename="read_attachment")
        )
        self.client.force_login(self.user)
        response = self.client.get(f"/dummymodel/{self.object.pk}/")

        html = response.content
        self.assertTemplateUsed(
            response, template_name="paperclip/attachment_list.html"
        )

        self.assertEqual(
            1, len(get_attachment_model().objects.attachments_for_object(self.object))
        )

        self.assertNotIn(b"Submit attachment", html)

        for attachment in get_attachment_model().objects.attachments_for_object(
            self.object
        ):
            self.assertIn(attachment.legend.encode(), html)
            self.assertIn(attachment.title.encode(), html)
            self.assertIn(attachment.attachment_file.url.encode(), html)

    def test_upload_form_in_details_if_perms(self):
        view = MapEntityDetail.as_view(
            model=DummyModel, template_name="mapentity/mapentity_detail.html"
        )
        request = self.createRequest()
        with mock.patch.object(self.user, "has_perm", return_value=True):
            response = view(request, pk=self.object.pk)
            html = response.render()
        self.assertIn(b"Submit attachment", html.content)
        self.assertRegex(
            html.content.decode(),
            rf'<form\s+action="/paperclip/add-for/test_app/dummymodel/{self.object.pk}/"',
        )


class UploadAttachmentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.object = DummyModel.objects.create()
        cls.user = User.objects.create_superuser("aah", "email@corp.com", "booh")
        cls.filetype = get_filetype_model().objects.create()

    def setUp(self):
        self.client.force_login(self.user)

    def attachmentPostData(self):
        uploaded = SimpleUploadedFile("face.jpg", b"*" * 128, content_type="image/jpeg")
        data = {
            "filetype": self.filetype.pk,
            "title": "A title",
            "legend": "A legend",
            "attachment_file": uploaded,
            "attachment_video": "",
            "next": self.object.get_detail_url(),
        }
        return data

    def test_upload_redirects_to_dummy_detail_url(self):
        response = self.client.post(
            add_url_for_obj(self.object), data=self.attachmentPostData()
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["location"], f"/dummymodel/{self.object.pk}/")

    def test_upload_creates_attachment(self):
        data = self.attachmentPostData()
        self.client.post(add_url_for_obj(self.object), data=data)
        att = get_attachment_model().objects.attachments_for_object(self.object).get()
        self.assertEqual(att.title, data["title"])
        self.assertEqual(att.legend, data["legend"])
        self.assertEqual(att.filetype.pk, data["filetype"])

    def test_title_gives_name_to_file(self):
        data = self.attachmentPostData()
        self.client.post(add_url_for_obj(self.object), data=data)
        att = get_attachment_model().objects.attachments_for_object(self.object).get()
        self.assertTrue("a-title" in att.attachment_file.name)

    def test_filename_is_used_if_no_title(self):
        data = self.attachmentPostData()
        data["title"] = ""
        self.client.post(add_url_for_obj(self.object), data=data)
        att = get_attachment_model().objects.attachments_for_object(self.object).get()
        self.assertTrue("face" in att.attachment_file.name)


class AttachmentFormTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = UserFactory()
        cls.object = DummyModel.objects.create()
        cls.filetype = get_filetype_model().objects.create()

    def create_request(self):
        request = RequestFactory().get("/dummy")
        request.user = self.user
        return request

    def create_attachment(self):
        uploaded = SimpleUploadedFile("file.jpg", b"*" * 128, content_type="image/jpeg")
        return get_attachment_model().objects.create(
            content_type=ContentType.objects.get_for_model(self.object),
            object_id=self.object.pk,
            filetype=self.filetype,
            creator=self.user,
            title="Attachment title",
            legend="Attachment legend",
            attachment_file=uploaded,
        )

    @override_settings(PAPERCLIP_TEMPLATE_PACK="bootstrap4")
    def test_supported_template_pack_does_not_set_legacy_helper(self):
        form = AttachmentForm(self.create_request(), object=self.object)
        self.assertFalse(form.redirect_on_error)
        self.assertFalse(
            any(isinstance(f, FormActions) for f in form.helper.layout.fields)
        )

    @override_settings(PAPERCLIP_TEMPLATE_PACK=None)
    def test_unsupported_template_pack_creation_sets_helper(self):
        form = AttachmentForm(self.create_request(), object=self.object)
        self.assertTrue(form.redirect_on_error)
        self.assertTrue(form.helper.form_tag)
        self.assertEqual(form.helper.form_class, "attachment form-horizontal")
        self.assertTrue(form.helper.help_text_inline)
        self.assertEqual(form.helper.form_style, "default")
        self.assertEqual(form.helper.label_class, "col-md-3")
        self.assertEqual(form.helper.field_class, "col-md-9")
        self.assertEqual(form.helper.form_action, form.form_url)
        form_actions = form.helper.layout.fields[-1]
        self.assertIsInstance(form_actions, FormActions)
        self.assertEqual(len(form_actions.fields), 1)
        self.assertIsInstance(form_actions.fields[0], Submit)
        self.assertEqual(form_actions.fields[0].name, "submit_attachment")

    @override_settings(PAPERCLIP_TEMPLATE_PACK=None)
    def test_unsupported_template_pack_update_sets_helper(self):
        attachment = self.create_attachment()
        form = AttachmentForm(
            self.create_request(), object=self.object, instance=attachment
        )
        self.assertTrue(form.redirect_on_error)
        self.assertEqual(form.helper.form_action, form.form_url)
        form_actions = form.helper.layout.fields[-1]
        self.assertIsInstance(form_actions, FormActions)
        self.assertEqual(len(form_actions.fields), 2)
        self.assertIsInstance(form_actions.fields[0], Button)
        self.assertEqual(form_actions.fields[0].name, "cancel")
        self.assertIsInstance(form_actions.fields[1], Submit)
        self.assertEqual(form_actions.fields[1].name, "submit_attachment")
