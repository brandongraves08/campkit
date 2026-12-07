from django.urls import path

from apps.mobile_api import views

app_name = "mobile_api"

urlpatterns = [
    path("households/", views.households, name="households"),
    path("households/<str:household_id>/bags/", views.bag_collection, name="household_bags"),
    path("households/<str:household_id>/gear/", views.household_gear, name="household_gear"),
    path("households/<str:household_id>/bags/<str:bag_id>/", views.bag_resource, name="bag_detail"),
    path("households/<str:household_id>/bags/<str:bag_id>/entries/", views.bag_entry_create, name="bag_entry_create"),
    path("households/<str:household_id>/bags/<str:bag_id>/entries/<int:entry_id>/", views.bag_entry_resource, name="bag_entry_update"),
    path("households/<str:household_id>/bags/<str:bag_id>/entries/<int:entry_id>/move/", views.bag_entry_move, name="bag_entry_move"),
    path("households/<str:household_id>/bags/<str:bag_id>/packing/<int:entry_id>/",
         views.bag_packing_sync, name="bag_packing_sync"),
    path("households/<str:household_id>/trips/", views.household_trips, name="household_trips"),
    path(
        "households/<str:household_id>/trips/<str:trip_id>/packing/",
        views.trip_packing,
        name="trip_packing",
    ),
    path(
        "households/<str:household_id>/trips/<str:trip_id>/packing/<int:entry_id>/",
        views.packing_sync,
        name="packing_sync",
    ),
]
