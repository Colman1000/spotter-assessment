from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings

from routes.exceptions import FuelPlanUnavailable
from routes.models import FuelStation
from routes.services.geometry import MILES_PER_LATITUDE_DEGREE, RouteGrid, sample_route
from routes.services.routing import Route


@dataclass(frozen=True)
class StationOnRoute:
    station: FuelStation
    progress_miles: float
    detour_miles: float


class FuelPlanner:
    def __init__(self, route: Route):
        self.route = route
        self.range_miles = settings.VEHICLE_RANGE_MILES
        self.mpg = settings.VEHICLE_MPG
        self.corridor_miles = settings.STATION_CORRIDOR_MILES

    def build(self) -> dict:
        stations = self._stations_on_route()
        if not stations:
            raise FuelPlanUnavailable()
        selected, estimated_cost, trip_miles = self._least_cost_path(stations)
        if not selected:
            raise FuelPlanUnavailable(
                "The available station data cannot satisfy the vehicle's 500-mile range."
            )

        gallons = Decimal(str(trip_miles / self.mpg)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        return {
            "vehicle_range_miles": self.range_miles,
            "fuel_efficiency_mpg": self.mpg,
            "station_corridor_miles": self.corridor_miles,
            "estimated_gallons": float(gallons),
            "estimated_cost_usd": float(estimated_cost.quantize(Decimal("0.01"), ROUND_HALF_UP)),
            "stops": [self._serialize_stop(item) for item in selected],
        }

    def _stations_on_route(self) -> list[StationOnRoute]:
        coordinates = self.route.geometry["coordinates"]
        samples = sample_route(coordinates)
        cell_size = self.corridor_miles / MILES_PER_LATITUDE_DEGREE
        grid = RouteGrid(samples, cell_degrees=cell_size)

        longitudes = [point[0] for point in coordinates]
        latitudes = [point[1] for point in coordinates]
        latitude_margin = self.corridor_miles / MILES_PER_LATITUDE_DEGREE
        longitude_margin = latitude_margin * 1.7
        candidates = FuelStation.objects.filter(
            latitude__isnull=False,
            longitude__isnull=False,
            latitude__range=(min(latitudes) - latitude_margin, max(latitudes) + latitude_margin),
            longitude__range=(
                min(longitudes) - longitude_margin,
                max(longitudes) + longitude_margin,
            ),
        ).only(
            "opis_id",
            "name",
            "address",
            "city",
            "state",
            "retail_price",
            "latitude",
            "longitude",
        )

        located = []
        seen_opis_ids = set()
        for station in candidates.iterator(chunk_size=500):
            nearest = grid.nearest(station.longitude, station.latitude)
            if nearest is None or nearest[0] > self.corridor_miles:
                continue
            if station.opis_id in seen_opis_ids:
                continue
            seen_opis_ids.add(station.opis_id)
            located.append(
                StationOnRoute(
                    station=station,
                    progress_miles=min(nearest[1], self.route.distance_miles),
                    detour_miles=nearest[0],
                )
            )
        return sorted(located, key=lambda item: item.progress_miles)

    def _least_cost_path(
        self, stations: list[StationOnRoute]
    ) -> tuple[list[StationOnRoute], Decimal, float]:
        count = len(stations)
        infinity = Decimal("Infinity")
        costs = [infinity] * count
        distances = [0.0] * count
        previous: list[int | None] = [None] * count

        for index, current in enumerate(stations):
            initial_leg = current.progress_miles + current.detour_miles
            if initial_leg <= self.range_miles:
                costs[index] = Decimal(str(initial_leg / self.mpg)) * current.station.retail_price
                distances[index] = initial_leg

            for prior_index in range(index - 1, -1, -1):
                prior = stations[prior_index]
                route_delta = current.progress_miles - prior.progress_miles
                if route_delta > self.range_miles:
                    break
                leg = route_delta + prior.detour_miles + current.detour_miles
                if leg > self.range_miles or costs[prior_index].is_infinite():
                    continue
                cost = costs[prior_index] + (
                    Decimal(str(leg / self.mpg)) * prior.station.retail_price
                )
                if cost < costs[index]:
                    costs[index] = cost
                    distances[index] = distances[prior_index] + leg
                    previous[index] = prior_index

        best_index = None
        best_total = infinity
        best_distance = 0.0
        for index, station in enumerate(stations):
            final_leg = self.route.distance_miles - station.progress_miles + station.detour_miles
            if final_leg > self.range_miles or costs[index].is_infinite():
                continue
            total = costs[index] + (
                Decimal(str(final_leg / self.mpg)) * station.station.retail_price
            )
            if total < best_total:
                best_index = index
                best_total = total
                best_distance = distances[index] + final_leg

        if best_index is None:
            return [], Decimal("0"), 0.0

        selected = []
        cursor: int | None = best_index
        while cursor is not None:
            selected.append(stations[cursor])
            cursor = previous[cursor]
        selected.reverse()
        return selected, best_total, best_distance

    @staticmethod
    def _serialize_stop(item: StationOnRoute) -> dict:
        station = item.station
        return {
            "opis_id": station.opis_id,
            "name": station.name,
            "address": station.address,
            "city": station.city,
            "state": station.state,
            "coordinates": [station.longitude, station.latitude],
            "retail_price_usd_per_gallon": float(station.retail_price),
            "route_progress_miles": round(item.progress_miles, 1),
            "estimated_detour_miles": round(item.detour_miles * 2, 1),
        }
