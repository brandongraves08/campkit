# Mobile bag API contract

Versioned base: `/api/mobile/v1/`. These additive routes use bearer tokens with the existing `mobile:packing` scope. Resolve the requested household for the authenticated member before any bag, trip, entry, or gear lookup; absent and foreign rows return the same `404 {"error":{"code":"not_found","message":"Not found."}}` envelope. Native writes are bearer-authenticated and CSRF-exempt; they never use session-cookie authorization.

## Routes and payloads

| Method | Path | Request | Success |
|---|---|---|---|
| `GET` | `/households/{household_id}/bags/` | — | `{"bags":[BagSummary,...]}` |
| `POST` | `/households/{household_id}/bags/` | `{"name":string,"trip_id":UUID|null?,"client_operation_id":UUID}` | `201 {"bag":BagSnapshot}` |
| `GET` | `/households/{household_id}/bags/{bag_id}/` | — | `BagSnapshot` |
| `PATCH` | `/households/{household_id}/bags/{bag_id}/` | `{"client_operation_id":UUID,"name"?:string,"trip_id"?:UUID|null}`; at least one of `name`/`trip_id` | `200 {"bag":BagSnapshot}` |
| `DELETE` | `/households/{household_id}/bags/{bag_id}/` | `{"client_operation_id":UUID}` | `200 {"deleted":true,"bag_id":UUID}` |
| `GET` | `/households/{household_id}/gear/` | — | `{"gear":[GearChoice,...]}` |
| `POST` | `/households/{household_id}/bags/{bag_id}/entries/` | `{"gear_item_id":UUID,"quantity":positive integer,"client_operation_id":UUID}` | `201 {"entry":BagEntry}` |
| `PATCH` | `/households/{household_id}/bags/{bag_id}/entries/{entry_id}/` | `{"quantity":positive integer,"base_version":positive integer,"client_operation_id":UUID}` | `200 {"entry":BagEntry}` |
| `DELETE` | `/households/{household_id}/bags/{bag_id}/entries/{entry_id}/` | `{"base_version":positive integer,"client_operation_id":UUID}` | `200 {"removed":true,"entry_id":string}` |
| `POST` | `/households/{household_id}/bags/{bag_id}/entries/{entry_id}/move/` | `{"destination_bag_id":UUID,"base_version":positive integer,"client_operation_id":UUID}` | `200 {"entry":BagEntry}` |
| `PUT` | `/households/{household_id}/bags/{bag_id}/packing/{entry_id}/` | `{"packed":boolean,"base_version":positive integer,"client_operation_id":UUID}` | `200 {"entry_id":string,"packed":boolean,"version":positive integer,"client_operation_id":UUID}` |

`BagSummary` contains `id`, `name`, nullable `trip` (`id`, `name`, `status`), `entry_count`, `packed_count`, `packed_units`, `packed_weight_grams` (`estimated_grams`, `confirmed_grams`, `total_grams`), and ISO-8601 `snapshot_at`. Counts and weights are calculated from live referenced gear facts and packed entries; no facts are copied or confirmed by a bag operation.

`BagSnapshot` has the summary fields plus `read_only` (boolean), `read_only_reason` (null, `completed`, or `cancelled`), and ordered `entries`. Each `BagEntry` has integer `id`, UUID `gear_item_id`, `name`, `category`, positive integer `quantity`, Boolean `packed`, positive integer `version`, nullable `weight_grams`, `total_weight_grams`, and `verification_status`. `GearChoice` has `id`, `name`, `category`, inventory `quantity`, nullable `weight_grams`, and `verification_status`.

The client operation UUID is snake_case `client_operation_id` on the wire. It is unique per actor and shared with the existing `PackingOperation` ledger. The canonical request hash covers method, path, household ID, and full JSON body. An identical replay returns the original status and response body; reusing the UUID for different content returns `409 idempotency_key_reused`. Each successful BagItem quantity or packed-state update checks `base_version` atomically and increments the row version exactly once when changed. A stale version returns `409 version_conflict` with current `packed` and `version`; no mutation occurs. Moves require a source base version, are atomic, preserve quantity, and create the destination row unpacked at version 1.

## Error envelope

All API errors are JSON: `{"error":{"code":string,"message":string,...details}}`.

- `400 invalid_request`: malformed JSON shape, UUID or primitive, non-positive quantity/version, or invalid bag name/link.
- `401 unauthorized`: missing/invalid bearer token or required scope.
- `404 not_found`: missing and foreign household-scoped resources, including invalid/foreign move destinations.
- `409 version_conflict`: stale entry version; includes current `packed` and `version`.
- `409 idempotency_key_reused`: operation UUID reused for different canonical request.
- `409 operation_in_progress`: matching operation has no stored result yet.
- `409 trip_read_only`: a bag linked to a completed or cancelled trip was mutated.
- `409 duplicate_entry`: same GearItem already exists in the destination bag.

Structural mutations and packed sync delegate to the shared trip-domain bag services. Completed/cancelled linked bags are read-only. Standalone and planned/confirmed linked bags may be changed. Bag/entry removal affects associations only, never the GearItem record or TripGear state.

Regression evidence lives in `tests/mobile_api/test_bag_packing.py`; unsafe requests use `Client(enforce_csrf_checks=True)` and require bearer authentication.
