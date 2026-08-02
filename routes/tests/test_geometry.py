from django.test import SimpleTestCase

from routes.services.geometry import RouteGrid, haversine_miles, sample_route


class GeometryTests(SimpleTestCase):
    def test_haversine_uses_miles(self):
        distance = haversine_miles((-74.006, 40.7128), (-118.2437, 34.0522))
        self.assertAlmostEqual(distance, 2445.6, delta=2)

    def test_route_sampling_tracks_progress(self):
        samples = sample_route([[0.0, 0.0], [1.0, 0.0]], interval_miles=10)
        self.assertGreater(len(samples), 2)
        self.assertAlmostEqual(samples[-1].progress_miles, 69.1, delta=0.2)

    def test_grid_returns_nearest_route_progress(self):
        samples = sample_route([[0.0, 0.0], [2.0, 0.0]])
        nearest = RouteGrid(samples, cell_degrees=0.25).nearest(1.0, 0.03)
        self.assertIsNotNone(nearest)
        distance, progress = nearest
        self.assertLess(distance, 3)
        self.assertAlmostEqual(progress, 69.1, delta=3)
