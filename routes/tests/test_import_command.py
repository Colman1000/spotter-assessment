import hashlib
import io
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from routes.management.commands.import_fuel_prices import Command
from routes.models import FuelStation
from routes.tests.factories import station

HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
ROW = '7,WOODSHED OF BIG CABIN,"I-44, EXIT 283 & US-69",Big Cabin,OK,307,3.00733333\n'


class ImportFuelPricesTests(TestCase):
    def test_streams_and_deduplicates_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prices.csv"
            path.write_text(HEADER + ROW + ROW, encoding="utf-8")
            call_command("import_fuel_prices", path)

        self.assertEqual(FuelStation.objects.count(), 1)
        imported = FuelStation.objects.get()
        self.assertEqual(imported.opis_id, 7)
        self.assertEqual(str(imported.retail_price), "3.00733333")

    def test_rejects_wrong_columns_without_partial_import(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prices.csv"
            path.write_text("id,name\n1,test\n", encoding="utf-8")
            with self.assertRaises(CommandError):
                call_command("import_fuel_prices", path)

        self.assertFalse(FuelStation.objects.exists())

    @patch("routes.management.commands.import_fuel_prices.httpx.get")
    def test_city_fallback_is_not_called_without_geocode_flag(self, get):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prices.csv"
            path.write_text(HEADER + ROW, encoding="utf-8")
            call_command("import_fuel_prices", path)

        get.assert_not_called()

    def test_source_key_is_stable(self):
        expected = hashlib.sha256(
            "\x1f".join(
                [
                    "7",
                    "WOODSHED OF BIG CABIN",
                    "I-44, EXIT 283 & US-69",
                    "Big Cabin",
                    "OK",
                    "307",
                    "3.00733333",
                ]
            ).encode()
        ).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prices.csv"
            path.write_text(HEADER + ROW, encoding="utf-8")
            call_command("import_fuel_prices", path)

        self.assertEqual(FuelStation.objects.get().source_key, expected)

    @patch("routes.management.commands.import_fuel_prices.httpx.get")
    def test_city_fallback_uses_geonames_us_postal_places(self, get):
        imported = station(7, None)
        imported.city = "Big Cabin"
        imported.state = "OK"
        imported.latitude = None
        imported.longitude = None
        imported.save()

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "not data")
            archive.writestr(
                "US.txt",
                "US\t74332\tBig Cabin\tOklahoma\tOK\tCraig\t035\t\t\t36.537\t-95.221\t4\n",
            )
        get.return_value.content = buffer.getvalue()
        get.return_value.raise_for_status.return_value = None

        matched = Command()._apply_city_fallback()

        imported.refresh_from_db()
        self.assertEqual(matched, 1)
        self.assertAlmostEqual(imported.latitude, 36.537)
        self.assertEqual(imported.geocoding_accuracy, "city")

    @patch("routes.management.commands.import_fuel_prices.httpx.post")
    def test_census_batch_coordinates_are_stored(self, post):
        imported = station(7, None)
        imported.latitude = None
        imported.longitude = None
        imported.save()
        post.return_value.text = (
            f'{imported.pk},"input",Match,Exact,"matched","-95.221,36.537",123,L\n'
        )
        post.return_value.raise_for_status.return_value = None

        matched = Command()._geocode_batch([imported])

        imported.refresh_from_db()
        self.assertEqual(matched, 1)
        self.assertAlmostEqual(imported.longitude, -95.221)
        self.assertEqual(imported.geocoding_accuracy, "Exact")
