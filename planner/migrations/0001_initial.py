import uuid
from django.db import migrations, models

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="Station", fields=[
            ("opis_id", models.CharField(max_length=32, primary_key=True, serialize=False)),
            ("name", models.CharField(max_length=255)),
            ("address", models.CharField(max_length=255)),
            ("city", models.CharField(max_length=100)),
            ("state", models.CharField(db_index=True, max_length=2)),
            ("price", models.DecimalField(decimal_places=8, max_digits=12)),
            ("min_price", models.DecimalField(decimal_places=8, max_digits=12)),
            ("max_price", models.DecimalField(decimal_places=8, max_digits=12)),
            ("source_rows", models.PositiveIntegerField(default=1)),
            ("latitude", models.FloatField(blank=True, null=True)),
            ("longitude", models.FloatField(blank=True, null=True)),
            ("coordinate_source", models.CharField(blank=True, max_length=500)),
            ("coordinate_method", models.CharField(blank=True, max_length=100)),
            ("geocoded_at", models.DateTimeField(blank=True, null=True)),
        ], options={
            "indexes": [models.Index(fields=["latitude", "longitude"], name="station_lat_lon_idx")],
            "constraints": [
                models.CheckConstraint(condition=models.Q(price__gt=0), name="positive_station_price"),
                models.CheckConstraint(condition=(models.Q(latitude__isnull=True, longitude__isnull=True)
                    | models.Q(latitude__isnull=False, longitude__isnull=False,
                        latitude__gte=-90, latitude__lte=90, longitude__gte=-180, longitude__lte=180)),
                    name="valid_coordinate_pair"),
            ],
        }),
        migrations.CreateModel(name="City", fields=[
            ("geonames_id", models.BigIntegerField(primary_key=True, serialize=False)),
            ("name", models.CharField(max_length=200)),
            ("name_key", models.CharField(max_length=200)),
            ("state", models.CharField(max_length=2)),
            ("latitude", models.FloatField()), ("longitude", models.FloatField()),
            ("population", models.BigIntegerField(default=0)),
        ], options={"indexes": [models.Index(fields=["name_key", "state"], name="city_lookup_idx")]}),
        migrations.CreateModel(name="DatasetRevision", fields=[
            ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
            ("revision", models.UUIDField(default=uuid.uuid4)),
            ("import_report", models.JSONField(default=dict)),
            ("source_sha256", models.CharField(blank=True, max_length=64)),
            ("updated_at", models.DateTimeField(auto_now=True)),
        ]),
        migrations.CreateModel(name="SavedPlan", fields=[
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("payload", models.JSONField()), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("expires_at", models.DateTimeField(db_index=True)),
        ]),
    ]
