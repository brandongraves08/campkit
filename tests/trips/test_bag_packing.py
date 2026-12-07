from decimal import Decimal

import pytest
from django.conf import settings
from django.db.models.query import QuerySet
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.inventory.models import GearItem, InventoryVerification
from apps.trips.models import Bag, BagItem, Trip, TripGear
from apps.trips.services import (
    add_bag_item,
    bag_readiness,
    create_bag,
    create_trip,
    move_bag_item,
    bag_packing_list,
    remove_bag_item,
    set_bag_item_packed,
    update_bag_item_quantity,
)

pytestmark = pytest.mark.django_db


def test_locked_bag_lookup_compiles_on_postgresql_with_nullable_trip_relation(owner, monkeypatch):
    from django.db.backends.postgresql.base import DatabaseWrapper
    from apps.trips.services import get_bag_for_actor

    postgres = DatabaseWrapper(settings.DATABASES["default"], alias="postgresql_compile_probe")
    assert postgres.features.has_select_for_update
    monkeypatch.setattr(postgres, "get_autocommit", lambda: False)

    def compile_locked_query(queryset):
        sql, _ = queryset.query.get_compiler(connection=postgres).as_sql()
        assert f'FOR UPDATE OF "{Bag._meta.db_table}"' in sql
        trip_table = Bag._meta.get_field("trip").related_model._meta.db_table
        assert f'LEFT OUTER JOIN "{trip_table}"' not in sql
        return None

    monkeypatch.setattr(QuerySet, "first", compile_locked_query)
    with pytest.raises(Bag.DoesNotExist):
        get_bag_for_actor(actor=owner, bag_id=1, lock=True)


def test_bag_services_scope_every_lookup_and_mutation_to_member_household(owner, other_owner, household, other_household):
    from django.core.exceptions import PermissionDenied
    from apps.trips.services import (
        bag_packing_list, create_bag, delete_bag, get_bag_for_actor, list_bags,
        update_bag,
    )

    own_gear = GearItem.objects.create(household=household, name="My tent")
    foreign_gear = GearItem.objects.create(household=other_household, name="Other tent")
    own_bag = create_bag(actor=owner, household=household, name="Own bag")
    foreign_bag = create_bag(actor=other_owner, household=other_household, name="Foreign bag")
    own_entry = add_bag_item(actor=owner, bag_id=own_bag.pk, gear_item_id=own_gear.pk, quantity=1)
    foreign_entry = add_bag_item(actor=other_owner, bag_id=foreign_bag.pk, gear_item_id=foreign_gear.pk, quantity=1)

    assert list_bags(actor=owner, household=household).filter(pk=own_bag.pk).exists()
    with pytest.raises(PermissionDenied):
        list_bags(actor=owner, household=other_household)
    for read in (
        lambda: get_bag_for_actor(actor=owner, bag_id=foreign_bag.pk),
        lambda: bag_packing_list(actor=owner, bag_id=foreign_bag.pk),
        lambda: bag_readiness(actor=owner, bag_id=foreign_bag.pk),
    ):
        with pytest.raises(Bag.DoesNotExist):
            read()
    with pytest.raises(PermissionDenied):
        create_bag(actor=owner, household=other_household, name="Not mine")
    with pytest.raises(Bag.DoesNotExist):
        update_bag(actor=owner, bag_id=foreign_bag.pk, name="Leaked")
    with pytest.raises(Bag.DoesNotExist):
        delete_bag(actor=owner, bag_id=foreign_bag.pk)
    with pytest.raises(Bag.DoesNotExist):
        add_bag_item(actor=owner, bag_id=foreign_bag.pk, gear_item_id=own_gear.pk, quantity=1)
    with pytest.raises(Bag.DoesNotExist):
        update_bag_item_quantity(actor=owner, bag_id=foreign_bag.pk, entry_id=foreign_entry.pk, quantity=2)
    with pytest.raises(Bag.DoesNotExist):
        set_bag_item_packed(actor=owner, bag_id=foreign_bag.pk, entry_id=foreign_entry.pk, packed=True)
    with pytest.raises(Bag.DoesNotExist):
        remove_bag_item(actor=owner, bag_id=foreign_bag.pk, entry_id=foreign_entry.pk)
    with pytest.raises(Bag.DoesNotExist):
        move_bag_item(actor=owner, source_bag_id=own_bag.pk, entry_id=own_entry.pk,
                      destination_bag_id=foreign_bag.pk)
    with pytest.raises(Bag.DoesNotExist):
        move_bag_item(actor=owner, source_bag_id=foreign_bag.pk, entry_id=foreign_entry.pk,
                      destination_bag_id=own_bag.pk)
    own_entry.refresh_from_db()
    foreign_entry.refresh_from_db()
    assert own_entry.bag_id == own_bag.pk and own_entry.quantity == 1 and not own_entry.packed
    assert foreign_entry.bag_id == foreign_bag.pk and foreign_entry.quantity == 1 and not foreign_entry.packed


def test_deleting_bag_removes_only_associations(owner, household):
    from apps.trips.services import delete_bag

    gear = GearItem.objects.create(household=household, name="Shared stove", weight_grams=400, quantity=3)
    bag = create_bag(actor=owner, household=household, name="Delete me")
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=2)
    delete_bag(actor=owner, bag_id=bag.pk)
    gear.refresh_from_db()
    assert not Bag.objects.filter(pk=bag.pk).exists()
    assert not BagItem.objects.filter(pk=entry.pk).exists()
    assert gear.quantity == 3 and gear.weight_grams == 400


def test_bag_item_quantity_is_positive_on_create_and_edit(owner, household):
    gear = GearItem.objects.create(household=household, name="Tent", weight_grams=1000)
    bag = create_bag(actor=owner, household=household, name=" Main duffel ")
    assert bag.name == "Main duffel"
    with pytest.raises(ValidationError):
        add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=0)
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=1)
    with pytest.raises(ValidationError):
        update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=-1)
    update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=2)
    entry.refresh_from_db()
    assert entry.quantity == 2
    assert entry.version == 2


def test_bag_item_quantity_upper_boundary_on_create_and_edit(owner, household):
    gear = GearItem.objects.create(household=household, name="Tent")
    bag = create_bag(actor=owner, household=household, name="Boundary bag")
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=32767)
    with pytest.raises(ValidationError):
        add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=GearItem.objects.create(household=household, name="Stove").pk, quantity=32768)
    update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=32767)
    with pytest.raises(ValidationError):
        update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=32768)
    entry.refresh_from_db()
    assert entry.quantity == 32767 and entry.version == 2


def test_bag_entry_reads_live_gear_facts_without_copy_or_confirmation(owner, household):
    gear = GearItem.objects.create(household=household, name="Tent", owner="Alex", quantity=4,
                                   weight_grams=250, source="manual estimate", confidence="0.750",
                                   verification_status=InventoryVerification.ESTIMATED)
    observed_at = gear.observed_at
    bag = create_bag(actor=owner, household=household, name="Live facts bag")
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=2)
    set_bag_item_packed(actor=owner, bag_id=bag.pk, entry_id=entry.pk, packed=True)
    update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=3)
    entry = bag_packing_list(actor=owner, bag_id=bag.pk)[0]
    destination = create_bag(actor=owner, household=household, name="Moved live facts bag")
    moved = move_bag_item(actor=owner, source_bag_id=bag.pk, entry_id=entry.pk, destination_bag_id=destination.pk)
    gear.refresh_from_db()
    assert (gear.quantity, gear.owner, gear.weight_grams, gear.verification_status,
            gear.verified_by_id, gear.verified_at, gear.source, gear.confidence) == (
                4, "Alex", 250, InventoryVerification.ESTIMATED, None, None, "manual estimate", Decimal("0.750")
            )
    assert gear.observed_at == observed_at
    gear.owner = "Sam"
    gear.weight_grams = 300
    gear.save(update_fields=["owner", "weight_grams"])
    entry = bag_packing_list(actor=owner, bag_id=destination.pk)[0]
    assert entry.gear_item.owner == "Sam" and entry.gear_item.weight_grams == 300
    assert entry.gear_item.quantity == 4
    assert entry.gear_item.verification_status == InventoryVerification.ESTIMATED
    assert entry.gear_item.verified_by_id is None and entry.gear_item.verified_at is None
    assert entry.gear_item.source == "manual estimate" and entry.gear_item.confidence == Decimal("0.750")
    assert entry.gear_item.observed_at == observed_at
    assert entry.quantity == 3 and entry.packed is False and moved.pk == entry.pk
    remove_bag_item(actor=owner, bag_id=destination.pk, entry_id=entry.pk)
    gear.refresh_from_db()
    assert (gear.quantity, gear.owner, gear.weight_grams, gear.verification_status,
            gear.verified_by_id, gear.verified_at, gear.source, gear.confidence) == (
                4, "Sam", 300, InventoryVerification.ESTIMATED, None, None, "manual estimate", Decimal("0.750")
            )
    assert gear.observed_at == observed_at


def test_bag_weight_uses_per_unit_gear_weight_and_separates_estimated_confirmed(owner, household):
    from django.utils import timezone

    estimated = GearItem.objects.create(household=household, name="Estimated stove", quantity=4, weight_grams=250)
    confirmed = GearItem.objects.create(household=household, name="Confirmed tent", quantity=5, weight_grams=700,
                                        verification_status=InventoryVerification.CONFIRMED,
                                        verified_by=owner, verified_at=timezone.now())
    bag = create_bag(actor=owner, household=household, name="Weighted bag")
    estimated_entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=estimated.pk, quantity=2)
    confirmed_entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=confirmed.pk, quantity=3)
    for entry in (estimated_entry, confirmed_entry):
        set_bag_item_packed(actor=owner, bag_id=bag.pk, entry_id=entry.pk, packed=True)
    readiness = bag_readiness(actor=owner, bag_id=bag.pk)
    assert readiness["weights"] == {"estimated_grams": 500, "confirmed_grams": 2100, "total_grams": 2600}
    entries = bag_packing_list(actor=owner, bag_id=bag.pk)
    assert {entry.gear_item.name: entry.gear_item.weight_grams for entry in entries} == {
        "Estimated stove": 250, "Confirmed tent": 700,
    }


def test_bag_packed_state_is_independent_and_weight_counts_only_packed(owner, household):
    trip = create_trip(actor=owner, household=household, data={"name": "Pine weekend"})
    gear = GearItem.objects.create(household=household, name="Tent", weight_grams=900)
    TripGear.objects.create(trip=trip, gear_item=gear, packed=False)
    first = create_bag(actor=owner, household=household, name="Duffel", trip_id=trip.pk)
    second = create_bag(actor=owner, household=household, name="Day pack")
    item1 = add_bag_item(actor=owner, bag_id=first.pk, gear_item_id=gear.pk, quantity=2)
    item2 = add_bag_item(actor=owner, bag_id=second.pk, gear_item_id=gear.pk, quantity=1)
    set_bag_item_packed(actor=owner, bag_id=first.pk, entry_id=item1.pk, packed=True)
    item2.refresh_from_db()
    trip_item = TripGear.objects.get(trip=trip, gear_item=gear)
    assert item2.packed is False and trip_item.packed is False
    assert bag_readiness(actor=owner, bag_id=first.pk)["weights"]["total_grams"] == 1800
    gear.refresh_from_db()
    assert gear.verification_status == InventoryVerification.ESTIMATED
    assert gear.quantity == 1 and gear.weight_grams == 900


def test_move_and_remove_change_only_bag_associations(owner, household):
    gear = GearItem.objects.create(household=household, name="Stove", weight_grams=500, quantity=3)
    source = create_bag(actor=owner, household=household, name="Source")
    destination = create_bag(actor=owner, household=household, name="Destination")
    entry = add_bag_item(actor=owner, bag_id=source.pk, gear_item_id=gear.pk, quantity=2)
    moved = move_bag_item(actor=owner, source_bag_id=source.pk, entry_id=entry.pk, destination_bag_id=destination.pk)
    assert moved.quantity == 2 and moved.packed is False and moved.version == 1
    remove_bag_item(actor=owner, bag_id=destination.pk, entry_id=moved.pk)
    gear.refresh_from_db()
    assert BagItem.objects.filter(pk=moved.pk).count() == 0


@pytest.mark.parametrize("terminal_status", [Trip.Status.COMPLETED, Trip.Status.CANCELLED])
def test_every_terminal_trip_bag_mutation_is_rejected_at_service(owner, household, terminal_status):
    from apps.trips.services import delete_bag, update_bag

    trip = create_trip(actor=owner, household=household, data={"name": "Trip"})
    bag = create_bag(actor=owner, household=household, name="Bag", trip_id=trip.pk)
    gear = GearItem.objects.create(household=household, name="Tent")
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=1)
    trip.status = terminal_status
    trip.save(update_fields=["status"])
    mutations = [
        lambda: add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=GearItem.objects.create(household=household, name="Stove").pk, quantity=1),
        lambda: update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=2),
        lambda: set_bag_item_packed(actor=owner, bag_id=bag.pk, entry_id=entry.pk, packed=True),
        lambda: remove_bag_item(actor=owner, bag_id=bag.pk, entry_id=entry.pk),
        lambda: delete_bag(actor=owner, bag_id=bag.pk),
        lambda: update_bag(actor=owner, bag_id=bag.pk, name="Changed"),
        lambda: move_bag_item(actor=owner, source_bag_id=bag.pk, entry_id=entry.pk,
                              destination_bag_id=create_bag(actor=owner, household=household, name="Other").pk),
    ]
    for mutation in mutations:
        with pytest.raises(ValidationError):
            mutation()
    assert BagItem.objects.filter(pk=entry.pk, bag=bag, quantity=1, packed=False).exists()
    assert Bag.objects.filter(pk=bag.pk).exists()


@pytest.mark.parametrize("status", [Trip.Status.PLANNED, Trip.Status.CONFIRMED])
def test_planned_and_confirmed_trip_linked_bags_remain_mutable(owner, household, status):
    trip = create_trip(actor=owner, household=household, data={"name": "Mutable trip"})
    trip.status = status
    trip.save(update_fields=["status"])
    bag = create_bag(actor=owner, household=household, name="Mutable linked bag", trip_id=trip.pk)
    gear = GearItem.objects.create(household=household, name="Cook set")
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=1)
    update_bag_item_quantity(actor=owner, bag_id=bag.pk, entry_id=entry.pk, quantity=2)
    assert set_bag_item_packed(actor=owner, bag_id=bag.pk, entry_id=entry.pk, packed=True)
    assert remove_bag_item(actor=owner, bag_id=bag.pk, entry_id=entry.pk) is None
    assert BagItem.objects.filter(pk=entry.pk).exists() is False


def test_trip_deletion_detaches_bag_and_preserves_associations(owner, household):
    trip = create_trip(actor=owner, household=household, data={"name": "Weekend"})
    gear = GearItem.objects.create(household=household, name="Tent")
    bag = create_bag(actor=owner, household=household, name="Trip bag", trip_id=trip.pk)
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=1)
    trip.delete()
    bag.refresh_from_db()
    assert bag.trip_id is None
    assert BagItem.objects.filter(pk=entry.pk, gear_item=gear).exists()


def test_bag_name_validation_trims_blank_and_overlong_and_duplicate_names_are_allowed(owner, household):
    from apps.trips.services import update_bag

    bag = create_bag(actor=owner, household=household, name=" same label ")
    duplicate = create_bag(actor=owner, household=household, name="same label")
    assert bag.name == duplicate.name == "same label"
    for invalid_name in ("", "   ", "x" * 161):
        with pytest.raises(ValidationError):
            create_bag(actor=owner, household=household, name=invalid_name)
        with pytest.raises(ValidationError):
            update_bag(actor=owner, bag_id=bag.pk, name=invalid_name)
    update_bag(actor=owner, bag_id=bag.pk, name=" updated ")
    bag.refresh_from_db()
    assert bag.name == "updated"


def test_create_and_update_bag_reject_foreign_trip_links(owner, other_owner, household, other_household):
    from apps.trips.services import update_bag

    foreign_trip = create_trip(actor=other_owner, household=other_household, data={"name": "Secret trip"})
    with pytest.raises(Trip.DoesNotExist):
        create_bag(actor=owner, household=household, name="Bag", trip_id=foreign_trip.pk)
    bag = create_bag(actor=owner, household=household, name="Bag")
    with pytest.raises(Trip.DoesNotExist):
        update_bag(actor=owner, bag_id=bag.pk, trip_id=foreign_trip.pk)
    assert bag.trip_id is None


def test_duplicate_add_is_non_destructive_and_invalid_move_does_not_mutate(owner, household, other_owner, other_household):
    own_gear = GearItem.objects.create(household=household, name="Tent")
    foreign_bag = create_bag(actor=other_owner, household=other_household, name="Foreign")
    source = create_bag(actor=owner, household=household, name="Source")
    destination = create_bag(actor=owner, household=household, name="Destination")
    existing = add_bag_item(actor=owner, bag_id=destination.pk, gear_item_id=own_gear.pk, quantity=2)
    with pytest.raises(ValidationError):
        add_bag_item(actor=owner, bag_id=destination.pk, gear_item_id=own_gear.pk, quantity=1)
    for invalid_entry_id in (existing.pk, 0, "not-an-entry"):
        with pytest.raises(BagItem.DoesNotExist):
            move_bag_item(actor=owner, source_bag_id=source.pk, entry_id=invalid_entry_id, destination_bag_id=destination.pk)
    source_entry = add_bag_item(actor=owner, bag_id=source.pk, gear_item_id=own_gear.pk, quantity=3)
    with pytest.raises(Bag.DoesNotExist):
        move_bag_item(actor=owner, source_bag_id=source.pk, entry_id=source_entry.pk, destination_bag_id=foreign_bag.pk)
    source_entry.refresh_from_db()
    assert source_entry.quantity == 3 and source_entry.bag_id == source.pk
    assert BagItem.objects.filter(bag=destination, gear_item=own_gear, quantity=2).count() == 1


def test_bag_list_and_detail_render_empty_and_post_only_mutations(client, owner, household):
    from django.urls import reverse

    client.force_login(owner)
    response = client.get(reverse("trips:bag_list"))
    assert response.status_code == 200
    assert b"Create a bag" in response.content
    created = client.post(reverse("trips:bag_create"), {"name": "Trail pack", "trip": ""})
    assert created.status_code == 302
    bag = Bag.objects.get(name="Trail pack")
    detail_url = reverse("trips:bag_detail", args=[bag.pk])
    response = client.get(detail_url)
    assert response.status_code == 200
    assert b"No gear in this bag" in response.content
    assert client.get(reverse("trips:bag_item_packed", args=[bag.pk, 1])).status_code == 405


def test_bag_mutations_require_csrf_and_support_create_and_pack(client, owner, household):
    from django.test import Client
    from django.urls import reverse

    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(owner)
    create_url = reverse("trips:bag_create")
    assert csrf_client.post(create_url, {"name": "No token"}).status_code == 403
    response = csrf_client.get(reverse("trips:bag_list"))
    token = response.cookies["csrftoken"].value
    response = csrf_client.post(create_url, {"name": "With token"}, HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 302
    bag = Bag.objects.get(name="With token")
    gear = GearItem.objects.create(household=household, name="Stove", weight_grams=500)
    from django.test import Client as OrdinaryClient
    client = OrdinaryClient()
    client.force_login(owner)
    item_response = client.post(reverse("trips:bag_item_add", args=[bag.pk]), {"gear_item_id": str(gear.pk), "quantity": "1"})
    assert item_response.status_code == 302
    entry = BagItem.objects.get(bag=bag, gear_item=gear)
    packed_response = client.post(reverse("trips:bag_item_packed", args=[bag.pk, entry.pk]), {"packed": "true"})
    assert packed_response.status_code == 302
    entry.refresh_from_db()
    assert entry.packed is True


def test_bag_web_post_journeys_mutate_associations_only_and_require_csrf(client, owner, household):
    from django.test import Client
    from django.urls import reverse

    gear = GearItem.objects.create(household=household, name="Shared lantern", weight_grams=250, quantity=4)
    source = create_bag(actor=owner, household=household, name="Original name")
    destination = create_bag(actor=owner, household=household, name="Destination")
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(owner)
    edit_url = reverse("trips:bag_edit", args=[source.pk])
    page = csrf_client.get(edit_url)
    csrf_token = page.cookies["csrftoken"].value
    assert csrf_client.post(edit_url, {"name": "Renamed bag", "trip": ""}).status_code == 403
    renamed = csrf_client.post(edit_url, {"name": "Renamed bag", "trip": ""}, HTTP_X_CSRFTOKEN=csrf_token)
    assert renamed.status_code == 302
    source.refresh_from_db()
    assert source.name == "Renamed bag"

    add_url = reverse("trips:bag_item_add", args=[source.pk])
    added = csrf_client.post(add_url, {"gear_item_id": str(gear.pk), "quantity": "2"}, HTTP_X_CSRFTOKEN=csrf_token)
    assert added.status_code == 302
    entry = BagItem.objects.get(bag=source, gear_item=gear)
    packed_url = reverse("trips:bag_item_packed", args=[source.pk, entry.pk])
    assert csrf_client.post(packed_url, {"packed": "true"}, HTTP_X_CSRFTOKEN=csrf_token).status_code == 302
    entry.refresh_from_db()
    assert entry.packed is True
    assert csrf_client.post(packed_url, {"packed": "false"}, HTTP_X_CSRFTOKEN=csrf_token).status_code == 302
    entry.refresh_from_db()
    assert entry.packed is False

    quantity_url = reverse("trips:bag_item_quantity", args=[source.pk, entry.pk])
    assert csrf_client.post(quantity_url, {"quantity": "3"}, HTTP_X_CSRFTOKEN=csrf_token).status_code == 302
    entry.refresh_from_db()
    assert entry.quantity == 3 and entry.version == 4
    move_url = reverse("trips:bag_item_move", args=[source.pk, entry.pk])
    assert csrf_client.post(move_url, {"destination_bag_id": str(destination.pk)}, HTTP_X_CSRFTOKEN=csrf_token).status_code == 302
    moved = BagItem.objects.get(bag=destination, gear_item=gear)
    assert moved.quantity == 3 and moved.packed is False
    remove_url = reverse("trips:bag_item_remove", args=[destination.pk, moved.pk])
    assert csrf_client.post(remove_url, {}, HTTP_X_CSRFTOKEN=csrf_token).status_code == 302
    assert not BagItem.objects.filter(pk=moved.pk).exists()
    gear.refresh_from_db()
    assert gear.quantity == 4 and gear.weight_grams == 250
    assert csrf_client.post(reverse("trips:bag_delete", args=[destination.pk]), {},
                            HTTP_X_CSRFTOKEN=csrf_token).status_code == 302
    assert not Bag.objects.filter(pk=destination.pk).exists()
    assert GearItem.objects.filter(pk=gear.pk).exists()


def test_foreign_bag_web_lookup_is_not_found(client, owner, household, other_owner, other_household):
    from django.urls import reverse

    bag = create_bag(actor=other_owner, household=other_household, name="Secret bag")
    client.force_login(owner)
    response = client.get(reverse("trips:bag_detail", args=[bag.pk]))
    assert response.status_code == 404


def test_cross_household_bag_and_gear_ids_are_not_disclosed(owner, other_owner, household, other_household):
    gear = GearItem.objects.create(household=other_household, name="Other tent")
    foreign_bag = create_bag(actor=other_owner, household=other_household, name="Other bag")
    with pytest.raises(Bag.DoesNotExist):
        add_bag_item(actor=owner, bag_id=foreign_bag.pk, gear_item_id=gear.pk, quantity=1)
    own = create_bag(actor=owner, household=household, name="My bag")
    with pytest.raises(GearItem.DoesNotExist):
        add_bag_item(actor=owner, bag_id=own.pk, gear_item_id=gear.pk, quantity=1)


def test_terminal_trip_linked_bag_rejects_mutation_but_standalone_is_mutable(owner, household):
    trip = create_trip(actor=owner, household=household, data={"name": "Past"})
    gear = GearItem.objects.create(household=household, name="Tent")
    bag = create_bag(actor=owner, household=household, name="Trip bag", trip_id=trip.pk)
    trip.status = Trip.Status.COMPLETED
    trip.save(update_fields=["status"])
    with pytest.raises(ValidationError):
        add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=1)
    standalone = create_bag(actor=owner, household=household, name="Standalone")
    assert add_bag_item(actor=owner, bag_id=standalone.pk, gear_item_id=gear.pk, quantity=1)


def test_bag_item_database_constraints_protect_unique_pair_and_positive_quantity(owner, household):
    bag = Bag.objects.create(household=household, created_by=owner, name="Bag")
    gear = GearItem.objects.create(household=household, name="Tent")
    BagItem.objects.create(bag=bag, gear_item=gear)
    with pytest.raises(IntegrityError), transaction.atomic():
        BagItem.objects.create(bag=bag, gear_item=gear)
    with pytest.raises(IntegrityError), transaction.atomic():
        BagItem.objects.create(bag=bag, gear_item=GearItem.objects.create(household=household, name="Stove"), quantity=0)


def test_bag_item_version_must_be_at_least_one(owner, household):
    bag = Bag.objects.create(household=household, created_by=owner, name="Version bag")
    gear = GearItem.objects.create(household=household, name="Tent")
    valid = BagItem(bag=bag, gear_item=gear, version=1)
    valid.full_clean()
    valid.save()
    invalid = BagItem(bag=bag, gear_item=GearItem.objects.create(household=household, name="Stove"), version=0)
    with pytest.raises(ValidationError):
        invalid.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        invalid.save()
