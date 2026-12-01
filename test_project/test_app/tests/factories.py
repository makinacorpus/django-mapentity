import random

import factory
from django.contrib.gis.geos import LineString, Point, Polygon

from test_project.test_app.models import (
    City,
    ComplexModel,
    DummyModel,
    ManikinModel,
    Road,
    Sector,
    Tag,
)


class TagFactory(factory.django.DjangoModelFactory):
    label = factory.Sequence(lambda n: f"Tag {n}")

    class Meta:
        model = Tag


class CityFactory(factory.django.DjangoModelFactory):
    name = factory.Sequence(lambda n: f"City {n}")

    @factory.lazy_attribute
    def geom(self):
        points = [
            (random.uniform(-1.5, 5.0), random.uniform(41.0, 50.0)) for _ in range(3)
        ]
        points.append(points[0])
        return Polygon(points, srid=4326)

    class Meta:
        model = City


class RoadFactory(factory.django.DjangoModelFactory):
    name = factory.Sequence(lambda n: f"Road {n}")
    name_fr = factory.Sequence(lambda n: f"Road {n}")

    @factory.lazy_attribute
    def geom(self):
        points = [
            (random.uniform(-1.5, 5.0), random.uniform(41.0, 50.0)) for _ in range(2)
        ]
        return LineString(points, srid=4326)

    class Meta:
        model = Road


class SectorFactory(factory.django.DjangoModelFactory):
    code = factory.Sequence(lambda n: f"#{n}")  # id (!) with max_length=6
    name = factory.Sequence(lambda n: f"Name {n}")

    class Meta:
        model = Sector


class DummyModelFactory(factory.django.DjangoModelFactory):
    name = "a dummy model"
    short_description = "a dummy model with a dummy name, a dummy geom, dummy tags, dummy makinins. It is the perfect object to make tests"

    @factory.lazy_attribute
    def geom(self):
        x = random.randint(-150, 500)
        y = random.randint(4100, 5000)
        return Point(x / 100, y / 100, srid=4326)

    @factory.post_generation
    def tags(obj, create, extracted=None, **kwargs):
        if create:
            if extracted:
                for tag in extracted:
                    obj.tags.add(tag)
            else:
                obj.tags.add(TagFactory.create())

    @factory.post_generation
    def makinins(obj, create, extracted=None, **kwargs):
        if create:
            if extracted:
                for manikin in extracted:
                    manikin.dummy = obj
                    manikin.save(update_fields=["dummy"])
            else:
                ManikinModel.objects.create(dummy=obj)

    class Meta:
        model = DummyModel


class ComplexModelFactory(factory.django.DjangoModelFactory):
    name = "geo point"
    internal_reference = "QF536-321"

    @factory.lazy_attribute
    def geom(self):
        x = random.randint(-150, 500)
        y = random.randint(4100, 5000)
        return Point(x / 100, y / 100, srid=4326)

    @factory.post_generation
    def tags(obj, create, extracted=None, **kwargs):
        if create:
            if extracted:
                for tag in extracted:
                    obj.tags.add(tag)
            else:
                obj.tags.add(TagFactory.create())

    @factory.lazy_attribute
    def road(self):
        return RoadFactory.create()

    @factory.lazy_attribute
    def dummy_model(self):
        return DummyModelFactory.create()

    @factory.lazy_attribute
    def located_in(self):
        return CityFactory.create()

    class Meta:
        model = ComplexModel
