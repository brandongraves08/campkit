import pytest
from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.inventory.models import GearItem, InventoryVerification
from apps.inventory.services import create_gear_item, delete_gear_item, update_gear_item, weight_totals


@pytest.fixture
def gear_data(household):
    return {
        "household": household,
        "name": "Tent",
        "category": "shelter",
        "condition": "good",
        "weight_grams": 1800,
        "quantity": 1,
        "storage_location": "Garage shelf",
        "availability": "available",
    }


@pytest.mark.django_db
def test_gear_create_and_household_scoped_crud(owner, household, gear_data):
    item = create_gear_item(actor=owner, household=household, data=gear_data)
    assert GearItem.objects.for_household(household).get(pk=item.pk) == item
    updated = update_gear_item(actor=owner, household=household, item_id=item.pk, data={"condition": "worn"})
    assert updated.condition == "worn"


@pytest.mark.django_db
def test_gear_service_rejects_cross_household_write(owner, other_household, gear_data):
    with pytest.raises(PermissionDenied):
        create_gear_item(actor=owner, household=other_household, data=gear_data)


@pytest.mark.django_db
def test_gear_rejects_negative_quantity_and_weight(owner, household, gear_data):
    gear_data["quantity"] = -1
    with pytest.raises(ValidationError):
        create_gear_item(actor=owner, household=household, data=gear_data)
    gear_data["quantity"] = 1
    gear_data["weight_grams"] = -1
    with pytest.raises(ValidationError):
        create_gear_item(actor=owner, household=household, data=gear_data)


@pytest.mark.django_db
def test_gear_delete_is_household_scoped_and_audited(owner, household, gear_data):
    item = create_gear_item(actor=owner, household=household, data=gear_data)
    delete_gear_item(actor=owner, household=household, item_id=item.pk)
    assert not GearItem.objects.filter(pk=item.pk).exists()
    from apps.audit.models import InventoryChange
    change = InventoryChange.objects.get(action="deleted")
    assert change.actor == owner
    assert change.before["name"] == "Tent"
    assert change.after is None


@pytest.mark.parametrize("references", ["trip", "kit", "both", "bag", "trip_bag", "kit_bag", "all"])
@pytest.mark.django_db
def test_protected_gear_delete_feedback_preserves_rows_and_rolls_back_audit(
    client, owner, household, gear_data, references
):
    from apps.audit.models import InventoryChange
    from apps.trips.models import BagItem, GearKitItem, TripGear
    from apps.trips.services import create_bag, create_gear_kit_from_trip, create_trip
    from apps.trips.services import add_trip_gear

    gear = create_gear_item(actor=owner, household=household, data=gear_data)
    trip = create_trip(actor=owner, household=household, data={"name": "Protected references"})
    need_trip = references in {"trip", "both", "trip_bag", "all"}
    need_kit = references in {"kit", "both", "kit_bag", "all"}
    need_bag = references in {"bag", "trip_bag", "kit_bag", "all"}
    if need_trip or need_kit:
        add_trip_gear(trip_id=trip.pk, gear_item_id=gear.pk, quantity=1, actor=owner)
    kit = create_gear_kit_from_trip(actor=owner, trip_id=trip.pk, name="Protected reference kit") if need_kit else None
    if not need_trip:
        TripGear.objects.filter(trip=trip, gear_item=gear).delete()
    if need_bag:
        bag = create_bag(actor=owner, household=household, name="Protected bag")
        BagItem.objects.create(bag=bag, gear_item=gear, quantity=1)
    audit_before = list(InventoryChange.objects.filter(object_id=str(gear.pk)).values_list("action", "before", "after"))

    client.force_login(owner)
    response = client.post(reverse("inventory:gear_delete", args=[gear.pk]))
    assert response.status_code == 302
    page = client.get(response["Location"])
    assert b"trip, saved kit, or bag" in page.content
    assert f"{gear.name} cannot be deleted".encode() in page.content
    assert reverse("trips:trip_list").encode() in page.content
    assert reverse("trips:gear_kit_list").encode() in page.content
    assert reverse("trips:bag_list").encode() in page.content
    assert b'role="alert"' in page.content
    assert GearItem.objects.filter(pk=gear.pk).exists()
    assert list(InventoryChange.objects.filter(object_id=str(gear.pk)).values_list("action", "before", "after")) == audit_before
    assert TripGear.objects.filter(trip=trip, gear_item=gear).exists() == (references in {"trip", "both", "trip_bag", "all"})
    assert GearKitItem.objects.filter(kit=kit, gear_item=gear).exists() == (references in {"kit", "both", "kit_bag", "all"})
    assert BagItem.objects.filter(gear_item=gear).exists() == (references in {"bag", "trip_bag", "kit_bag", "all"})


@pytest.mark.django_db
def test_nonmember_cannot_read_another_households_weight_totals(owner, other_owner, household, other_household, gear_data):
    create_gear_item(actor=other_owner, household=other_household,
                     data={**gear_data, "household": other_household, "weight_grams": 1234})

    with pytest.raises(PermissionDenied):
        weight_totals(actor=owner, household=other_household)


@pytest.mark.django_db
def test_weight_totals_include_estimated_and_confirmed_with_distinction(owner, household, gear_data):
    estimated = create_gear_item(actor=owner, household=household, data=gear_data)
    confirmed = create_gear_item(actor=owner, household=household, data={**gear_data, "name": "Stove", "weight_grams": 900,
      "verification_status": InventoryVerification.CONFIRMED})
    assert weight_totals(actor=owner, household=household) == {"estimated_grams": 1800, "confirmed_grams": 900, "total_grams": 2700}
    assert estimated.verification_status == InventoryVerification.ESTIMATED
    assert confirmed.verification_status == InventoryVerification.CONFIRMED


@pytest.mark.django_db
def test_estimate_confirmation_records_actor_and_time(owner, member, household, gear_data):
    item = create_gear_item(actor=owner, household=household, data=gear_data)
    result = update_gear_item(actor=member, household=household, item_id=item.pk,
      data={"verification_status": InventoryVerification.CONFIRMED})
    assert result.verified_by == member
    assert result.verified_at is not None


@pytest.mark.django_db
def test_confirmation_provenance_cannot_be_forged_by_submitted_data(owner, member, household, gear_data):
    gear_data.update({"verification_status": InventoryVerification.CONFIRMED,
                      "verified_by": member, "verified_at": "2000-01-01T00:00:00Z"})
    item = create_gear_item(actor=owner, household=household, data=gear_data)
    assert item.verified_by == owner
    assert item.verified_at.year > 2000


@pytest.mark.django_db
def test_gear_form_and_list_are_authenticated_and_household_scoped(client, owner, other_owner, household, other_household, gear_data):
    own = create_gear_item(actor=owner, household=household, data=gear_data)
    create_gear_item(actor=other_owner, household=other_household, data={**gear_data, "household": other_household, "name": "Other tent"})
    assert client.get(reverse("inventory:gear_list")).status_code == 302
    client.force_login(owner)
    response = client.get(reverse("inventory:gear_list"))
    assert response.status_code == 200
    assert b"Tent" in response.content
    assert b"Other tent" not in response.content
    assert own.name == "Tent"


@pytest.mark.parametrize(
    "category",
    [
        "Food",
        "food",
        "Meals",
        "rations",
        "MRE",
        "freeze-dried",
        " Pantry ",
        "beverages",
        "Trail snacks",
        "MRE rations",
        "Food items",
        "camp meals",
    ],
)
@pytest.mark.django_db
def test_gear_rejects_food_categories_and_points_at_pantry(owner, household, gear_data, category):
    with pytest.raises(ValidationError) as excinfo:
        create_gear_item(actor=owner, household=household, data={**gear_data, "category": category})
    assert "category" in excinfo.value.message_dict
    assert "Pantry" in excinfo.value.message_dict["category"][0]


@pytest.mark.parametrize(
    "category",
    [
        "Shelter",
        "Backpack",
        "Cookware",
        "Food storage",
        "Water",
        "Kitchen",
        "Climbing",
        "",
    ],
)
@pytest.mark.django_db
def test_gear_keeps_durable_categories(owner, household, gear_data, category):
    item = create_gear_item(actor=owner, household=household, data={**gear_data, "category": category})
    assert item.category == category


@pytest.mark.parametrize(
    "written, stored",
    [
        ("shelter", "Shelter"),
        ("SHELTER", "Shelter"),
        ("sleep-system", "Sleep system"),
        ("food_storage", "Food storage"),
    ],
)
@pytest.mark.django_db
def test_gear_category_variants_map_onto_the_vocabulary(owner, household, gear_data, written, stored):
    item = create_gear_item(actor=owner, household=household, data={**gear_data, "category": written})
    assert item.category == stored


@pytest.mark.parametrize("category", ["Camping", "Gizmo", "Sleep", "Water filter"])
@pytest.mark.django_db
def test_gear_rejects_categories_outside_the_vocabulary(owner, household, gear_data, category):
    with pytest.raises(ValidationError) as excinfo:
        create_gear_item(actor=owner, household=household, data={**gear_data, "category": category})
    assert "category" in excinfo.value.message_dict


@pytest.mark.django_db
def test_gear_vocabulary_has_no_food_categories():
    from apps.inventory.models import GearCategory, _category_is_food

    assert not [value for value, _ in GearCategory.choices if _category_is_food(value)]


def test_gear_form_offers_the_vocabulary_as_a_select():
    from apps.inventory.forms import GearItemForm
    from apps.inventory.models import GearCategory

    field = GearItemForm.base_fields["category"]
    offered = [value for value, _ in field.choices if value]
    assert offered == [value for value, _ in GearCategory.choices]
    assert isinstance(field.widget, forms.Select)





@pytest.mark.django_db
def test_gear_update_cannot_reclassify_durable_as_food(owner, household, gear_data):
    item = create_gear_item(actor=owner, household=household, data=gear_data)
    with pytest.raises(ValidationError):
        update_gear_item(
            actor=owner, household=household, item_id=item.pk, data={"category": "Meals"}
        )
    item.refresh_from_db()
    assert item.category == "Shelter"


@pytest.mark.django_db
def test_gear_form_shows_food_category_error_instead_of_saving(client, owner, household, gear_data):
    client.force_login(owner)
    payload = {key: value for key, value in gear_data.items() if key != "household"}
    payload["category"] = "Food"
    response = client.post(reverse("inventory:gear_create"), payload)
    assert response.status_code == 200
    assert b"belong in Pantry" in response.content
    assert not GearItem.objects.for_household(household).exists()

