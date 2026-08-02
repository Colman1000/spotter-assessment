from django.db import models


class FuelStation(models.Model):
    opis_id = models.PositiveBigIntegerField()
    name = models.CharField(max_length=160)
    address = models.CharField(max_length=200)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    rack_id = models.PositiveIntegerField()
    retail_price = models.DecimalField(max_digits=10, decimal_places=8)
    latitude = models.FloatField(null=True, blank=True, db_index=True)
    longitude = models.FloatField(null=True, blank=True, db_index=True)
    geocoding_accuracy = models.CharField(max_length=20, blank=True)
    source_key = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ("opis_id", "rack_id")
        indexes = [
            models.Index(fields=("state", "city"), name="station_state_city_idx"),
            models.Index(fields=("latitude", "longitude"), name="station_coordinates_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"
