from django.urls import path

from apps.trips import views

app_name = "trips"
urlpatterns = [
    path("bags/", views.bag_list, name="bag_list"),
    path("bags/create/", views.bag_list, name="bag_create"),
    path("bags/<uuid:bag_id>/", views.bag_detail, name="bag_detail"),
    path("bags/<uuid:bag_id>/edit/", views.bag_edit, name="bag_edit"),
    path("bags/<uuid:bag_id>/delete/", views.bag_delete, name="bag_delete"),
    path("bags/<uuid:bag_id>/gear/", views.bag_item_add, name="bag_item_add"),
    path("bags/<uuid:bag_id>/gear/<int:entry_id>/packed/", views.bag_item_packed, name="bag_item_packed"),
    path("bags/<uuid:bag_id>/gear/<int:entry_id>/quantity/", views.bag_item_quantity, name="bag_item_quantity"),
    path("bags/<uuid:bag_id>/gear/<int:entry_id>/remove/", views.bag_item_remove, name="bag_item_remove"),
    path("bags/<uuid:bag_id>/gear/<int:entry_id>/move/", views.bag_item_move, name="bag_item_move"),
    path("", views.trip_list, name="trip_list"),
    path("kits/", views.gear_kit_list, name="gear_kit_list"),
    path("kits/<uuid:kit_id>/edit/", views.gear_kit_edit, name="gear_kit_edit"),
    path("kits/<uuid:kit_id>/delete/", views.gear_kit_delete, name="gear_kit_delete"),
    path("<uuid:trip_id>/", views.trip_detail, name="trip_detail"),
    path("<uuid:trip_id>/save-kit/", views.gear_kit_create_from_trip, name="gear_kit_create_from_trip"),
    path("<uuid:trip_id>/gear/seed/", views.trip_gear_seed, name="trip_gear_seed"),
    path("<uuid:trip_id>/gear/<int:entry_id>/remove/", views.trip_gear_remove, name="trip_gear_remove"),
    path("<uuid:trip_id>/gear/", views.trip_gear_add, name="trip_gear_add"),
    path("<uuid:trip_id>/gear/<int:entry_id>/packed/", views.trip_gear_packed, name="trip_gear_packed"),
    path("<uuid:trip_id>/cancel/", views.trip_cancel, name="trip_cancel"),
    path("<uuid:trip_id>/status/", views.trip_status, name="trip_status"),
]
