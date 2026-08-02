from django.urls import path

from routes.views import RoutePlanView

urlpatterns = [path("route-plans/", RoutePlanView.as_view(), name="route-plan")]
