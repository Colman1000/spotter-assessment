from unittest.mock import Mock

import httpx
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from routes.exceptions import LocationNotFound, RoutingProviderError
from routes.services.routing import Location, OpenRouteServiceClient


def response(status_code, payload):
    request = httpx.Request("GET", "https://api.heigit.org/test")
    return httpx.Response(status_code, json=payload, request=request)


@override_settings(ORS_API_KEY="test-key")
class OpenRouteServiceClientTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.service = OpenRouteServiceClient()
        self.service.client = Mock()

    def test_geocode_restricts_search_to_usa_and_caches_result(self):
        self.service.client.get.return_value = response(
            200,
            {
                "features": [
                    {
                        "geometry": {"coordinates": [-87.63, 41.88]},
                        "properties": {"label": "Chicago, IL, USA"},
                    }
                ]
            },
        )

        first = self.service.geocode("Chicago, IL")
        second = self.service.geocode("Chicago, IL")

        self.assertEqual(first, second)
        self.assertEqual(first.label, "Chicago, IL, USA")
        self.service.client.get.assert_called_once_with(
            "/pelias/v1/search",
            params={"text": "Chicago, IL", "boundary.country": "US", "size": 1},
        )

    def test_geocode_raises_for_unknown_location(self):
        self.service.client.get.return_value = response(200, {"features": []})
        with self.assertRaises(LocationNotFound):
            self.service.geocode("Not a place")

    def test_directions_parses_heigit_json_and_caches_result(self):
        self.service.client.post.return_value = response(
            200,
            {
                "bbox": [-1, 0, 1, 0],
                "metadata": {"attribution": "ORS test attribution"},
                "routes": [
                    {
                        "geometry": "_p~iF~ps|U_ulLnnqC_mqNvxq`@",
                        "summary": {"distance": 160934.4, "duration": 7200},
                    }
                ],
            },
        )
        start = Location("Start", -1, 0)
        finish = Location("Finish", 1, 0)

        first = self.service.directions(start, finish)
        second = self.service.directions(start, finish)

        self.assertEqual(first, second)
        self.assertAlmostEqual(first.distance_miles, 100)
        self.assertEqual(first.duration_hours, 2)
        self.assertEqual(
            first.geometry,
            {
                "type": "LineString",
                "coordinates": [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]],
            },
        )
        self.assertEqual(first.attribution, "ORS test attribution")
        self.service.client.post.assert_called_once_with(
            "/openrouteservice/v2/directions/driving-hgv",
            json={"coordinates": [[-1, 0], [1, 0]], "instructions": False},
        )

    def test_provider_http_error_is_translated(self):
        self.service.client.get.return_value = response(429, {"error": "rate limited"})
        with self.assertRaises(RoutingProviderError):
            self.service.geocode("Chicago")


class MissingConfigurationTests(SimpleTestCase):
    @override_settings(ORS_API_KEY="")
    def test_api_key_is_required(self):
        with self.assertRaises(RoutingProviderError):
            OpenRouteServiceClient()
