import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone
from oauth2_provider.models import AccessToken, get_application_model

from apps.households.models import Household, Membership, MembershipRole
from apps.inventory.models import GearItem
from apps.trips.models import Bag, BagItem

pytestmark = pytest.mark.django_db
BASE = "/api/mobile/v1/"
CALLBACK = "com.graveystudios.campkit://oauth/callback"


def _token(member, *, token="bag-token"):
    app = get_application_model().objects.create(
        user=member, name="Bag client", client_type="public", authorization_grant_type="authorization-code",
        redirect_uris=CALLBACK,
    )
    AccessToken.objects.create(user=member, application=app, token=token,
                               expires=timezone.now() + timedelta(minutes=10), scope="mobile:packing")


def _bag_fixture(member):
    household = Household.objects.create(name="Synthetic bag household")
    Membership.objects.create(household=household, user=member, role=MembershipRole.MEMBER)
    gear = GearItem.objects.create(household=household, name="Synthetic tent", category="shelter", weight_grams=800)
    bag = Bag.objects.create(household=household, created_by=member, name="Synthetic duffel")
    entry = BagItem.objects.create(bag=bag, gear_item=gear, quantity=1)
    return household, bag, gear, entry


def test_mobile_bag_snapshot_is_bearer_authenticated_and_household_scoped(db):
    member = get_user_model().objects.create_user(username="bag-member")
    household, bag, gear, entry = _bag_fixture(member)
    _token(member)
    client = Client()
    url = f"{BASE}households/{household.pk}/bags/{bag.pk}/"
    assert client.get(url).status_code == 401
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    response = client.get(url)
    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == str(bag.pk)
    assert payload["trip"] is None and payload["read_only"] is False
    assert payload["entry_count"] == 1 and payload["packed_count"] == 0 and payload["packed_units"] == 0
    assert payload["packed_weight_grams"] == {"estimated_grams": 0, "confirmed_grams": 0, "total_grams": 0}
    assert payload["snapshot_at"]
    assert payload["entries"] == [{
        "id": entry.pk, "gear_item_id": str(gear.pk), "name": gear.name, "category": gear.category,
        "quantity": 1, "packed": False, "version": 1, "weight_grams": 800,
        "total_weight_grams": 800, "verification_status": gear.verification_status,
    }]
    packed = client.put(f"{BASE}households/{household.pk}/bags/{bag.pk}/packing/{entry.pk}/",
                        data=__import__("json").dumps({"packed": True, "base_version": 1,
                                                       "client_operation_id": str(uuid.uuid4())}),
                        content_type="application/json")
    assert packed.status_code == 200
    refreshed = client.get(url).json()
    assert refreshed["packed_count"] == 1 and refreshed["packed_units"] == 1
    assert refreshed["packed_weight_grams"] == {"estimated_grams": 800, "confirmed_grams": 0, "total_grams": 800}
    foreign_user = get_user_model().objects.create_user(username="foreign-member")
    foreign_household = Household.objects.create(name="Other synthetic household")
    Membership.objects.create(household=foreign_household, user=foreign_user, role=MembershipRole.MEMBER)
    assert client.get(f"{BASE}households/{foreign_household.pk}/bags/{bag.pk}/").status_code == 404


def test_mobile_bag_zero_base_version_is_rejected_without_state_change(db):
    member = get_user_model().objects.create_user(username="bag-zero-version-member")
    household, bag, _gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True, HTTP_AUTHORIZATION="Bearer bag-token")
    response = client.put(
        f"{BASE}households/{household.pk}/bags/{bag.pk}/packing/{entry.pk}/",
        data=__import__("json").dumps({"packed": True, "base_version": 0,
                                       "client_operation_id": str(uuid.uuid4())}),
        content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    entry.refresh_from_db()
    assert entry.packed is False and entry.version == 1


def test_mobile_bag_snapshot_uses_per_unit_weight_for_bag_quantity(db):
    member = get_user_model().objects.create_user(username="bag-weight-member")
    household = Household.objects.create(name="Synthetic weight household")
    Membership.objects.create(household=household, user=member, role=MembershipRole.MEMBER)
    gear = GearItem.objects.create(household=household, name="Synthetic stove", quantity=4, weight_grams=250)
    bag = Bag.objects.create(household=household, created_by=member, name="Synthetic weighted bag")
    entry = BagItem.objects.create(bag=bag, gear_item=gear, quantity=2, packed=True)
    _token(member)
    client = Client(HTTP_AUTHORIZATION="Bearer bag-token")
    response = client.get(f"{BASE}households/{household.pk}/bags/{bag.pk}/")
    assert response.status_code == 200
    snapshot = response.json()
    assert snapshot["entries"][0]["weight_grams"] == 250
    assert snapshot["entries"][0]["total_weight_grams"] == 500
    assert snapshot["packed_weight_grams"] == {"estimated_grams": 500, "confirmed_grams": 0, "total_grams": 500}
    gear.weight_grams = 300
    gear.save(update_fields=["weight_grams"])
    refreshed = client.get(f"{BASE}households/{household.pk}/bags/{bag.pk}/").json()
    assert refreshed["entries"][0]["weight_grams"] == 300
    assert refreshed["entries"][0]["total_weight_grams"] == 600
    assert refreshed["packed_weight_grams"] == {"estimated_grams": 600, "confirmed_grams": 0, "total_grams": 600}


def test_mobile_bag_packing_write_is_csrf_exempt_versioned_and_idempotent(db):
    member = get_user_model().objects.create_user(username="bag-sync-member")
    household, bag, _gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    url = f"{BASE}households/{household.pk}/bags/{bag.pk}/packing/{entry.pk}/"
    operation_id = str(uuid.uuid4())
    payload = {"packed": True, "base_version": 1, "client_operation_id": operation_id}
    response = client.put(url, data=__import__("json").dumps(payload), content_type="application/json")
    assert response.status_code == 200
    assert response.json() == {"entry_id": str(entry.pk), "packed": True, "version": 2,
                               "client_operation_id": operation_id}
    entry.refresh_from_db()
    assert entry.packed is True and entry.version == 2
    replay = client.put(url, data=__import__("json").dumps(payload), content_type="application/json")
    assert replay.status_code == 200 and replay.json() == response.json()
    entry.refresh_from_db()
    assert entry.version == 2
    reused = {**payload, "packed": False}
    conflict = client.put(url, data=__import__("json").dumps(reused), content_type="application/json")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_key_reused"
    stale = {"packed": False, "base_version": 1, "client_operation_id": str(uuid.uuid4())}
    conflict = client.put(url, data=__import__("json").dumps(stale), content_type="application/json")
    assert conflict.status_code == 409
    assert conflict.json()["error"] == {"code": "version_conflict", "message": "Packing entry changed.",
                                         "packed": True, "version": 2}
    entry.refresh_from_db()
    assert entry.packed is True and entry.version == 2


def test_mobile_bag_structural_mutations_are_csrf_exempt_versioned_and_household_scoped(db):
    import json

    member = get_user_model().objects.create_user(username="bag-structural-member")
    household, source, gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    bags_url = f"{BASE}households/{household.pk}/bags/"

    def operation(**values):
        return {**values, "client_operation_id": str(uuid.uuid4())}

    create_payload = operation(name="Second duffel")
    created = client.post(bags_url, data=json.dumps(create_payload), content_type="application/json")
    assert created.status_code == 201
    replayed_create = client.post(bags_url, data=json.dumps(create_payload), content_type="application/json")
    assert replayed_create.status_code == 201 and replayed_create.json() == created.json()
    changed_reuse = {**create_payload, "name": "Different duffel"}
    rejected_reuse = client.post(bags_url, data=json.dumps(changed_reuse), content_type="application/json")
    assert rejected_reuse.status_code == 409
    assert rejected_reuse.json()["error"]["code"] == "idempotency_key_reused"
    destination_id = created.json()["bag"]["id"]
    assert Bag.objects.filter(pk=destination_id, household=household, name="Second duffel").exists()
    moving_gear = GearItem.objects.create(household=household, name="Synthetic lantern", category="lighting", weight_grams=200)
    move_entry = BagItem.objects.create(bag=source, gear_item=moving_gear, quantity=2)

    renamed = client.patch(f"{BASE}households/{household.pk}/bags/{destination_id}/",
                           data=json.dumps(operation(name="Renamed duffel")), content_type="application/json")
    assert renamed.status_code == 200 and renamed.json()["bag"]["name"] == "Renamed duffel"
    assert Bag.objects.get(pk=destination_id).name == "Renamed duffel"

    added = client.post(f"{BASE}households/{household.pk}/bags/{destination_id}/entries/",
                        data=json.dumps(operation(gear_item_id=str(gear.pk), quantity=3)), content_type="application/json")
    assert added.status_code == 201
    destination_entry = BagItem.objects.get(bag_id=destination_id, gear_item=gear)
    assert destination_entry.quantity == 3 and destination_entry.packed is False

    changed = client.patch(f"{BASE}households/{household.pk}/bags/{destination_id}/entries/{destination_entry.pk}/",
                           data=json.dumps(operation(quantity=4, base_version=1)), content_type="application/json")
    assert changed.status_code == 200
    destination_entry.refresh_from_db()
    assert destination_entry.quantity == 4 and destination_entry.version == 2
    stale_quantity = client.patch(f"{BASE}households/{household.pk}/bags/{destination_id}/entries/{destination_entry.pk}/",
                                  data=json.dumps(operation(quantity=5, base_version=1)), content_type="application/json")
    assert stale_quantity.status_code == 409
    assert stale_quantity.json()["error"]["code"] == "version_conflict"
    destination_entry.refresh_from_db()
    assert destination_entry.quantity == 4 and destination_entry.version == 2

    moved = client.post(f"{BASE}households/{household.pk}/bags/{source.pk}/entries/{move_entry.pk}/move/",
                        data=json.dumps(operation(destination_bag_id=str(destination_id), base_version=1)), content_type="application/json")
    assert moved.status_code == 200
    assert not BagItem.objects.filter(pk=move_entry.pk).exists()
    moved_entry = BagItem.objects.get(pk=moved.json()["entry"]["id"])
    assert moved_entry.bag_id == uuid.UUID(destination_id) and moved_entry.quantity == 2 and not moved_entry.packed
    moving_gear.refresh_from_db()
    assert moving_gear.quantity == 1 and moving_gear.weight_grams == 200

    removed = client.delete(f"{BASE}households/{household.pk}/bags/{destination_id}/entries/{destination_entry.pk}/",
                            data=json.dumps(operation(base_version=2)), content_type="application/json")
    assert removed.status_code == 200 and not BagItem.objects.filter(pk=destination_entry.pk).exists()
    delete_payload = operation()
    deleted = client.delete(f"{BASE}households/{household.pk}/bags/{destination_id}/",
                            data=json.dumps(delete_payload), content_type="application/json")
    assert deleted.status_code == 200 and not Bag.objects.filter(pk=destination_id).exists()
    replayed_delete = client.delete(f"{BASE}households/{household.pk}/bags/{destination_id}/",
                                    data=json.dumps(delete_payload), content_type="application/json")
    assert replayed_delete.status_code == 200 and replayed_delete.json() == deleted.json()
    assert GearItem.objects.filter(pk=gear.pk).exists()


def test_mobile_bag_mutations_reject_foreign_links_and_invalid_ids_without_leaking(db):
    import json

    member = get_user_model().objects.create_user(username="bag-link-member")
    household, bag, _gear, entry = _bag_fixture(member)
    foreign_member = get_user_model().objects.create_user(username="bag-link-foreign")
    foreign_household = Household.objects.create(name="Foreign link household")
    Membership.objects.create(household=foreign_household, user=foreign_member, role=MembershipRole.MEMBER)
    foreign_gear = GearItem.objects.create(household=foreign_household, name="Foreign stove", category="cooking")
    foreign_bag = Bag.objects.create(household=foreign_household, created_by=foreign_member, name="Foreign bag")
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"

    def operation(**values):
        return {**values, "client_operation_id": str(uuid.uuid4())}

    add = client.post(f"{BASE}households/{household.pk}/bags/{bag.pk}/entries/",
                      data=json.dumps(operation(gear_item_id=str(foreign_gear.pk), quantity=1)), content_type="application/json")
    assert add.status_code == 404 and add.json()["error"]["code"] == "not_found"
    move = client.post(f"{BASE}households/{household.pk}/bags/{bag.pk}/entries/{entry.pk}/move/",
                       data=json.dumps(operation(destination_bag_id=str(foreign_bag.pk), base_version=1)), content_type="application/json")
    assert move.status_code == 404 and move.json()["error"]["code"] == "not_found"
    invalid = client.post(f"{BASE}households/{household.pk}/bags/{bag.pk}/entries/",
                          data=json.dumps(operation(gear_item_id="not-a-uuid", quantity=1)), content_type="application/json")
    assert invalid.status_code == 400 and invalid.json()["error"]["code"] == "invalid_request"
    invalid_move = client.post(f"{BASE}households/{household.pk}/bags/{bag.pk}/entries/{entry.pk}/move/",
                               data=json.dumps(operation(destination_bag_id="not-a-uuid", base_version=1)), content_type="application/json")
    assert invalid_move.status_code == 404 and invalid_move.json()["error"]["code"] == "not_found"
    invalid_trip = client.post(f"{BASE}households/{household.pk}/bags/",
                               data=json.dumps(operation(name="Bad trip link", trip_id="not-a-uuid")),
                               content_type="application/json")
    assert invalid_trip.status_code == 400 and invalid_trip.json()["error"]["code"] == "invalid_request"
    from apps.trips.services import create_trip
    foreign_trip = create_trip(actor=foreign_member, household=foreign_household, data={"name": "Foreign trip"})
    create_foreign_link = client.post(f"{BASE}households/{household.pk}/bags/",
                                      data=json.dumps(operation(name="Foreign trip bag", trip_id=str(foreign_trip.pk))),
                                      content_type="application/json")
    assert create_foreign_link.status_code == 404 and create_foreign_link.json()["error"]["code"] == "not_found"
    update_foreign_link = client.patch(f"{BASE}households/{household.pk}/bags/{bag.pk}/",
                                       data=json.dumps(operation(trip_id=str(foreign_trip.pk))),
                                       content_type="application/json")
    assert update_foreign_link.status_code == 404 and update_foreign_link.json()["error"]["code"] == "not_found"
    assert BagItem.objects.filter(pk=entry.pk, bag=bag).exists()


@pytest.mark.parametrize("auth_mode", ["missing", "invalid", "session_only"])
@pytest.mark.parametrize("method", ["post", "patch", "delete", "put"])
def test_unsafe_bag_routes_require_bearer_and_return_json_401_without_writes(db, auth_mode, method):
    import json

    member = get_user_model().objects.create_user(username=f"auth-{auth_mode}-{method}", password="pw")
    household, bag, _gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True)
    if auth_mode == "invalid":
        client.defaults["HTTP_AUTHORIZATION"] = "Bearer not-a-token"
    elif auth_mode == "session_only":
        client.force_login(member)
        read = client.get(f"{BASE}households/{household.pk}/bags/{bag.pk}/")
        assert read.status_code == 401
        assert read["Content-Type"].startswith("application/json")
        assert read.json()["error"]["code"] == "unauthorized"
    urls = {
        "post": f"{BASE}households/{household.pk}/bags/",
        "patch": f"{BASE}households/{household.pk}/bags/{bag.pk}/",
        "delete": f"{BASE}households/{household.pk}/bags/{bag.pk}/",
        "put": f"{BASE}households/{household.pk}/bags/{bag.pk}/packing/{entry.pk}/",
    }
    payloads = {
        "post": {"name": "Unauthorized bag", "client_operation_id": str(uuid.uuid4())},
        "patch": {"name": "Unauthorized rename", "client_operation_id": str(uuid.uuid4())},
        "delete": {"client_operation_id": str(uuid.uuid4())},
        "put": {"packed": True, "base_version": 1, "client_operation_id": str(uuid.uuid4())},
    }
    before_count = Bag.objects.filter(household=household).count()
    response = getattr(client, method)(urls[method], data=json.dumps(payloads[method]), content_type="application/json")
    assert response.status_code == 401
    assert response["Content-Type"].startswith("application/json")
    assert response.json()["error"]["code"] == "unauthorized"
    assert Bag.objects.filter(household=household).count() == before_count
    assert Bag.objects.get(pk=bag.pk).name == "Synthetic duffel"
    assert BagItem.objects.filter(pk=entry.pk, bag=bag, packed=False, version=1).exists()


def test_csrf_enforcing_bearer_writes_accept_no_csrf_token_on_post_patch_delete_and_put(db):
    import json

    member = get_user_model().objects.create_user(username="csrf-positive-member")
    household, bag, gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    post = client.post(f"{BASE}households/{household.pk}/bags/",
                       data=json.dumps({"name": "Created via API", "client_operation_id": str(uuid.uuid4())}),
                       content_type="application/json")
    assert post.status_code == 201
    created_bag = Bag.objects.get(pk=post.json()["bag"]["id"])
    assert created_bag.name == "Created via API"
    patch = client.patch(f"{BASE}households/{household.pk}/bags/{bag.pk}/",
                         data=json.dumps({"name": "Renamed via API", "client_operation_id": str(uuid.uuid4())}),
                         content_type="application/json")
    assert patch.status_code == 200 and Bag.objects.get(pk=bag.pk).name == "Renamed via API"
    delete = client.delete(f"{BASE}households/{household.pk}/bags/{created_bag.pk}/",
                           data=json.dumps({"client_operation_id": str(uuid.uuid4())}), content_type="application/json")
    assert delete.status_code == 200 and not Bag.objects.filter(pk=created_bag.pk).exists()
    put = client.put(f"{BASE}households/{household.pk}/bags/{bag.pk}/packing/{entry.pk}/",
                     data=json.dumps({"packed": True, "base_version": 1, "client_operation_id": str(uuid.uuid4())}),
                     content_type="application/json")
    entry.refresh_from_db()
    assert put.status_code == 200 and entry.packed is True and entry.version == 2


def test_mobile_duplicate_entry_is_409_and_preserves_existing_api_entry(db):
    import json

    member = get_user_model().objects.create_user(username="duplicate-api-member")
    household, bag, gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    before = (entry.quantity, entry.packed, entry.version, BagItem.objects.filter(bag=bag, gear_item=gear).count())
    response = client.post(f"{BASE}households/{household.pk}/bags/{bag.pk}/entries/",
                           data=json.dumps({"gear_item_id": str(gear.pk), "quantity": 9,
                                            "client_operation_id": str(uuid.uuid4())}),
                           content_type="application/json")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_entry"
    entry.refresh_from_db()
    assert (entry.quantity, entry.packed, entry.version) == before[:3]
    assert BagItem.objects.filter(bag=bag, gear_item=gear).count() == 1


@pytest.mark.parametrize("status,reason", [("completed", "completed"), ("cancelled", "cancelled")])
def test_mobile_terminal_trip_bag_snapshot_and_write_guard(db, status, reason):
    import json
    from apps.trips.models import Trip

    member = get_user_model().objects.create_user(username=f"terminal-trip-{status}")
    household, bag, _gear, entry = _bag_fixture(member)
    trip = Trip.objects.create(household=household, name="Terminal trip", status=status, created_by=member)
    bag.trip = trip
    bag.save(update_fields=["trip"])
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    url = f"{BASE}households/{household.pk}/bags/{bag.pk}/"
    snapshot = client.get(url).json()
    assert snapshot["trip"]["status"] == status
    assert snapshot["read_only"] is True and snapshot["read_only_reason"] == reason
    response = client.patch(url, data=json.dumps({"name": "Should not change", "client_operation_id": str(uuid.uuid4())}),
                            content_type="application/json")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "trip_read_only"
    assert Bag.objects.get(pk=bag.pk).name == "Synthetic duffel"
    assert BagItem.objects.filter(pk=entry.pk, bag=bag, quantity=1, version=1, packed=False).exists()


@pytest.mark.parametrize("status", ["planned", "confirmed"])
def test_mobile_planned_and_confirmed_trip_bags_remain_mutable(db, status):
    import json
    from apps.trips.models import Trip

    member = get_user_model().objects.create_user(username=f"mutable-trip-{status}")
    household, bag, _gear, _entry = _bag_fixture(member)
    trip = Trip.objects.create(household=household, name="Open trip", status=status, created_by=member)
    bag.trip = trip
    bag.save(update_fields=["trip"])
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    url = f"{BASE}households/{household.pk}/bags/{bag.pk}/"
    snapshot = client.get(url).json()
    assert snapshot["trip"]["status"] == status
    assert snapshot["read_only"] is False and snapshot["read_only_reason"] is None
    response = client.patch(url, data=json.dumps({"name": f"Changed {status}", "client_operation_id": str(uuid.uuid4())}),
                            content_type="application/json")
    assert response.status_code == 200
    assert Bag.objects.get(pk=bag.pk).name == f"Changed {status}"


@pytest.mark.parametrize("operation_id_case,client_operation_id", [("malformed", "not-a-uuid"), ("missing", None)])
@pytest.mark.parametrize("method", ["post", "patch", "delete", "put"])
def test_mobile_bag_writes_reject_malformed_or_missing_operation_id_without_mutation(db, method, operation_id_case, client_operation_id):
    import json

    member = get_user_model().objects.create_user(username=f"op-id-{method}-{operation_id_case}")
    household, bag, gear, entry = _bag_fixture(member)
    _token(member)
    client = Client(enforce_csrf_checks=True)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer bag-token"
    urls = {
        "post": f"{BASE}households/{household.pk}/bags/",
        "patch": f"{BASE}households/{household.pk}/bags/{bag.pk}/",
        "delete": f"{BASE}households/{household.pk}/bags/{bag.pk}/",
        "put": f"{BASE}households/{household.pk}/bags/{bag.pk}/packing/{entry.pk}/",
    }
    payloads = {
        "post": {"name": "Invalid operation", "client_operation_id": client_operation_id},
        "patch": {"name": "Invalid operation", "client_operation_id": client_operation_id},
        "delete": {"client_operation_id": client_operation_id},
        "put": {"packed": True, "base_version": 1, "client_operation_id": client_operation_id},
    }
    if operation_id_case == "missing":
        payloads[method].pop("client_operation_id")
    response = getattr(client, method)(urls[method], data=json.dumps(payloads[method]), content_type="application/json")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert Bag.objects.filter(household=household).count() == 1
    assert Bag.objects.get(pk=bag.pk).name == "Synthetic duffel"
    assert BagItem.objects.filter(pk=entry.pk, bag=bag, gear_item=gear, quantity=1, packed=False, version=1).count() == 1
