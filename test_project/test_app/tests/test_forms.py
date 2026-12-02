from dal import autocomplete
from django import forms
from django.test import TestCase
from django.test.utils import override_settings

from mapentity.forms import BaseMultiUpdateForm, MapEntityForm
from mapentity.settings import app_settings

from ..models import City, ComplexModel, DummyModel, ManikinModel, Tag


class CustomQuerysetComplexModelForm(MapEntityForm):
    located_in = forms.ModelChoiceField(
        queryset=City.objects.filter(name__startswith="A"),
        required=False,
    )
    tags = forms.ModelMultipleChoiceField(
        queryset=Tag.objects.filter(label__startswith="T"),
        required=False,
    )

    class Meta:
        model = ComplexModel
        fields = [
            "located_in",
            "road",
            "name",
            "tags",
        ]


class DummyForm(MapEntityForm):
    class Meta:
        model = DummyModel
        fields = "__all__"


class NonScrollableDummyForm(MapEntityForm):
    leftpanel_scrollable = False

    class Meta:
        model = DummyModel
        fields = "__all__"


class NoGeomDummyForm(MapEntityForm):
    geomfields = []

    class Meta:
        model = DummyModel
        fields = ["name", "short_description"]


class ComplexmodelForm(MapEntityForm):
    extra_field_queryset = forms.ModelMultipleChoiceField(
        label="Extra field",
        queryset=DummyModel.objects.all(),
    )

    extra_field_choices = forms.MultipleChoiceField(
        label="Extra field", choices=[(1, "choice 1"), (2, "choice 2")]
    )

    class Meta:
        model = ComplexModel
        fields = [
            "located_in",
            "road",
            "name",
            "tags",
            "extra_field_queryset",
            "extra_field_choices",
        ]


class MapEntityFormTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sample_object = DummyModel.objects.create()
        cls.city_a = City.objects.create(name="Angers")
        cls.city_b = City.objects.create(name="Bordeaux")
        cls.tag_t = Tag.objects.create(label="Tag1")
        cls.tag_o = Tag.objects.create(label="Other")

    def test_can_delete_actions(self):
        delete_url = self.sample_object.get_delete_url()
        form = DummyForm(instance=self.sample_object)
        self.assertTrue(form.can_delete)
        form_actions = form.helper.layout[0][0][0][2]
        self.assertTrue(
            (f'<a class="btn btn-danger delete" href="{delete_url}">')
            in form_actions[0].html
        )
        form = DummyForm(instance=self.sample_object, can_delete=False)
        self.assertFalse(form.can_delete)
        form_actions = form.helper.layout[0][0][0][2]
        self.assertTrue(
            '<a class="btn disabled delete" href="#">' in form_actions[0].html
        )

    def test_form_layout_with_geomfield(self):
        form = DummyForm(instance=self.sample_object)
        self.assertEqual(len(form.helper.layout), 1)

        container = form.helper.layout[0]
        self.assertIn("form-layout-container", container.css_class)
        row = container[0]
        self.assertIn("form-layout-row", row.css_class)
        self.assertEqual(len(row), 2)

        left_panel, right_panel = row[0], row[1]
        self.assertIn("form-left-panel", left_panel.css_class)
        self.assertIn("col-md-6", left_panel.css_class)
        self.assertIn("col-lg-5", left_panel.css_class)
        self.assertEqual(len(left_panel), 3)

        header, modelfields, form_actions = left_panel[0], left_panel[1], left_panel[2]
        self.assertIn("mapentity/_mapentity_form_header.html", header.html)
        self.assertEqual(modelfields.css_id, "modelfields")
        self.assertIn("scrollable", modelfields.css_class)
        self.assertIn("form-actions", form_actions.css_class)

        self.assertEqual(right_panel.css_id, "geomfield")
        self.assertIn("form-map-panel", right_panel.css_class)
        self.assertIn("col-md-6", right_panel.css_class)
        self.assertIn("col-lg-7", right_panel.css_class)

    def test_form_layout_non_scrollable(self):
        form = NonScrollableDummyForm(instance=self.sample_object)
        modelfields = form.helper.layout[0][0][0][1]
        self.assertEqual(modelfields.css_id, "modelfields")
        self.assertNotIn("scrollable", modelfields.css_class)

    def test_form_layout_without_geomfield(self):
        form = NoGeomDummyForm(instance=self.sample_object)
        row = form.helper.layout[0][0]
        self.assertEqual(len(row), 1)

        left_panel = row[0]
        self.assertEqual(left_panel.css_class, "form-left-panel col-12")
        self.assertEqual(len(left_panel), 3)
        self.assertIn("mapentity/_mapentity_form_header.html", left_panel[0].html)
        self.assertEqual(left_panel[1].css_id, "modelfields")
        self.assertIn("form-actions", left_panel[2].css_class)

    def test_translated_fields_layout(self):
        # Test fields for sublanguages are correctly overridden in forms
        form = DummyForm(instance=self.sample_object)
        self.assertIn("name_zh_hant", form.fields)
        self.assertEqual("Name [zh-hant]", form.fields["name_zh_hant"].label)

    def test_m2m_widget(self):
        # Test that M2M have select2 widget
        form = ComplexmodelForm()
        self.assertIn("tags", form.fields)
        self.assertIsInstance(form.fields["tags"].widget, autocomplete.Select2Multiple)

    def test_fk_widget(self):
        # Test that FK have select2 widget
        form = ComplexmodelForm()
        self.assertIn("located_in", form.fields)
        self.assertIsInstance(
            form.fields["located_in"].widget, autocomplete.ListSelect2
        )
        self.assertIn("road", form.fields)
        self.assertIsInstance(form.fields["road"].widget, autocomplete.ListSelect2)

    def test_default_fk_and_m2m_querysets(self):
        # Test that undeclared FK and M2M fields use remote_queryset by default
        form = ComplexmodelForm()
        self.assertCountEqual(
            form.fields["located_in"].queryset,
            [self.city_a, self.city_b],
        )
        self.assertCountEqual(
            form.fields["tags"].queryset,
            [self.tag_t, self.tag_o],
        )

    def test_declared_fk_and_m2m_querysets_not_overridden(self):
        # Test that custom querysets on declared FK and M2M fields are preserved
        form = CustomQuerysetComplexModelForm()
        self.assertIsInstance(
            form.fields["located_in"].widget, autocomplete.ListSelect2
        )
        self.assertCountEqual(
            form.fields["located_in"].queryset,
            [self.city_a],
        )
        self.assertIsInstance(form.fields["tags"].widget, autocomplete.Select2Multiple)
        self.assertCountEqual(
            form.fields["tags"].queryset,
            [self.tag_t],
        )

    def test_ModelMultipleChoiceField_widget(self):
        # Test that ModelMultipleChoiceField have select2 widget
        form = ComplexmodelForm()
        self.assertIn("extra_field_queryset", form.fields)
        self.assertIsInstance(
            form.fields["extra_field_queryset"].widget, autocomplete.Select2Multiple
        )

    def test_MultipleChoiceField_widget(self):
        # Test that MultipleChoiceField have select2 widget
        form = ComplexmodelForm()
        self.assertIn("extra_field_choices", form.fields)
        self.assertIsInstance(
            form.fields["extra_field_choices"].widget, autocomplete.Select2Multiple
        )

    def test_do_not_change_unwanted_widgets(self):
        form = ComplexmodelForm()
        self.assertIn("name_en", form.fields)
        self.assertIsInstance(form.fields["name_en"].widget, forms.TextInput)


class MapEntityRichTextFormTest(TestCase):
    old_setting = app_settings.copy()
    old_setting["MAX_CHARACTERS"] = 10
    new_setting = app_settings.copy()
    new_setting["MAX_CHARACTERS_BY_FIELD"] = {
        "test_app_dummymodel": [{"field": "short_description", "value": 5}]
    }

    @override_settings(MAPENTITY_CONFIG=new_setting)
    def test_max_characters_by_field(self):
        """Test if help text is set with MAX_CHARACTERS_BY_FIELD setting"""
        sample_object = DummyModel.objects.create()

        form = DummyForm(instance=sample_object)
        self.assertNotIn(
            "characters maximum recommended", form.fields["description"].help_text
        )
        self.assertIn(
            "Short description, 5 characters maximum recommended",
            form.fields["short_description"].help_text,
        )

    @override_settings(MAPENTITY_CONFIG=old_setting)
    def test_max_characters_global(self):
        """Test if help text is set with MAX_CHARACTERS setting -> deprecated paramter"""
        sample_object = DummyModel.objects.create()

        form = DummyForm(instance=sample_object)
        for field_name in ["description", "short_description"]:
            self.assertIn(
                "10 characters maximum recommended", form.fields[field_name].help_text
            )


class ComplexModelForm(BaseMultiUpdateForm):
    class Meta:
        model = ComplexModel
        fields = [
            "public_en",
            "public_fr",
            "public_zh_hant",
            "located_in",
            "dummy_model",
            "road",
        ]


class ManikinModelForm(BaseMultiUpdateForm):
    class Meta:
        model = ManikinModel
        fields = ["dummy"]


class MultiUpdateFilterTest(TestCase):
    def setUp(self):
        self.form = ComplexModelForm()

    def test_translated_fields(self):
        fields = list(self.form.fields.keys())
        self.assertIn("public_en", fields)
        self.assertIn("public_fr", fields)
        self.assertIn("public_zh_hant", fields)
        self.assertNotIn("public", fields)

    def test_translated_fields_for_not_registered_model(self):
        form = ManikinModelForm()
        fields = list(form.fields.keys())
        self.assertEqual(["dummy"], fields)

    def test_boolean_fields(self):
        fields = self.form.fields
        for field in ["public_en", "public_fr", "public_zh_hant"]:
            self.assertIsInstance(fields[field], forms.ChoiceField)
            self.assertEqual(
                fields[field].widget.choices,
                [("nothing", "Do nothing"), ("true", "Yes"), ("false", "No")],
            )

    def test_nullable_foreign_key_fields(self):
        fields = self.form.fields
        self.assertIsInstance(fields["located_in"], forms.ChoiceField)
        self.assertIn(("nothing", "Do nothing"), fields["located_in"].widget.choices)
        self.assertIn(("", "Null value"), fields["located_in"].widget.choices)
        self.assertEqual(fields["located_in"].initial, "nothing")

    def test_nullable_but_not_blank_foreign_key_fields(self):
        form = ManikinModelForm()
        fields = form.fields
        self.assertIsInstance(fields["dummy"], forms.ChoiceField)
        self.assertIn(("nothing", "Do nothing"), fields["dummy"].widget.choices)
        self.assertNotIn(("", "Null value"), fields["dummy"].widget.choices)
        self.assertEqual(fields["dummy"].initial, "nothing")

    def test_not_nullable_foreign_key_fields(self):
        fields = self.form.fields
        self.assertIsInstance(fields["road"], forms.ChoiceField)
        self.assertIn(("nothing", "Do nothing"), fields["road"].widget.choices)
        self.assertNotIn(("", "Null"), fields["road"].widget.choices)
        self.assertEqual(fields["road"].initial, "nothing")

    def test_crispy_form(self):
        helper = self.form.helper
        self.assertEqual(helper.form_id, "multi-update-form")
        self.assertEqual(helper.form_method, "post")
        self.assertEqual(helper.inputs[0].name, "cancel")
        self.assertEqual(helper.inputs[1].name, "save")
