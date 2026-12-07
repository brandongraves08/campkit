import hashlib
import json
import uuid

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from apps.mobile_api.models import PackingOperation
from apps.mobile_api.permissions import authenticate_mobile, not_found
from apps.mobile_api.serializers import bag_entry_dict, bag_snapshot, bag_summary, household_dict, packing_snapshot, trip_dict
from apps.mobile_api.services import (
    Bag,
    BagItem,
    Trip,
    active_household_for_member,
    household_gear_for_member,
    member_households,
    trip_for_member_household,
    trips_for_member_household,
)
from apps.trips.services import (
    BagItemVersionConflict,
    TripGearVersionConflict,
    add_bag_item,
    create_bag,
    delete_bag,
    move_bag_item,
    remove_bag_item,
    set_bag_item_packed_versioned,
    set_trip_gear_packed_versioned,
    update_bag,
    update_bag_item_quantity,
)


def _sync_error(code, message, status, **extra):
    return JsonResponse({"error": {"code": code, "message": message, **extra}}, status=status)


def _json_payload(request, *, required, optional=()):
    try:
        payload = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not set(required).issubset(payload) or not set(payload).issubset(set(required) | set(optional)):
        return None
    return payload


def _operation_id(payload):
    raw = payload.get("client_operation_id")
    if not isinstance(raw, str):
        return None
    try:
        return uuid.UUID(raw)
    except (ValueError, AttributeError):
        return None


def _valid_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        uuid.UUID(value)
    except (ValueError, AttributeError):
        return False
    return True


def _run_bag_operation(*, request, household, operation_id, bag_id=None, entry_id=None, mutate):
    canonical = {
        "method": request.method, "path": request.path, "household_id": str(household.pk),
        "body": json.loads(request.body),
    }
    request_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    existing = PackingOperation.objects.filter(actor=request.user, operation_id=operation_id).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            return _conflict_response()
        if existing.result is None:
            return _sync_error("operation_in_progress", "Operation is still being processed.", 409)
        result = existing.result
        return JsonResponse(result["body"], status=result["http_status"])
    try:
        with transaction.atomic():
            operation = PackingOperation.objects.create(
                actor=request.user, operation_id=operation_id, household=household,
                bag_id=bag_id, entry_id=entry_id, request_hash=request_hash,
            )
    except IntegrityError:
        existing = PackingOperation.objects.filter(actor=request.user, operation_id=operation_id).first()
        if existing and existing.request_hash == request_hash and existing.result is not None:
            return JsonResponse(existing.result["body"], status=existing.result["http_status"])
        if existing:
            return _conflict_response()
        raise
    try:
        body, status = mutate()
    except (ObjectDoesNotExist, PermissionDenied):
        operation.delete()
        return not_found()
    except BagItemVersionConflict as conflict:
        operation.delete()
        return _sync_error("version_conflict", "Bag entry changed.", 409,
                           packed=conflict.packed, version=conflict.version)
    except ValidationError as error:
        operation.delete()
        message = " ".join(error.messages)
        if "read-only" in message.lower() or "completed and cancelled" in message.lower():
            return _sync_error("trip_read_only", "Bag is read-only.", 409)
        if "already in" in message.lower() or "already exists" in message.lower():
            return _sync_error("duplicate_entry", message, 409)
        return _sync_error("invalid_request", message, 400)
    operation.result = {"http_status": status, "body": body}
    operation.save(update_fields=["result"])
    return JsonResponse(body, status=status)


def _parse_sync_payload(request):
    try:
        payload = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or set(payload) != {"packed", "client_operation_id", "base_version"}:
        return None
    if type(payload["packed"]) is not bool:
        return None
    if not isinstance(payload["client_operation_id"], str):
        return None
    try:
        operation_id = uuid.UUID(payload["client_operation_id"])
    except (ValueError, AttributeError):
        return None
    base_version = payload["base_version"]
    if isinstance(base_version, bool) or not isinstance(base_version, int) or base_version < 1:
        return None
    return {"packed": payload["packed"], "client_operation_id": operation_id, "base_version": base_version}


def _request_hash(*, household_id, trip_id, entry_id, payload):
    canonical = {
        "household_id": str(household_id),
        "trip_id": str(trip_id),
        "entry_id": int(entry_id),
        "packed": payload["packed"],
        "base_version": payload["base_version"],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _conflict_response():
    return _sync_error("idempotency_key_reused", "Operation ID was already used for a different request.", 409)


@require_GET
@authenticate_mobile
def households(request):
    rows = member_households(member=request.user)
    return JsonResponse({"households": [household_dict(row) for row in rows]})


@require_GET
@authenticate_mobile
def household_trips(request, household_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    # Keep the established membership-checked trip service as the query boundary.
    trips = trips_for_member_household(member=request.user, household=household)
    return JsonResponse({"trips": [trip_dict(trip) for trip in trips]})


@require_GET
@authenticate_mobile
def trip_packing(request, household_id, trip_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    # Do not query trips until the requested household membership is proven.
    trip = trip_for_member_household(trip_id=trip_id, household=household)
    if trip is None:
        return not_found()
    return JsonResponse(packing_snapshot(trip=trip, household=household))


@require_GET
@authenticate_mobile
def household_bags(request, household_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    bags = Bag.objects.filter(household=household).select_related("trip").order_by("name", "pk")
    return JsonResponse({"bags": [bag_summary(bag=bag) for bag in bags]})


@require_GET
@authenticate_mobile
def bag_detail(request, household_id, bag_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        return not_found()
    return JsonResponse(bag_snapshot(bag=bag, household=household))


def _household_bag(*, household, bag_id, lock=False):
    bags = Bag.objects.filter(household=household).select_related("trip")
    if lock:
        bags = bags.select_for_update()
    try:
        return bags.filter(pk=bag_id).first()
    except (TypeError, ValueError, ValidationError):
        return None


@csrf_exempt
@require_http_methods(["POST"])
@authenticate_mobile
@transaction.atomic
def bag_create(request, household_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"name", "client_operation_id"}, optional={"trip_id"})
    if (payload is None or _operation_id(payload) is None or not isinstance(payload.get("name"), str)
            or ("trip_id" in payload and payload["trip_id"] is not None and not _valid_uuid(payload["trip_id"]))):
        return _sync_error("invalid_request", "Bag name and client operation UUID are required.", 400)
    operation_id = _operation_id(payload)
    def mutate():
        bag = create_bag(actor=request.user, household=household, name=payload["name"], trip_id=payload.get("trip_id"))
        return {"bag": bag_snapshot(bag=bag, household=household)}, 201
    return _run_bag_operation(request=request, household=household, operation_id=operation_id, mutate=mutate)


@csrf_exempt
@require_http_methods(["PATCH"])
@authenticate_mobile
@transaction.atomic
def bag_update(request, household_id, bag_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"client_operation_id"}, optional={"name", "trip_id"})
    if (payload is None or _operation_id(payload) is None or not ({"name", "trip_id"} & set(payload))
            or ("trip_id" in payload and payload["trip_id"] is not None and not _valid_uuid(payload["trip_id"]))):
        return _sync_error("invalid_request", "A bag name or trip link and client operation UUID are required.", 400)
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        return not_found()
    def mutate():
        updated = update_bag(actor=request.user, bag_id=bag.pk, name=payload.get("name"),
                             trip_id=payload.get("trip_id", "__unchanged__"))
        return {"bag": bag_snapshot(bag=updated, household=household)}, 200
    return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                              bag_id=bag.pk, mutate=mutate)


@csrf_exempt
@require_http_methods(["DELETE"])
@authenticate_mobile
@transaction.atomic
def bag_delete(request, household_id, bag_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"client_operation_id"})
    if payload is None or _operation_id(payload) is None:
        return _sync_error("invalid_request", "A client operation UUID is required.", 400)
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        def missing_delete():
            delete_bag(actor=request.user, bag_id=bag_id)
            return {"deleted": True, "bag_id": str(bag_id)}, 200
        return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                                  mutate=missing_delete)
    def mutate():
        delete_bag(actor=request.user, bag_id=bag.pk)
        return {"deleted": True, "bag_id": str(bag.pk)}, 200
    return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                              bag_id=bag.pk, mutate=mutate)


@require_GET
@authenticate_mobile
def household_gear(request, household_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    gear = household_gear_for_member(member=request.user, household=household).order_by("name", "pk")
    return JsonResponse({"gear": [{
        "id": str(item.pk), "name": item.name, "category": item.category, "quantity": item.quantity,
        "weight_grams": item.weight_grams, "verification_status": item.verification_status,
    } for item in gear]})


@csrf_exempt
@require_http_methods(["POST"])
@authenticate_mobile
@transaction.atomic
def bag_entry_create(request, household_id, bag_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"gear_item_id", "quantity", "client_operation_id"})
    if payload is None or _operation_id(payload) is None or isinstance(payload.get("quantity"), bool) or not isinstance(payload.get("quantity"), int):
        return _sync_error("invalid_request", "Gear ID, positive integer quantity, and client operation UUID are required.", 400)
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        return not_found()
    def mutate():
        entry = add_bag_item(actor=request.user, bag_id=bag.pk, gear_item_id=payload["gear_item_id"], quantity=payload["quantity"])
        return {"entry": bag_entry_dict(entry=entry)}, 201
    return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                              bag_id=bag.pk, mutate=mutate)


@csrf_exempt
@require_http_methods(["PATCH"])
@authenticate_mobile
@transaction.atomic
def bag_entry_update(request, household_id, bag_id, entry_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"quantity", "base_version", "client_operation_id"})
    if payload is None or _operation_id(payload) is None or any(
        isinstance(payload.get(key), bool) or not isinstance(payload.get(key), int) or payload[key] < 1
        for key in ("quantity", "base_version")
    ):
        return _sync_error("invalid_request", "Positive quantity/version and client operation UUID are required.", 400)
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        return not_found()
    def mutate():
        entry = update_bag_item_quantity(actor=request.user, bag_id=bag.pk, entry_id=entry_id,
                                         quantity=payload["quantity"], base_version=payload["base_version"])
        return {"entry": bag_entry_dict(entry=entry)}, 200
    return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                              bag_id=bag.pk, entry_id=entry_id, mutate=mutate)


@csrf_exempt
@require_http_methods(["DELETE"])
@authenticate_mobile
@transaction.atomic
def bag_entry_delete(request, household_id, bag_id, entry_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"base_version", "client_operation_id"})
    if payload is None or _operation_id(payload) is None or isinstance(payload.get("base_version"), bool) or not isinstance(payload.get("base_version"), int) or payload["base_version"] < 1:
        return _sync_error("invalid_request", "Positive base version and client operation UUID are required.", 400)
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        return not_found()
    def mutate():
        remove_bag_item(actor=request.user, bag_id=bag.pk, entry_id=entry_id, base_version=payload["base_version"])
        return {"removed": True, "entry_id": str(entry_id)}, 200
    return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                              bag_id=bag.pk, entry_id=entry_id, mutate=mutate)


@csrf_exempt
@require_http_methods(["POST"])
@authenticate_mobile
@transaction.atomic
def bag_entry_move(request, household_id, bag_id, entry_id):
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    payload = _json_payload(request, required={"destination_bag_id", "base_version", "client_operation_id"})
    if payload is None or _operation_id(payload) is None or isinstance(payload.get("base_version"), bool) or not isinstance(payload.get("base_version"), int) or payload["base_version"] < 1:
        return _sync_error("invalid_request", "Destination, positive base version, and client operation UUID are required.", 400)
    bag = _household_bag(household=household, bag_id=bag_id)
    if bag is None:
        return not_found()
    def mutate():
        entry = move_bag_item(actor=request.user, source_bag_id=bag.pk, entry_id=entry_id,
                              destination_bag_id=payload["destination_bag_id"], base_version=payload["base_version"])
        return {"entry": bag_entry_dict(entry=entry)}, 200
    return _run_bag_operation(request=request, household=household, operation_id=_operation_id(payload),
                              bag_id=bag.pk, entry_id=entry_id, mutate=mutate)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def bag_collection(request, household_id):
    return household_bags(request, household_id) if request.method == "GET" else bag_create(request, household_id)


@csrf_exempt
@require_http_methods(["GET", "PATCH", "DELETE"])
def bag_resource(request, household_id, bag_id):
    if request.method == "GET":
        return bag_detail(request, household_id, bag_id)
    if request.method == "PATCH":
        return bag_update(request, household_id, bag_id)
    return bag_delete(request, household_id, bag_id)


@csrf_exempt
@require_http_methods(["PATCH", "DELETE"])
def bag_entry_resource(request, household_id, bag_id, entry_id):
    return bag_entry_update(request, household_id, bag_id, entry_id) if request.method == "PATCH" else bag_entry_delete(request, household_id, bag_id, entry_id)


@csrf_exempt
@require_http_methods(["PUT"])
@authenticate_mobile
@transaction.atomic
def bag_packing_sync(request, household_id, bag_id, entry_id):
    payload = _parse_sync_payload(request)
    if payload is None:
        return _sync_error("invalid_request", "A packed boolean, operation UUID, and positive base version are required.", 400)
    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()
    bag = Bag.objects.filter(household=household, pk=bag_id).select_related("trip").first()
    if bag is None:
        return not_found()
    canonical = {
        "household_id": str(household.pk), "bag_id": str(bag.pk), "entry_id": int(entry_id),
        "packed": payload["packed"], "base_version": payload["base_version"],
    }
    request_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    operation_id = payload["client_operation_id"]
    existing = PackingOperation.objects.filter(actor=request.user, operation_id=operation_id).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            return _conflict_response()
        if existing.result is not None:
            return JsonResponse(existing.result)
        return _sync_error("operation_in_progress", "Operation is still being processed.", 409)
    try:
        operation = PackingOperation.objects.create(
            actor=request.user, operation_id=operation_id, household=household, bag_id=bag.pk,
            entry_id=entry_id, request_hash=request_hash,
        )
    except IntegrityError:
        existing = PackingOperation.objects.filter(actor=request.user, operation_id=operation_id).first()
        if existing and existing.request_hash == request_hash and existing.result is not None:
            return JsonResponse(existing.result)
        if existing:
            return _conflict_response()
        raise
    try:
        entry, _changed = set_bag_item_packed_versioned(
            bag_id=bag.pk, entry_id=entry_id, packed=payload["packed"],
            base_version=payload["base_version"], actor=request.user,
        )
    except ObjectDoesNotExist:
        operation.delete()
        return not_found()
    except BagItemVersionConflict as conflict:
        operation.delete()
        return _sync_error("version_conflict", "Packing entry changed.", 409,
                           packed=conflict.packed, version=conflict.version)
    except ValidationError:
        operation.delete()
        return _sync_error("trip_read_only", "Bag packing is read-only.", 409)
    result = {"entry_id": str(entry.pk), "packed": entry.packed, "version": entry.version,
              "client_operation_id": str(operation_id)}
    operation.result = result
    operation.save(update_fields=["result"])
    return JsonResponse(result)


@csrf_exempt  # bearer-token native client: no session cookie, so CSRF adds nothing and blocks every write
@require_http_methods(["PUT"])
@authenticate_mobile
@transaction.atomic
def packing_sync(request, household_id, trip_id, entry_id):
    payload = _parse_sync_payload(request)
    if payload is None:
        return _sync_error("invalid_request", "A packed boolean, operation UUID, and positive base version are required.", 400)

    household = active_household_for_member(household_id=household_id, member=request.user)
    if household is None:
        return not_found()

    request_hash = _request_hash(household_id=household.pk, trip_id=trip_id, entry_id=entry_id, payload=payload)
    existing = PackingOperation.objects.filter(actor=request.user, operation_id=payload["client_operation_id"]).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            return _conflict_response()
        if existing.result is not None:
            return JsonResponse(existing.result)
        return _sync_error("operation_in_progress", "Operation is still being processed.", 409)

    trip = trip_for_member_household(trip_id=trip_id, household=household)
    if trip is None:
        return not_found()

    try:
        with transaction.atomic():
            operation = PackingOperation.objects.create(
                actor=request.user,
                operation_id=payload["client_operation_id"],
                household=household,
                trip_id=trip.pk,
                entry_id=entry_id,
                request_hash=request_hash,
            )
    except IntegrityError:
        existing = PackingOperation.objects.filter(actor=request.user, operation_id=payload["client_operation_id"]).first()
        if existing and existing.request_hash == request_hash and existing.result is not None:
            return JsonResponse(existing.result)
        if existing:
            return _conflict_response()
        raise

    try:
        entry, _changed = set_trip_gear_packed_versioned(
            trip_id=trip.pk,
            entry_id=entry_id,
            packed=payload["packed"],
            base_version=payload["base_version"],
            actor=request.user,
        )
    except ObjectDoesNotExist:
        operation.delete()
        return not_found()
    except TripGearVersionConflict as conflict:
        operation.delete()
        return _sync_error(
            "version_conflict", "Packing entry changed.", 409,
            packed=conflict.packed, version=conflict.version,
        )
    except ValidationError:
        operation.delete()
        return _sync_error("trip_read_only", "Trip packing is read-only.", 409)

    result = {
        "entry_id": str(entry.pk),
        "packed": entry.packed,
        "version": entry.version,
        "client_operation_id": str(payload["client_operation_id"]),
    }
    operation.result = result
    operation.save(update_fields=["result"])
    return JsonResponse(result)
