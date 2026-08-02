from __future__ import annotations

import hashlib
from dataclasses import dataclass

import httpx
from django.conf import settings
from django.core.cache import cache

from routes.exceptions import LocationNotFound, RoutingProviderError
from routes.services.geometry import decode_polyline


@dataclass(frozen=True)
class Location:
    label: str
    longitude: float
    latitude: float

    @property
    def coordinates(self):
        return [self.longitude, self.latitude]


@dataclass(frozen=True)
class Route:
    distance_miles: float
    duration_hours: float
    geometry: dict
    bbox: list[float]
    attribution: str

class OpenRouteServiceClient:
    meters_per_mile = 1609.344

    def __init__(self):
        if not settings.ORS_API_KEY:
            raise RoutingProviderError("ORS_API_KEY is not configured.")
        timeout = httpx.Timeout(settings.ROUTING_TIMEOUT_SECONDS, connect=5.0)
        transport = httpx.HTTPTransport(retries=2)
        self.client = httpx.Client(
            base_url=settings.ORS_BASE_URL,
            headers={"Authorization": settings.ORS_API_KEY, "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    @staticmethod
    def _cache_key(prefix: str, value: str) -> str:
        digest = hashlib.sha256(value.casefold().strip().encode()).hexdigest()
        return f"ors:{prefix}:{digest}"

    def geocode(self, query: str) -> Location:
        key = self._cache_key("geocode", query)
        cached = cache.get(key)
        if cached:
            return Location(**cached)

        try:
            response = self.client.get(
                "/pelias/v1/search",
                params={"text": query, "boundary.country": "US", "size": 1},
            )
            response.raise_for_status()
            features = response.json().get("features", [])
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise RoutingProviderError() from exc
        if not features:
            raise LocationNotFound(f"Location not found in the USA: {query}")

        try:
            feature = features[0]
            coordinates = feature["geometry"]["coordinates"]
            location = Location(
                label=feature.get("properties", {}).get("label", query),
                longitude=float(coordinates[0]),
                latitude=float(coordinates[1]),
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RoutingProviderError() from exc
        # Prolly move this to a global config
        cache.set(key, location.__dict__, timeout=60 * 60 * 24 * 30)
        return location

    def directions(self, start: Location, finish: Location) -> Route:
        coordinates = [start.coordinates, finish.coordinates]
        key = self._cache_key("route", repr((settings.ORS_PROFILE, coordinates)))
        cached = cache.get(key)
        if cached:
            return Route(**cached)

        try:
            response = self.client.post(
                f"/openrouteservice/v2/directions/{settings.ORS_PROFILE}",
                json={"coordinates": coordinates, "instructions": False},
            )
            response.raise_for_status()
            payload = response.json()
            provider_route = payload["routes"][0]
            summary = provider_route["summary"]
            geometry = {
                "type": "LineString",
                "coordinates": decode_polyline(provider_route["geometry"]),
            }
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise RoutingProviderError() from exc

        route = Route(
            distance_miles=summary["distance"] / self.meters_per_mile,
            duration_hours=summary["duration"] / 3600,
            geometry=geometry,
            bbox=payload.get("bbox", provider_route.get("bbox", [])),
            attribution=payload.get("metadata", {}).get(
                "attribution", "openrouteservice.org | OpenStreetMap contributors"
            ),
        )
        cache.set(key, route.__dict__, timeout=60 * 60 * 6)
        return route
