from unittest.mock import Mock, patch

from django.test import TestCase
from rest_framework.test import APIClient

from routes.services.routing import Location, Route


class RoutePlanApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_rejects_invalid_payload(self):
        response = self.client.post("/api/v1/route-plans/", {"start": "Chicago"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("finish", response.json())

    @patch("routes.views.FuelPlanner")
    @patch("routes.views.OpenRouteServiceClient")
    def test_returns_route_geometry_and_fuel_plan(self, client_class, planner_class):
        routing = Mock()
        client_class.return_value.__enter__.return_value = routing
        routing.geocode.side_effect = [
            Location("Chicago, IL, USA", -87.63, 41.88),
            Location("Tulsa, OK, USA", -95.99, 36.15),
        ]
        routing.directions.return_value = Route(
            distance_miles=710.25,
            duration_hours=11.5,
            geometry={"type": "LineString", "coordinates": [[-87.63, 41.88], [-95.99, 36.15]]},
            bbox=[-95.99, 36.15, -87.63, 41.88],
            attribution="ORS | OSM",
        )
        planner_class.return_value.build.return_value = {
            "estimated_cost_usd": 220.50,
            "stops": [{"opis_id": 7}],
        }

        response = self.client.post(
            "/api/v1/route-plans/",
            {"start": "Chicago, IL", "finish": "Tulsa, OK"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["route"]["geometry"]["type"], "LineString")
        self.assertEqual(payload["fuel_plan"]["estimated_cost_usd"], 220.5)
        self.assertEqual(routing.geocode.call_count, 2)
