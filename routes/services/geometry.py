from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_LATITUDE_DEGREE = 69.0


@dataclass(frozen=True)
class RouteSample:
    longitude: float
    latitude: float
    progress_miles: float


def decode_polyline(encoded: str, precision: int = 5) -> list[list[float]]:
    coordinates = []
    latitude = longitude = index = 0
    factor = 10**precision

    while index < len(encoded):
        deltas = []
        for _ in range(2):
            result = shift = 0
            while True:
                if index >= len(encoded):
                    raise ValueError("Invalid encoded polyline")
                value = ord(encoded[index]) - 63
                index += 1
                result |= (value & 0x1F) << shift
                shift += 5
                if value < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)

        latitude += deltas[0]
        longitude += deltas[1]
        coordinates.append(
            [round(longitude / factor, precision), round(latitude / factor, precision)]
        )

    return coordinates


def haversine_miles(first: tuple[float, float], second: tuple[float, float]) -> float:
    lon1, lat1 = map(radians, first)
    lon2, lat2 = map(radians, second)
    delta_lon = lon2 - lon1
    delta_lat = lat2 - lat1
    value = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * asin(sqrt(value))


def sample_route(coordinates: list[list[float]], interval_miles: float = 3.0) -> list[RouteSample]:
    if len(coordinates) < 2:
        return []

    samples = [RouteSample(*coordinates[0], 0.0)]
    progress = 0.0
    for start, finish in zip(coordinates, coordinates[1:], strict=False):
        segment = haversine_miles(tuple(start), tuple(finish))
        if segment == 0:
            continue
        steps = max(1, round(segment / interval_miles))
        for step in range(1, steps + 1):
            ratio = step / steps
            samples.append(
                RouteSample(
                    longitude=start[0] + ((finish[0] - start[0]) * ratio),
                    latitude=start[1] + ((finish[1] - start[1]) * ratio),
                    progress_miles=progress + (segment * ratio),
                )
            )
        progress += segment
    return samples


class RouteGrid:
    def __init__(self, samples: list[RouteSample], cell_degrees: float):
        self.cell_degrees = cell_degrees
        self.cells: dict[tuple[int, int], list[RouteSample]] = defaultdict(list)
        for sample in samples:
            self.cells[self._key(sample.longitude, sample.latitude)].append(sample)

    def _key(self, longitude: float, latitude: float) -> tuple[int, int]:
        return int(longitude // self.cell_degrees), int(latitude // self.cell_degrees)

    def nearest(self, longitude: float, latitude: float) -> tuple[float, float] | None:
        x, y = self._key(longitude, latitude)
        nearby = []
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                nearby.extend(self.cells.get((x + dx, y + dy), ()))
        if not nearby:
            return None
        closest = min(
            nearby,
            key=lambda sample: haversine_miles(
                (longitude, latitude), (sample.longitude, sample.latitude)
            ),
        )
        distance = haversine_miles((longitude, latitude), (closest.longitude, closest.latitude))
        return distance, closest.progress_miles
