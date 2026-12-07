from django.utils import timezone

from apps.trips.models import Bag, BagItem, TripGear


def household_dict(household):
    return {"id": str(household.pk), "name": household.name}


def trip_dict(trip):
    return {
        "id": str(trip.pk),
        "name": trip.name,
        "destination": trip.destination,
        "start_date": trip.start_date.isoformat() if trip.start_date else None,
        "end_date": trip.end_date.isoformat() if trip.end_date else None,
        "party_size": trip.party_size,
        "conditions": trip.conditions,
        "status": trip.status,
    }


def packing_snapshot(*, trip, household):
    entries = (
        TripGear.objects.filter(trip=trip, gear_item__household=household)
        .select_related("gear_item")
        .order_by("pk")
    )
    return {
        "trip": {"id": str(trip.pk), "name": trip.name},
        "packing": [
            {
                "id": entry.pk,
                "packed": entry.packed,
                "quantity": entry.quantity,
                "version": entry.version,
                "gear": {
                    "id": str(entry.gear_item.pk),
                    "name": entry.gear_item.name,
                    "category": entry.gear_item.category,
                },
            }
            for entry in entries
        ],
    }


def bag_summary(*, bag):
    entries = list(BagItem.objects.filter(bag=bag).select_related("gear_item"))
    packed_entries = [entry for entry in entries if entry.packed]
    weights = {"estimated_grams": 0, "confirmed_grams": 0}
    for entry in packed_entries:
        weight = (entry.gear_item.weight_grams or 0) * entry.quantity
        key = "confirmed_grams" if entry.gear_item.verification_status == "confirmed" else "estimated_grams"
        weights[key] += weight
    weights["total_grams"] = weights["estimated_grams"] + weights["confirmed_grams"]
    return {
        "id": str(bag.pk), "name": bag.name,
        "trip": ({"id": str(bag.trip_id), "name": bag.trip.name, "status": bag.trip.status} if bag.trip_id else None),
        "entry_count": len(entries), "packed_count": len(packed_entries),
        "packed_units": sum(entry.quantity for entry in packed_entries),
        "packed_weight_grams": weights,
        "snapshot_at": timezone.now().isoformat(),
    }


def bag_snapshot(*, bag, household):
    read_only_reason = bag.trip.status if bag.trip_id and bag.trip.status in {"completed", "cancelled"} else None
    entries = (
        BagItem.objects.filter(bag=bag, gear_item__household=household)
        .select_related("gear_item").order_by("gear_item__name", "pk")
    )
    return {
        **bag_summary(bag=bag),
        "read_only": read_only_reason is not None,
        "read_only_reason": read_only_reason,
        "entries": [bag_entry_dict(entry=entry) for entry in entries],
    }


def bag_entry_dict(*, entry):
    gear = entry.gear_item
    return {
        "id": entry.pk,
        "gear_item_id": str(gear.pk),
        "name": gear.name,
        "category": gear.category,
        "quantity": entry.quantity,
        "packed": entry.packed,
        "version": entry.version,
        "weight_grams": gear.weight_grams,
        "total_weight_grams": (gear.weight_grams or 0) * entry.quantity,
        "verification_status": gear.verification_status,
    }
