import math
import os

import mercantile
from django.conf import settings
from django.contrib import auth
from django.contrib.admin.models import ADDITION, CHANGE, DELETION
from django.contrib.admin.models import LogEntry as BaseLogEntry
from django.contrib.contenttypes.fields import GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.contrib.gis.geos import Polygon
from django.core.exceptions import FieldError, ObjectDoesNotExist
from django.core.files.storage import default_storage
from django.db import connection, models, transaction
from django.db.models import Count, Max
from django.db.utils import OperationalError
from django.urls import NoReverseMatch, reverse
from django.utils.formats import localize
from django.utils.translation import gettext_lazy as _
from paperclip.settings import get_attachment_model
from PIL import Image, ImageDraw, ImageFont
from rest_framework import permissions as rest_permissions
from vectortiles.backends.postgis.functions import TileEnvelope

from mapentity.templatetags.mapentity_tags import humanize_timesince

from .helpers import (
    capture_map_image,
    clone_attachment,
    extract_attributes_html,
    is_file_uptodate,
    smart_urljoin,
)
from .settings import API_SRID, app_settings

# Used to create the matching url name
ENTITY_LIST = "list"
ENTITY_VIEWSET = "drf-viewset"
ENTITY_FORMAT_LIST = "format_list"
ENTITY_DETAIL = "detail"
ENTITY_FILTER = "filter"
ENTITY_MAPIMAGE = "mapimage"
ENTITY_DOCUMENT = "document"
ENTITY_MARKUP = "markup"
ENTITY_DUPLICATE = "duplicate"
ENTITY_CREATE = "add"
ENTITY_MULTI_UPDATE = "multi_update"
ENTITY_UPDATE = "update"
ENTITY_MULTI_DELETE = "multi_delete"
ENTITY_DELETE = "delete"
ENTITY_UPDATE_GEOM = "update_geom"

ENTITY_KINDS = (
    ENTITY_LIST,
    ENTITY_FILTER,
    ENTITY_VIEWSET,
    ENTITY_FORMAT_LIST,
    ENTITY_DETAIL,
    ENTITY_MAPIMAGE,
    ENTITY_DOCUMENT,
    ENTITY_MARKUP,
    ENTITY_CREATE,
    ENTITY_DUPLICATE,
    ENTITY_UPDATE,
    ENTITY_MULTI_UPDATE,
    ENTITY_DELETE,
    ENTITY_MULTI_DELETE,
    ENTITY_UPDATE_GEOM,
)

ENTITY_PERMISSION_CREATE = "add"
ENTITY_PERMISSION_READ = "read"
ENTITY_PERMISSION_UPDATE = "change"
ENTITY_PERMISSION_DELETE = "delete"
ENTITY_PERMISSION_EXPORT = "export"
ENTITY_PERMISSION_UPDATE_GEOM = "change_geom"

ENTITY_PERMISSIONS = (
    ENTITY_PERMISSION_CREATE,
    ENTITY_PERMISSION_READ,
    ENTITY_PERMISSION_UPDATE,
    ENTITY_PERMISSION_UPDATE_GEOM,
    ENTITY_PERMISSION_DELETE,
    ENTITY_PERMISSION_EXPORT,
)


class MapEntityRestPermissions(rest_permissions.DjangoModelPermissions):
    perms_map = {
        "GET": ["%(app_label)s.read_%(model_name)s"],
        "OPTIONS": ["%(app_label)s.read_%(model_name)s"],
        "HEAD": ["%(app_label)s.read_%(model_name)s"],
        "POST": ["%(app_label)s.add_%(model_name)s"],
        "PUT": ["%(app_label)s.change_%(model_name)s"],
        "PATCH": ["%(app_label)s.change_%(model_name)s"],
        "DELETE": ["%(app_label)s.delete_%(model_name)s"],
    }


class DuplicateMixin:
    can_duplicate = True

    def get_duplicate_url(self):
        if self.can_duplicate:
            return reverse(self._entity.url_name(ENTITY_DUPLICATE), args=[str(self.pk)])
        return None

    def duplicate(self, **kwargs):
        if not self.can_duplicate:
            return None
        sid = transaction.savepoint()
        try:
            avoid_fields = kwargs.pop("avoid_fields", [])
            attachments = kwargs.pop("attachments", {})
            skip_attachments = kwargs.pop("skip_attachments", False)
            clone = self._meta.model.objects.get(pk=self.pk)
            clone.pk = None
            setattr(clone, clone._meta.pk.name, None)
            for key, value in kwargs.items():
                if key not in avoid_fields:
                    if callable(value):
                        setattr(clone, key, value(getattr(self, key)))
                    else:
                        setattr(clone, key, value)
            clone.save()

            # Scan fields to get relations
            fields = clone._meta.get_fields()
            for field in fields:
                if field.name not in avoid_fields:
                    # Manage M2M fields by replicating all related records
                    # found on parent "obj" into "clone"
                    if not field.auto_created and field.many_to_many:
                        for row in getattr(self, field.name).all():
                            getattr(clone, field.name).add(row)

                    # Manage 1-N and 1-1 relations by cloning child objects
                    if field.auto_created and field.is_relation:
                        if field.many_to_many:
                            # do nothing
                            pass
                        else:
                            # provide "clone" object to replace "obj"
                            # on remote field
                            attrs = {
                                field.remote_field.name: clone,
                                "skip_attachments": True,
                            }
                            children = field.related_model.objects.filter(
                                **{field.remote_field.name: self}
                            )

                            for child in children:
                                child.duplicate(**attrs)

            if not skip_attachments:
                for attachment in get_attachment_model().objects.filter(
                    object_id=self.pk, content_type_id=self.get_content_type_id()
                ):
                    attachments["content_object"] = clone
                    clone_attachment(attachment, "attachment_file", attachments)
            transaction.savepoint_commit(sid)
        except Exception as exc:
            transaction.savepoint_rollback(sid)
            raise exc
        return clone


class BaseMapEntityMixin(DuplicateMixin, models.Model):
    _entity = None
    capture_map_image_waitfor = ".maplibre-tile-loaded"  # faire attention à ceci au moment de mettre en place le control de capture

    class Meta:
        abstract = True

    def get_absolute_url(self):
        return self.get_detail_url()

    @classmethod
    def get_entity_kind_permission(cls, entity_kind):
        operations = {
            ENTITY_CREATE: ENTITY_PERMISSION_CREATE,
            ENTITY_DUPLICATE: ENTITY_PERMISSION_CREATE,
            ENTITY_UPDATE: ENTITY_PERMISSION_UPDATE,
            ENTITY_UPDATE_GEOM: ENTITY_PERMISSION_UPDATE_GEOM,
            ENTITY_MULTI_UPDATE: ENTITY_PERMISSION_UPDATE,
            ENTITY_DELETE: ENTITY_PERMISSION_DELETE,
            ENTITY_MULTI_DELETE: ENTITY_PERMISSION_DELETE,
            ENTITY_DETAIL: ENTITY_PERMISSION_READ,
            ENTITY_LIST: ENTITY_PERMISSION_READ,
            ENTITY_FILTER: ENTITY_PERMISSION_READ,
            ENTITY_VIEWSET: ENTITY_PERMISSION_READ,
            ENTITY_MARKUP: ENTITY_PERMISSION_READ,
            ENTITY_FORMAT_LIST: ENTITY_PERMISSION_EXPORT,
            ENTITY_MAPIMAGE: ENTITY_PERMISSION_EXPORT,
            ENTITY_DOCUMENT: ENTITY_PERMISSION_EXPORT,
        }
        perm = operations.get(entity_kind, entity_kind)
        assert perm in ENTITY_PERMISSIONS
        return perm

    @classmethod
    def get_permission_codename(cls, entity_kind):
        perm = cls.get_entity_kind_permission(entity_kind)
        opts = cls._meta
        appname = opts.app_label.lower()
        if opts.proxy:
            proxied = opts.proxy_for_model._meta
            appname = (
                proxied.app_label.lower()
                if proxied.app_label.lower() != "admin"
                else appname
            )
        return f"{appname}.{auth.get_permission_codename(perm, opts)}"

    @classmethod
    def latest_updated_with_count(cls, **kwargs):
        try:
            qs = cls.objects.all()
            z, x, y = kwargs.get("z"), kwargs.get("x"), kwargs.get("y")
            if z is not None and x is not None and y is not None:
                zi, xi, yi = int(z), int(x), int(y)
                geom_field = getattr(
                    cls, "main_geom_field", app_settings["GEOM_FIELD_NAME"]
                )
                margin = 256 / 4096
                if connection.vendor == "postgresql":
                    qs = qs.filter(
                        **{
                            f"{geom_field}__bboverlaps": TileEnvelope(
                                zi, xi, yi, margin=margin
                            )
                        }
                    )
                else:
                    west, south, east, north = mercantile.xy_bounds(xi, yi, zi)
                    buffer_size = (east - west) * margin
                    webmercator_max = 20037508.342789244
                    extent = Polygon.from_bbox(
                        (
                            max(-webmercator_max, west - buffer_size),
                            max(-webmercator_max, south - buffer_size),
                            min(webmercator_max, east + buffer_size),
                            min(webmercator_max, north + buffer_size),
                        )
                    )
                    extent.srid = 3857
                    geom_field_obj = cls._meta.get_field(geom_field)
                    target_srid = getattr(geom_field_obj, "srid", 4326) or 4326
                    if target_srid != 3857:
                        extent.transform(target_srid)
                    qs = qs.filter(**{f"{geom_field}__intersects": extent})

            # Aggregate Max date and Count in one query
            date_field = app_settings["DATE_UPDATE_FIELD_NAME"]
            agg = qs.aggregate(latest=Max(date_field), count=Count("pk"))
            return agg["latest"], agg["count"]
        except (cls.DoesNotExist, FieldError):
            return None, 0

    @classmethod
    def latest_updated(cls, **kwargs):
        latest, count = cls.latest_updated_with_count(**kwargs)
        return latest

    def get_date_update(self):
        try:
            fname = app_settings["DATE_UPDATE_FIELD_NAME"]
            return getattr(self, fname)
        except AttributeError:
            return None

    def get_geom(self):
        """Get main geometry field."""
        return getattr(self, app_settings["GEOM_FIELD_NAME"], None)

    def delete(self, *args, **kwargs):
        # Delete map image capture when delete object
        image_path = self.get_map_image_path()
        if default_storage.exists(image_path):
            default_storage.delete(image_path)
        super().delete(*args, **kwargs)

    @classmethod
    def get_layer_url(cls):
        return (
            "/api/"
            + cls._meta.model_name.lower()
            + "/drf/"
            + cls._meta.model_name.lower()
            + "s.geojson"
        )

    @classmethod
    def get_mvt_url(cls):
        return (
            "/api/"
            + cls._meta.model_name.lower()
            + "/drf/"
            + cls._meta.model_name.lower()
            + "s/mvt/{z}/{x}/{y}"
        )

    @classmethod
    def get_tilejson_url(cls):
        return (
            "/api/"
            + cls._meta.model_name.lower()
            + "/drf/"
            + cls._meta.model_name.lower()
            + "s/tilejson"
        )

    @classmethod
    def get_geojson_list_url(cls):
        return reverse(
            f"{cls._meta.app_label.lower()}:{cls._meta.model_name.lower()}-drf-list",
            kwargs={"format": "geojson"},
        )

    @classmethod
    def get_list_url(cls):
        return reverse(cls._entity.url_name(ENTITY_LIST))

    @classmethod
    def get_datatablelist_url(cls):
        return reverse(
            f"{cls._meta.app_label.lower()}:{cls._meta.model_name.lower()}-drf-list",
            kwargs={"format": "datatables"},
        )

    @classmethod
    def get_filter_url(cls):
        return reverse(cls._entity.url_name(ENTITY_FILTER))

    def get_geojson_detail_url(self):
        return reverse(
            f"{self._meta.app_label.lower()}:{self._meta.model_name.lower()}-drf-detail",
            kwargs={"format": "geojson", "pk": self.pk},
        )

    @classmethod
    def get_format_list_url(cls):
        return reverse(cls._entity.url_name(ENTITY_FORMAT_LIST))

    @classmethod
    def get_add_url(cls):
        return reverse(cls._entity.url_name(ENTITY_CREATE))

    @classmethod
    def get_generic_detail_url(cls):
        return reverse(cls._entity.url_name(ENTITY_DETAIL), args=[str(0)])

    def get_detail_url(self):
        return reverse(self._entity.url_name(ENTITY_DETAIL), args=[str(self.pk)])

    def get_popup_url(self):
        return reverse(
            f"{self._meta.app_label.lower()}:{self._meta.model_name.lower()}-drf-popup-content",
            kwargs={"pk": self.pk},
        )

    @property
    def map_image_url(self):
        return self.get_map_image_url()

    def get_map_image_url(self):
        return reverse(self._entity.url_name(ENTITY_MAPIMAGE), args=[str(self.pk)])

    def get_document_url(self):
        return reverse(self._entity.url_name(ENTITY_DOCUMENT), args=[str(self.pk)])

    def get_update_url(self):
        return reverse(self._entity.url_name(ENTITY_UPDATE), args=[str(self.pk)])

    @classmethod
    def get_multi_update_url(self):
        return reverse(self._entity.url_name(ENTITY_MULTI_UPDATE))

    def get_delete_url(self):
        return reverse(self._entity.url_name(ENTITY_DELETE), args=[str(self.pk)])

    @classmethod
    def get_multi_delete_url(self):
        return reverse(self._entity.url_name(ENTITY_MULTI_DELETE))

    # map image
    def get_map_image_extent(self, srid=API_SRID):
        fieldname = app_settings["GEOM_FIELD_NAME"]
        obj = getattr(self, fieldname)
        obj.transform(srid)
        return obj.extent

    def get_map_image_aspect(self):
        return 1.0

    def prepare_map_image(self, rooturl):
        path = self.get_map_image_path()
        # Do nothing if image is up-to-date
        if is_file_uptodate(path, self.get_date_update()):
            return False
        if self.get_geom() is None:
            size = app_settings["MAP_CAPTURE_SIZE"]
            image = Image.new("RGB", (size, size), color=(192, 192, 192))
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 24
            )
            draw = ImageDraw.Draw(image)
            draw.text(
                (10, 10), "This object has no geometry", font=font, fill=(0, 0, 0)
            )
            image.save(path)
            return True
        url = smart_urljoin(rooturl, self.get_detail_url())
        extent = self.get_map_image_extent(3857)
        length = max(extent[2] - extent[0], extent[3] - extent[1])
        if length:
            hint_size = app_settings["MAP_CAPTURE_SIZE"]
            length_per_tile = 256 * length / hint_size
            RADIUS = 6378137
            CIRCUM = 2 * math.pi * RADIUS
            zoom = round(math.log(CIRCUM / length_per_tile, 2))
            size = math.ceil(length * 1.1 * 256 * 2**zoom / CIRCUM)
        else:
            size = app_settings["MAP_CAPTURE_SIZE"]
        printcontext = (
            self.get_printcontext() if hasattr(self, "get_printcontext") else None
        )
        capture_map_image(
            url,
            path,
            size=size,
            aspect=self.get_map_image_aspect(),
            waitfor=self.capture_map_image_waitfor,
            printcontext=printcontext,
        )
        return True

    def get_map_image_path(self):
        """Get relative path to map image in storage."""
        return os.path.join("maps", f"{self._meta.model_name}-{self.pk}.png")

    def get_attributes_html(self, request):
        return extract_attributes_html(self.get_detail_url(), request)

    @classmethod
    def get_content_type_id(cls):
        try:
            return ContentType.objects.get_for_model(cls).pk
        except OperationalError:  # table is not yet created
            return None

    @property
    def creator(self):
        log_entry = (
            LogEntry.objects.filter(
                content_type_id=self.get_content_type_id(),
                object_id=self.pk,
                action_flag=ADDITION,
            )
            .order_by("pk")
            .last()
        )
        return log_entry and log_entry.user

    @property
    def authors(self):
        return (
            auth.get_user_model()
            .objects.filter(
                logentry__content_type_id=self.get_content_type_id(),
                logentry__object_id=self.pk,
            )
            .distinct()
        )

    @property
    def last_author(self):
        return self.authors.order_by("logentry__pk").last()

    def is_public(self):
        "Override this method to allow unauthenticated access to attachments"
        return False

    @property
    def map_image_path(self):
        """Get full path to map image in storage."""
        return default_storage.path(self.get_map_image_path())

    def get_display_label(self):
        """Get a string label to display the object in links."""
        return str(self)

    @property
    def name_display(self):
        return f'<a href="{self.get_detail_url()}">{self.get_display_label()}</a>'

    @classmethod
    def geom_fields(cls):
        """return all field name sublassed from GeometryField or GeneratedField with OutputField subclassed from GeometryField"""
        return [
            field.name
            for field in cls._meta.get_fields()
            if hasattr(field, "geom_type")
            or (
                hasattr(field, "output_field")
                and hasattr(field.output_field, "geom_type")
            )
        ]

    main_geom_field = app_settings["GEOM_FIELD_NAME"]

    @classmethod
    def get_main_geom(self):
        """Get main geometry field."""
        return self.main_geom_field


class MapEntityMixin(BaseMapEntityMixin):
    attachments = GenericRelation(settings.PAPERCLIP_ATTACHMENT_MODEL)

    class Meta:
        abstract = True


class LogEntry(BaseMapEntityMixin, BaseLogEntry):
    geom = None
    object_verbose_name = _("object")
    can_duplicate = False

    class Meta:
        proxy = True
        app_label = "mapentity"
        permissions = (("read_logentry", "Can read log entries"),)

    def __str__(self):
        return f"{self.action_time} - {self.user} - {self.object_display} - {self.action_flag_display}"

    def get_display_label(self):
        return str(self.pk)

    @property
    def action_flag_display(self):
        return {
            ADDITION: _("Added"),
            CHANGE: _("Changed"),
            DELETION: _("Deleted"),
        }[self.action_flag]

    @property
    def action_time_display(self):
        return f"{localize(self.action_time)} ({humanize_timesince(self.action_time)})"

    @property
    def object_display(self):
        model_str = str(self.content_type)
        try:
            obj = self.get_edited_object()
            assert obj._entity, f"Unregistered model {model_str}"
            obj_url = obj.get_detail_url()
        except (ObjectDoesNotExist, NoReverseMatch, AssertionError):
            return f"{model_str} {self.object_repr}"
        else:
            return f'<a data-pk="{obj.pk}" href="{obj_url}" >{model_str} {self.object_repr}</a>'

    def get_date_update(self):
        return self.action_time

    @classmethod
    def latest_updated_with_count(cls, **kwargs):
        try:
            from django.db.models import Count, Max

            agg = cls.objects.only("action_time").aggregate(
                latest=Max("action_time"), count=Count("pk")
            )
            return agg["latest"], agg["count"]
        except (cls.DoesNotExist, FieldError):
            return None, 0

    @classmethod
    def latest_updated(cls, **kwargs):
        latest, count = cls.latest_updated_with_count(**kwargs)
        return latest
