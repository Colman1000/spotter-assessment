from django.test import TestCase, override_settings

from routes.exceptions import FuelPlanUnavailable
from routes.services.fuel import FuelPlanner
from routes.services.routing import Route
from routes.tests.factories import station


def straight_route(distance_miles):
    longitude = distance_miles / 69.0934
    return Route(
        distance_miles=distance_miles,
        duration_hours=distance_miles / 55,
        geometry={"type": "LineString", "coordinates": [[0.0, 0.0], [longitude, 0.0]]},
        bbox=[0.0, 0.0, longitude, 0.0],
        attribution="test",
    )


@override_settings(
    VEHICLE_RANGE_MILES=500.0,
    VEHICLE_MPG=10.0,
    STATION_CORRIDOR_MILES=20.0,
)
class FuelPlannerTests(TestCase):
    def test_builds_range_safe_plan_for_long_route(self):
        station(1, 400 / 69.0934, price="3.00")
        station(2, 800 / 69.0934, price="2.90")

        result = FuelPlanner(straight_route(1_100)).build()

        self.assertEqual([stop["opis_id"] for stop in result["stops"]], [1, 2])
        self.assertAlmostEqual(result["estimated_gallons"], 110, delta=1)
        self.assertGreater(result["estimated_cost_usd"], 300)

    def test_prefers_lower_cost_feasible_station(self):
        station(1, 300 / 69.0934, price="4.25")
        station(2, 400 / 69.0934, price="2.50")
        station(3, 700 / 69.0934, price="3.00")

        result = FuelPlanner(straight_route(850)).build()

        self.assertEqual(result["stops"][0]["opis_id"], 2)

    def test_includes_detour_in_range_and_gallons(self):
        station(1, 250 / 69.0934, latitude=0.1, price="3.00")

        result = FuelPlanner(straight_route(450)).build()

        self.assertGreater(result["estimated_gallons"], 45)
        self.assertGreater(result["stops"][0]["estimated_detour_miles"], 10)

    def test_raises_when_station_gap_exceeds_range(self):
        station(1, 100 / 69.0934)
        station(2, 700 / 69.0934)

        with self.assertRaises(FuelPlanUnavailable):
            FuelPlanner(straight_route(1_100)).build()

    def test_raises_when_coordinates_have_not_been_imported(self):
        with self.assertRaises(FuelPlanUnavailable):
            FuelPlanner(straight_route(200)).build()
