import csv
import hashlib
import io
import re
import zipfile
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from routes.models import FuelStation

EXPECTED_COLUMNS = (
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Rack ID",
    "Retail Price",
)
CENSUS_BATCH_URL = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
GEONAMES_POSTAL_URL = "https://download.geonames.org/export/zip/US.zip"


class Command(BaseCommand):
    help = "Stream fuel stations from the assessment CSV into the indexed station table."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", type=Path)
        parser.add_argument(
            "--geocode",
            action="store_true",
            help="Geocode missing station coordinates with the free US Census batch service.",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Delete existing stations before importing the supplied file.",
        )

    def handle(self, *args, **options):
        path = options["csv_path"]
        if not path.is_file():
            raise CommandError(f"CSV file does not exist: {path}")

        if options["replace"]:
            FuelStation.objects.all().delete()

        imported = self._import(path)
        self.stdout.write(self.style.SUCCESS(f"Imported or updated {imported} station rows."))

        if options["geocode"]:
            matched, unmatched = self._geocode_missing()
            self.stdout.write(
                f"Census address geocoding: {matched} matched, {unmatched} unmatched."
            )
            fallback_matched = self._apply_city_fallback()
            remaining = FuelStation.objects.filter(latitude__isnull=True).count()
            self.stdout.write(
                self.style.SUCCESS(
                    f"GeoNames city fallback: {fallback_matched} matched, {remaining} unmatched."
                )
            )

    @transaction.atomic
    def _import(self, path: Path) -> int:
        batch = []
        processed = 0
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as source:
                reader = csv.DictReader(source)
                if tuple(reader.fieldnames or ()) != EXPECTED_COLUMNS:
                    raise CommandError(
                        "Unexpected CSV columns. Expected: " + ", ".join(EXPECTED_COLUMNS)
                    )
                for line_number, row in enumerate(reader, start=2):
                    batch.append(self._station_from_row(row, line_number))
                    if len(batch) == 500:
                        self._upsert(batch)
                        processed += len(batch)
                        batch.clear()
                if batch:
                    self._upsert(batch)
                    processed += len(batch)
        except (OSError, UnicodeError) as exc:
            raise CommandError(f"Unable to read {path}: {exc}") from exc
        return processed

    @staticmethod
    def _station_from_row(row: dict[str, str], line_number: int) -> FuelStation:
        try:
            values = [row[column].strip() for column in EXPECTED_COLUMNS]
            if not all(values):
                raise ValueError("all columns are required")
            price = Decimal(row["Retail Price"])
            opis_id = int(row["OPIS Truckstop ID"])
            rack_id = int(row["Rack ID"])
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise CommandError(f"Invalid station data on CSV line {line_number}: {exc}") from exc

        source_key = hashlib.sha256("\x1f".join(values).encode()).hexdigest()
        return FuelStation(
            opis_id=opis_id,
            name=row["Truckstop Name"].strip(),
            address=row["Address"].strip(),
            city=row["City"].strip(),
            state=row["State"].strip().upper(),
            rack_id=rack_id,
            retail_price=price,
            source_key=source_key,
        )

    @staticmethod
    def _upsert(stations: list[FuelStation]):
        # PostgreSQL rejects duplicate conflict targets within one INSERT statement.
        stations = list({station.source_key: station for station in stations}.values())
        FuelStation.objects.bulk_create(
            stations,
            batch_size=500,
            update_conflicts=True,
            unique_fields=("source_key",),
            update_fields=(
                "opis_id",
                "name",
                "address",
                "city",
                "state",
                "rack_id",
                "retail_price",
            ),
        )

    def _geocode_missing(self) -> tuple[int, int]:
        matched = 0
        unmatched = 0
        missing = FuelStation.objects.filter(latitude__isnull=True).order_by("pk")
        batch = []
        for station in missing.iterator(chunk_size=1000):
            batch.append(station)
            if len(batch) == 10_000:
                batch_matched = self._geocode_batch(batch)
                matched += batch_matched
                unmatched += len(batch) - batch_matched
                batch.clear()
        if batch:
            batch_matched = self._geocode_batch(batch)
            matched += batch_matched
            unmatched += len(batch) - batch_matched
        return matched, unmatched

    def _geocode_batch(self, stations: list[FuelStation]) -> int:
        payload = io.StringIO(newline="")
        writer = csv.writer(payload)
        for station in stations:
            writer.writerow((station.pk, station.address, station.city, station.state, ""))

        try:
            response = httpx.post(
                CENSUS_BATCH_URL,
                data={"benchmark": "Public_AR_Current"},
                files={"addressFile": ("stations.csv", payload.getvalue(), "text/csv")},
                timeout=120,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise CommandError(f"Census batch geocoding failed: {exc}") from exc

        by_id = {station.pk: station for station in stations}
        updates = []
        try:
            for row in csv.reader(io.StringIO(response.text)):
                if len(row) < 6 or row[2].casefold() != "match":
                    continue
                station = by_id.get(int(row[0]))
                if station is None:
                    continue
                longitude, latitude = row[5].split(",", maxsplit=1)
                station.longitude = float(longitude)
                station.latitude = float(latitude)
                station.geocoding_accuracy = row[3][:20]
                updates.append(station)
        except (IndexError, TypeError, ValueError) as exc:
            raise CommandError("Census returned an unexpected response format.") from exc

        FuelStation.objects.bulk_update(
            updates,
            fields=("longitude", "latitude", "geocoding_accuracy"),
            batch_size=500,
        )
        return len(updates)

    def _apply_city_fallback(self) -> int:
        stations_by_place = defaultdict(list)
        missing_stations = FuelStation.objects.filter(latitude__isnull=True).only(
            "pk", "city", "state", "latitude", "longitude", "geocoding_accuracy"
        )
        for station in missing_stations.iterator(chunk_size=1000):
            key = (self._normalise_place(station.city), station.state.upper())
            stations_by_place[key].append(station)
        if not stations_by_place:
            return 0

        try:
            response = httpx.get(GEONAMES_POSTAL_URL, timeout=120, follow_redirects=True)
            response.raise_for_status()
            archive = zipfile.ZipFile(io.BytesIO(response.content))
            data_file = next(name for name in archive.namelist() if name.casefold() == "us.txt")
        except (httpx.HTTPError, zipfile.BadZipFile, StopIteration) as exc:
            raise CommandError(f"GeoNames city fallback download failed: {exc}") from exc

        totals: dict[tuple[str, str], list[float | int]] = {}
        with archive.open(data_file) as raw_file:
            source = io.TextIOWrapper(raw_file, encoding="utf-8")
            for row in csv.reader(source, delimiter="\t"):
                if len(row) < 11:
                    continue
                key = (self._normalise_place(row[2]), row[4].upper())
                if key not in stations_by_place:
                    continue
                try:
                    latitude, longitude = float(row[9]), float(row[10])
                except ValueError:
                    continue
                total = totals.setdefault(key, [0.0, 0.0, 0])
                total[0] += latitude
                total[1] += longitude
                total[2] += 1

        updates = []
        for key, (latitude_sum, longitude_sum, count) in totals.items():
            for station in stations_by_place[key]:
                station.latitude = latitude_sum / count
                station.longitude = longitude_sum / count
                station.geocoding_accuracy = "city"
                updates.append(station)
        FuelStation.objects.bulk_update(
            updates,
            fields=("latitude", "longitude", "geocoding_accuracy"),
            batch_size=500,
        )
        return len(updates)

    @staticmethod
    def _normalise_place(value: str) -> str:
        return re.sub(r"[^a-z0-9]", "", value.casefold())
