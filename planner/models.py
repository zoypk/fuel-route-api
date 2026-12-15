import uuid
from django.db import models
from django.db.models import Q


class Station(models.Model):
    opis_id = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    price = models.DecimalField(max_digits=12, decimal_places=8)
    min_price = models.DecimalField(max_digits=12, decimal_places=8)
    max_price = models.DecimalField(max_digits=12, decimal_places=8)
    source_rows = models.PositiveIntegerField(default=1)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    coordinate_source = models.CharField(max_length=500, blank=True)
    coordinate_method = models.CharField(max_length=100, blank=True)
    geocoded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["latitude", "longitude"], name="station_lat_lon_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name="positive_station_price"),
            models.CheckConstraint(condition=(Q(latitude__isnull=True, longitude__isnull=True)
                | Q(latitude__isnull=False, longitude__isnull=False,
                    latitude__gte=-90, latitude__lte=90, longitude__gte=-180, longitude__lte=180)),
                name="valid_coordinate_pair"),
        ]


class City(models.Model):
    geonames_id = models.BigIntegerField(primary_key=True)
    name = models.CharField(max_length=200)
    name_key = models.CharField(max_length=200)
    state = models.CharField(max_length=2)
    latitude = models.FloatField()
    longitude = models.FloatField()
    population = models.BigIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["name_key", "state"], name="city_lookup_idx")]


class DatasetRevision(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    revision = models.UUIDField(default=uuid.uuid4)
    import_report = models.JSONField(default=dict)
    source_sha256 = models.CharField(max_length=64, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class SavedPlan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
