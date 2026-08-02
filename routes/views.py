from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from routes.serializers import RouteRequestSerializer
from routes.services.fuel import FuelPlanner
from routes.services.routing import OpenRouteServiceClient


class RoutePlanView(APIView):
    def post(self, request):
        serializer = RouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with OpenRouteServiceClient() as client:
            start = client.geocode(serializer.validated_data["start"])
            finish = client.geocode(serializer.validated_data["finish"])
            route = client.directions(start, finish)
        fuel_plan = FuelPlanner(route).build()

        return Response(
            {
                "start": {"label": start.label, "coordinates": start.coordinates},
                "finish": {"label": finish.label, "coordinates": finish.coordinates},
                "route": {
                    "distance_miles": round(route.distance_miles, 1),
                    "duration_hours": round(route.duration_hours, 2),
                    "bbox": route.bbox,
                    "geometry": route.geometry,
                    "attribution": route.attribution,
                },
                "fuel_plan": fuel_plan,
                "station_coordinate_attribution": "GeoNames (CC BY 4.0) and US Census Bureau",
            },
            status=status.HTTP_200_OK,
        )
