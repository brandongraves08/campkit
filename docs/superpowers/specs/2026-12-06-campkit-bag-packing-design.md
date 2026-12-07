# CampKit bag-level packing — design

Date: 2026-12-06
Status: Design for implementation review; mobile parity is in scope by Brandon’s 2026-12-06 amendment.
Repositories: `/root/campkit` (Django 5.2, server-rendered templates; PostgreSQL in deployment), `/root/campkit-mobile` client, and its existing mobile-backend worktree under `/root/campkit/.worktrees/campkit-mobile-backend`.

## Intent

Let a household keep named bag checklists for shared durable gear, optionally associate a bag with a trip, and independently track what has been packed into each bag. The user’s job is to prepare a bag without confusing its contents or packed state with the trip-wide packing checklist.

Examples: “Main duffel”, “Brandon’s backpack”, “Day pack”. Each entry is an association to existing household `GearItem`; it is not a copy of inventory. Pantry/consumables remain in meal and pantry flows.

## Relationship to existing packing and reusable gear kits

### Existing `TripGear`

Current packing is trip-level: `TripGear` associates a trip and gear item with quantity and `packed`. It remains the source of trip-wide packing/readiness, and existing TripGear screens and services keep their current meaning. Bag packing adds separate `Bag`/`BagItem` associations and separate per-bag `packed` state. Creating or editing a bag does not create/edit `TripGear`; changing `TripGear.packed` does not change any `BagItem.packed`; the same GearItem may independently appear in several bags and trips.

### Approved reusable gear kits (approved, not yet implemented)

**Decision: bag packing is independent and may ship before gear kits; it does not reuse kits or require the kit slice first.** The approved kit design solves reusable *trip lists/seeding* (save trip rows as named templates and copy selected associations into a trip). This design solves *physical container checklists* with bag-local packing state. Treating a bag as a kit would lose or conflate its container identity and packed state; requiring kits would defer a useful independently scoped journey and couple two distinct concepts. Both may reference the same household GearItem records later, but no kit model/API/UI is assumed here and this slice does not implement or duplicate kit lifecycle/seeding. If kits ship later, any bag↔kit seeding or synchronization is a separately designed additive feature; no automatic coupling or bidirectional sync.

## Goals and non-goals

### Goals

- Household-owned bags with a descriptive name and optional Trip association.
- Household GearItem entries with positive quantity, independent packed flag, and unique `(bag, gear_item)`.
- Create/rename/delete bags; add/remove entries; mark packed/unpacked; move an entry between bags.
- Per-bag packed entry/unit counts and packed weight, retaining estimated/confirmed weight distinctions from current inventory facts.
- Enforce member authorization and household consistency in domain services for every list, lookup, and mutation.
- Server-rendered Django UI, task-first styling, core journeys usable without JavaScript.
- Friendly protected-delete behavior for GearItem referenced by bag, preserving audit atomicity.

### Non-goals

- Editing/deleting shared GearItem through bag screens, copying GearItem facts, promoting estimates, or changing TripGear as a side effect.
- Pantry/consumables, trip seeding, gear-kit lifecycle, public sharing, task assignment, AI/recommendation, purchases, app-store submission, MCP endpoints, or provider calls. The native mobile app and additive mobile API are explicitly in scope below.
- Deploying or changing the private service in this design task. Deployment remains gated by implementation and independent QA.

## Product decisions and data model

Add models in `apps.trips` (or a focused app only if the implementer finds a strong existing convention and records that deviation):

- `Bag`: UUID primary key; required `household` FK; `name` (max 160, trimmed, non-empty); nullable `trip` FK; `created_by`; created/updated timestamps. Bag names are descriptive free text by explicit decision; duplicate names within a household are allowed because households may have multiple containers with the same familiar label. Name length and non-empty validation are constrained and tested. A standalone bag (`trip IS NULL`) is a normal first-class bag, always mutable subject to household membership. A trip-linked bag is mutable only while its trip is Planned or Confirmed; Completed/Cancelled bags are read-only. No separate bag lifecycle/status field is introduced.
- `BagItem`: FK to Bag; FK to GearItem using `PROTECT`; positive small integer quantity; Boolean `packed` default false; positive `version` default 1 for mobile concurrency. Database `CheckConstraint`s enforce `quantity >= 1` and `version >= 1`; database unique constraint `(bag, gear_item)`. `clean()` and all service writes reject cross-household bag/gear links. A model/database constraint alone cannot prove household equality across rows; enforce it in service/model validation and prove every service path.
- `Bag.trip` uses `SET_NULL`: deleting a trip does not delete a household’s bag checklist or its entries; the bag becomes standalone and mutable. Do not silently delete checklist data with a Trip.
- Removing a BagItem or deleting a Bag removes only bag associations. Bag deletion may cascade its BagItems; it must never delete a GearItem, TripGear, other BagItems, or a kit.

**Classification/status inventory (AGENTS.md):**

| Field | Decision | Enforcement/test |
|---|---|---|
| `Bag.name` | Free text by explicit decision: human-readable container label, not a classification; duplicate labels are useful. Constrained to trimmed, non-empty, max 160. | Service/form/model boundary tests for blank, whitespace-only, overlength, and accepted duplicate labels. |
| `Bag.trip` | Optional relation, not free-text classification; same-household relation required. | Cross-household link service/model tests; standalone lifecycle test; delete-trip SET_NULL test. |
| Trip `status` | Constrained by existing `Trip.Status` choices (`planned`, `confirmed`, `completed`, `cancelled`); bag policy keys off those exact states. | Tests prove planned/confirmed mutate and completed/cancelled reject at service level. No new status value. |
| `BagItem.quantity` | Constrained positive integer (>=1), not free text. | Database/model/service checks and failing-first create/edit/move-boundary tests for 0, negative, malformed, and valid neighbor. |
| `BagItem.packed` | Constrained Boolean, default false; not a shared TripGear flag. | Explicit true/false tests and independent-state tests across bags and trips. |
| `BagItem.version` | Constrained positive integer starting at 1; concurrency token, not a user classification. | Tests reject stale/nonpositive versions and prove successful updates increment exactly once. |
| `GearItem.category` and `GearItem.verification_status` in mobile snapshots | Existing constrained vocabularies (`GearCategory.choices` and `InventoryVerification.choices`); mobile must validate the exact server vocabulary and must not invent a category enum. | Serializer tests for allowed values; parser rejects unknown `verification_status`, accepts every supported category value as server-owned validated string/choice. |
| Mobile `read_only` / `read_only_reason` | Constrained Boolean and nullable enum: `completed`, `cancelled`, or null when mutable. | Snapshot tests for each lifecycle state and malformed reason/value rejection. |
| Mobile pending operation `status` and `errorCode` | Constrained to existing `OPERATION_STATUSES` (`pending`, `conflict`, `needs_attention`) and `OPERATION_ERROR_CODES`; no free-text status. | Repository parsing tests reject unknown values; sync tests exercise each supported transition/error. |
| `clientOperationId` | Constrained UUID identity, unique per actor for the idempotency ledger; never free text. | API tests prove invalid UUID rejection, identical replay, and changed-body reuse rejection. |
| Bag/entry “kind”, category, mode, or similar | None introduced. Gear classification remains existing `GearItem.category`; Pantry is out of scope. | No new unconstrained classification field. |

## Mobile API and native-client contract (in scope)

Expose additive endpoints under `/api/mobile/v1/`; do not alter existing endpoint shapes. Reuse `apps.mobile_api` bearer-token authentication, the `mobile:packing` scope, and active-household membership checks. Household IDs in URLs are selectors, never authorization proof; every read/write resolves the requested household for the authenticated member before querying bags, trips, entries, or gear. Foreign and absent objects return the same not-found response. Do not use session-cookie auth for native writes.

Recommended routes and payload semantics:

| Method + route | Contract |
|---|---|
| `GET /api/mobile/v1/households/{household_id}/bags/` | Authenticated, household-scoped list of bag summaries (bag id/name, optional trip id/name/status, entry and packed counts, snapshot timestamp). |
| `POST /api/mobile/v1/households/{household_id}/bags/` | Create bag from `{ "name": string, "trip_id": UUID|null, "client_operation_id": UUID }`; trip omitted/null means standalone. Return `201` and bag summary/snapshot. |
| `GET /api/mobile/v1/households/{household_id}/bags/{bag_id}/` | Full bag snapshot: bag metadata, read-only flag/reason, trip status when linked, and ordered entries with entry id, GearItem id/name/category, quantity, packed, row version, weight grams/total weight, and verification status needed for offline presentation/weight totals. No copied facts are persisted by server or client as authoritative inventory. |
| `PATCH /api/mobile/v1/households/{household_id}/bags/{bag_id}/` | Rename and/or link/unlink trip; JSON fields `name` and `trip_id` (omitted means unchanged, explicit null unlinks) plus `client_operation_id`. Return current bag snapshot. |
| `DELETE /api/mobile/v1/households/{household_id}/bags/{bag_id}/` | Delete bag and its associations only; JSON body `{ "client_operation_id": UUID }`; GearItem/TripGear/other bags remain untouched. |
| `GET /api/mobile/v1/households/{household_id}/gear/` | Household-scoped available durable gear choices for add flow: existing gear ID/name/category/quantity/weight/verification fields only. No Pantry rows. |
| `POST /api/mobile/v1/households/{household_id}/bags/{bag_id}/entries/` | Add an existing same-household GearItem from `{ "gear_item_id": UUID, "quantity": integer>=1, "client_operation_id": UUID }`; return `201` and entry snapshot/version. Duplicate association is a validation/conflict response without overwriting. |
| `PATCH /api/mobile/v1/households/{household_id}/bags/{bag_id}/entries/{entry_id}/` | Quantity edit from `{ "quantity": integer>=1, "base_version": integer>=1, "client_operation_id": UUID }`; only quantity is mutable here. Packed state uses sync route. |
| `DELETE /api/mobile/v1/households/{household_id}/bags/{bag_id}/entries/{entry_id}/` | Association-only removal from `{ "base_version": integer>=1, "client_operation_id": UUID }`. |
| `POST /api/mobile/v1/households/{household_id}/bags/{bag_id}/entries/{entry_id}/move/` | Online atomic move from `{ "destination_bag_id": UUID, "base_version": integer>=1, "client_operation_id": UUID }`; carry quantity; destination `packed=false`; reject destination duplicate; return new destination row snapshot. |
| `PUT /api/mobile/v1/households/{household_id}/bags/{bag_id}/packing/{entry_id}/` | Packed-state sync only; JSON exactly `{ "packed": boolean, "base_version": integer >= 1, "client_operation_id": UUID }`. Uses an entry row version, idempotent operation record, and version conflict response following the existing trip packing sync protocol. |

Every mutating request carries a UUID `client_operation_id` (the client-side property may be named `clientOperationId`, but the existing mobile API wire naming is snake_case). Persist an operation receipt unique on `(actor, client_operation_id)`, hash the canonical method/path/household/object/body, and replay the stored status/body for an identical request; return `409 idempotency_key_reused` if that UUID is reused for another request. The receipt makes online structural POST/PATCH/DELETE retry-safe as well as supporting the packed queue. Writes use `@csrf_exempt` only for bearer-token native-client routes (no session cookie); regression tests must instantiate `Client(enforce_csrf_checks=True)` and prove authenticated writes work without CSRF tokens, while bad/missing bearer tokens still fail. GET routes remain ordinary authenticated reads. All mutations delegate to the same household-authorized domain services as web; API code must not duplicate business rules or write models directly.

Error envelope follows existing T4/T5: `{ "error": { "code": string, "message": string, ...details } }`. Use `400 invalid_request` for malformed shape/UUID/primitive; `401 unauthorized` for missing/invalid bearer or scope; `404 not_found` for absent and foreign household objects; `409 version_conflict`, `idempotency_key_reused`, `operation_in_progress`, or `trip_read_only` for those exact conflicts. Do not return HTML errors from JSON routes.

For idempotent packed sync, persist an operation record unique on `(actor, client_operation_id)` and bind it to a canonical request hash including household, bag, entry, desired packed state, and base version. Replays with the same key and identical request return the stored acknowledgement; reusing the key with another request returns `409 idempotency_key_reused`; in-flight duplicate returns a bounded retryable response. Compare `base_version` atomically against `BagItem.version`; on stale version return `409 version_conflict` with current `{ "packed": boolean, "version": integer }` in the error envelope and do not mutate. Successful packed changes increment row version and return `{ "entry_id": string, "packed": boolean, "version": integer, "client_operation_id": UUID }`. Follow T4/T5 operation handling and bounded error codes/retry policy; do not invent a parallel sync protocol.

Snapshot integrity: client strictly validates JSON shape, UUIDs/positive IDs, nonempty bounded text, enum `Trip.Status` values, positive integer quantities, actual booleans, positive integer row versions, nonnegative weight values, allowed verification-state vocabulary, linked trip/bag identity, and array bounds before atomically replacing the encrypted local snapshot. Reject unknown critical fields/types and duplicate entry IDs or GearItem IDs within a bag; never partially save malformed data. The snapshot carries only facts needed to render the bag and calculate weight; any later downloaded snapshot refreshes live GearItem facts. Persist encrypted and partitioned by member + household using the existing `AccountVault`/SQLite repositories, and erase on sign-out/account clear. Offline edits never alter GearItem facts.

Native feature parity: mobile offers bag list/detail, create/rename/delete, add/edit/remove gear associations, move between bags, and packed/unpacked. Packed toggles are usable offline against an already-downloaded snapshot and queued as desired-state operations with base row version and `clientOperationId`, then synced through the endpoint above. Structural changes (create, rename/delete, add/edit/remove, move) require connectivity and must show an explicit “connect to sync bag changes” message while offline; they are not silently queued. This is not a web/mobile functional lag: the web app has no offline structural-edit capability either. It is a client-specific consistency boundary because these operations affect uniqueness, linked-trip mutability, or two-bag atomicity and require server-side validation against current membership/version; the existing T4/T5 queue is a per-row packed-state queue, not a structural transaction queue. Packed toggles are an added mobile offline capability. The native client must not claim these structural edits as queued offline.

## Mobile parity status and verification limits

The client worktree currently has existing trip packing patterns in `src/trips/trips-service.ts`, `src/sync/sync-engine.ts`, `src/components/PackingRow.tsx`, plus `src/storage/trips-repository.ts` and `src/storage/operations-repository.ts`; extend these rather than creating a parallel protocol. Existing backend patterns are in `apps/mobile_api` (T4/T5 routes, serializers, bearer auth, versioned sync/idempotency). At design time the mobile client has an existing worktree and the mobile backend has an existing worktree, both containing unrelated dirty/untracked changes; preserve them, verify branch/HEAD/status before editing, and stage only task-scoped files if authorized later.

Mobile verification is required: backend route/service tests, CSRF-exempt write regression tests with `Client(enforce_csrf_checks=True)`, Jest tests for strict parsing, encrypted repository scoping, offline packed queue/retry/conflict/idempotency and online move behavior, TypeScript typecheck, and real Android emulator/device evidence for list/detail, packing, offline queue then reconnect/sync, move, and error/read-only states. Jest alone is not native acceptance. iOS acceptance is also required if an available authorized iOS simulator/device can run the app; if unavailable, record the exact platform/device blocker and do not call iOS parity verified. No app-store submission.

## Domain services and behavior

All operations below require `actor`; service-layer membership checks are authoritative. Foreign, malformed, or inaccessible IDs return normal not-found/permission/validation behavior without revealing whether another household owns the object. Use transactions and row locks where a mutation races or moves rows.

Proposed interfaces (builder may follow established type conventions, but keep semantics and names unless a concrete conflict is recorded):

- `list_bags(*, actor, household) -> QuerySet[Bag]`: current household only; membership required.
- `get_bag_for_actor(*, actor, bag_id, lock=False) -> Bag`: scoped authorization; foreign bag indistinguishable from absent at UI boundary.
- `create_bag(*, actor, household, name, trip_id=None) -> Bag`: authorize household, resolve optional trip inside it, validate name/link, create atomically.
- `update_bag(*, actor, bag_id, name, trip_id=UNCHANGED) -> Bag`: rename and optionally link/unlink trip; omitted `trip_id` means leave the current relation unchanged, explicit `None` unlinks, and a supplied ID links. Validate the proposed name/link before save. Linking to completed/cancelled trip is rejected. A terminal-trip bag rejects rename and explicit unlink at service level. Trip deletion itself uses database `SET_NULL` and remains supported.
- `delete_bag(*, actor, bag_id) -> None`: only mutable bags; association-only delete.
- `add_bag_item(*, actor, bag_id, gear_item_id, quantity) -> BagItem`: positive quantity, same-household GearItem, duplicate rejected without changing existing entry.
- `set_bag_item_packed(*, actor, bag_id, entry_id, packed) -> BagItem`: entry must belong to bag; canonical boolean; bag must be mutable.
- `update_bag_item_quantity(*, actor, bag_id, entry_id, quantity) -> BagItem`: quantity >=1, authorization/status checks; support edit path rather than requiring delete/recreate.
- `remove_bag_item(*, actor, bag_id, entry_id) -> None`: remove association only.
- `move_bag_item(*, actor, source_bag_id, entry_id, destination_bag_id) -> BagItem`: atomic, both bags authorized and mutable, same household, entry is in source. Destination must not already contain same GearItem; if it does, reject with no writes (do not merge quantities or silently overwrite destination packed state). Preserve quantity; destination row starts `packed=False` because packing confirmation is bag-local and must be made explicitly. Delete source row only after all validation and destination creation is guaranteed atomic.
- `bag_packing_list(*, actor, bag_id)` and `bag_readiness(*, actor, bag_id)`: scoped reads; readiness includes total entry count, packed entry count, packed unit quantity, and packed estimated/confirmed/total grams. Calculate packed weight only from entries whose BagItem.packed is true, using `packed_gear_weight_totals` semantics so GearItem verification status remains authoritative. No entries means numeric zero totals and empty-list state.

All mutation views call these services; views/forms do not write model rows directly. A concurrent duplicate add/move must be stopped by the unique constraint and converted to a safe user-facing conflict, not a 500.

## UI flow (text sketch)

Bag list is reachable from existing Trips navigation (dedicated Bags page linked from trip list/detail; exact placement may follow current navigation convention). It shows bag name, linked trip or “Standalone”, packed/total counts, packed weight summary, and a clear create action. Empty household state explains that a bag can be made for a trip or kept standalone.

```text
Bags                                      [Create a bag]
Main duffel      Trip: Boundary Waters    2 / 4 packed · 1.8 kg packed
Day pack         Standalone               0 / 0 packed · 0 kg

Bag detail: Main duffel — Boundary Waters
[Rename] [Delete bag]
Packed: 2 of 4 entries (3 units) | Packed weight: 1.8 kg confirmed + 0.2 kg estimated
[Add gear: [household gear selector] quantity [1] [Add]]
☑ Stove ×1 · Confirmed              [Unpack] [Edit quantity] [Remove]
☐ Tent ×1 · Estimated               [Mark packed] [Edit quantity] [Remove]

Move item: [destination bag selector] [Move]
```

- Create form asks name and optional same-household trip. Editing can rename and link/unlink while mutable.
- Detail supports add, mark/unmark, quantity edit, move, entry remove, bag delete with explicit confirmation. All core actions are CSRF-protected POST forms; read screens are GET. No JavaScript is required.
- Completed/cancelled trip-linked bags display a read-only banner and no mutation controls; every service still rejects direct calls. Standalone bags remain mutable regardless of unrelated trip state.
- Gear deletion via inventory UI catches `ProtectedError` from a bag reference (including concurrent/race cases), presents a clear “remove this gear from bags first” message, and leaves GearItem and audit history unchanged. `delete_gear_item` is already atomic and records an audit row before deleting; new tests must prove that the audit insert rolls back when PROTECT prevents deletion.

## State and edge cases

- Empty household and empty bag render explicit helpful states; no fake rows or errors. Empty bag readiness is 0/0 with zero packed weight.
- No available household GearItem: explain how to add gear; do not offer Pantry as bag inventory.
- Invalid/nonpositive quantity or duplicate `(bag, gear_item)`: field/action error, no partial writes; a valid neighboring value remains accepted.
- Foreign household bag, gear, trip, or entry IDs reveal no record details and cause no writes.
- A GearItem referenced by a BagItem cannot be deleted; keep it and all associations, and roll back audit insertion. Friendly UI feedback, never a 500.
- Trip-linked bag mutations (create/link, rename, add/edit/remove/move/pack/unpack/delete) reject when the linked Trip is Completed or Cancelled. A move requires both source and destination mutable.
- Standalone bags are mutable throughout their lifetime; deleting a linked Trip detaches but preserves the bag and entries (`SET_NULL`).
- Move to a bag already containing that GearItem rejects atomically; no quantity merge. On success, quantity is carried, destination `packed=False`, source association removed.
- Bag and TripGear packed state are independent; same GearItem in multiple bags/trips has separate quantity and packed state.
- Estimates/unknowns remain exactly as stored on GearItem; no bag operation confirms them or copies a stale fact. Weight totals preserve the estimated/confirmed split.
- Duplicate bag names are allowed; name is descriptive free text, not an identity key. Whitespace is trimmed; name required, max 160 characters.

## Security and privacy

- Every service list/get/create/update/delete/add/remove/move/toggle/readiness validates active household membership and scopes every related row to that household.
- Optional Trip and GearItem references are resolved through authorized household querysets; posted IDs are never authorization proof. Entry lookup scopes through an authorized Bag.
- No new API/MCP/mobile write endpoint. Web forms use Django CSRF middleware and POST-only mutations.
- No shared GearItem edits/deletes, no provider calls, and no data leaves the existing private household boundary.
- Do not use production CT213 or real household data for tests or visual acceptance; use synthetic records in a disposable local DB.

## Rules → tests (failing-first required)

| Rule | Named test(s) / assertion |
|---|---|
| Every bag/entry list, lookup, readiness read, and mutation requires household membership; foreign IDs leak nothing. | `test_bag_services_scope_every_lookup_and_mutation_to_member_household`: parameterize list/get/readiness/create/link/rename/delete/add/quantity/packed/remove/move with nonmember and foreign IDs; assert not-found/denial and zero database changes; add view-level 404/message assertions. |
| Name is descriptive free text but constrained nonempty/trimmed/max length; duplicate labels intentionally permitted. | `test_bag_name_validation_trims_and_rejects_blank_or_overlong`; `test_duplicate_bag_names_are_allowed_within_household`. |
| Quantity must be >=1 on create, edit, and move-derived row. | `test_bag_item_quantity_must_be_positive_on_create_and_edit`; assert 0/negative reject and 1 accepts; invalid move does not alter either bag. |
| One gear association per bag. | `test_bag_item_unique_per_bag_and_duplicate_add_is_non_destructive`; assert DB constraint plus service conflict. |
| Cross-household Bag/GearItem/Trip links are rejected. | `test_create_and_update_bag_reject_foreign_trip`; `test_add_bag_item_rejects_foreign_gear`; `test_move_rejects_cross_household_bags_and_foreign_entry`; no writes. |
| Packed state is per bag and independent from TripGear. | `test_same_gear_has_independent_packed_state_in_two_bags_and_trip`; toggle each association and assert other rows unchanged. |
| Move is atomic; destination duplicate rejects; successful move keeps quantity and resets destination packed false. | `test_move_bag_item_validates_both_bags_and_destination_duplicate_atomically`; `test_move_preserves_quantity_but_resets_packed_state`. |
| Terminal-trip-linked bags are immutable at service layer; planned/confirmed are mutable; standalone stays mutable. | `test_completed_and_cancelled_trip_bags_reject_every_mutation_at_service`; parameterize all write operations; `test_planned_confirmed_and_standalone_bags_allow_mutation`. |
| Trip deletion preserves checklist as standalone. | `test_deleting_linked_trip_detaches_bag_and_preserves_items`. |
| Deleting referenced GearItem is protected with friendly UI message, not 500; audit writes roll back. | `test_gear_delete_referenced_by_bag_is_protected_and_audit_rolls_back`; assert GearItem/BagItem/audit counts unchanged and UI message/status is handled. |
| Empty bag and no-household-items states are intentional. | `test_bag_readiness_for_empty_bag_is_zero`; `test_bag_list_and_detail_render_empty_household_and_empty_bag_states`. |
| Bag items reference live GearItem facts; estimates are never silently promoted/copied. | `test_bag_entry_reads_live_gear_facts_without_copy_or_confirmation`; capture fields before operations, exercise edits/move, assert GearItem/provenance unchanged and estimated weight remains estimated. |
| Web mutations use POST + CSRF and service authorization; mobile writes use bearer auth, explicit CSRF exemption, household scope, and no session fallback. | `test_bag_mutations_are_post_only_and_csrf_protected`; mobile `Client(enforce_csrf_checks=True)` tests for bearer write success, missing/invalid token rejection, member/household mismatch and foreign IDs. |
| Mobile packed sync uses version checks and idempotency; repeated requests do not double-apply, stale updates conflict, key reuse with changed body rejects. | Backend `test_bag_packing_sync_idempotency_and_version_conflict` covers identical replay, changed-payload UUID reuse, concurrent/in-flight behavior, stale version and current-state response; jest `bag-sync-engine.test.ts` covers queue ack, retry, conflict, and operation ID preservation. |
| Mobile list/detail snapshots are household-scoped, strictly validated and atomically stored encrypted; malformed snapshots never replace a good snapshot. | Backend `test_mobile_bag_snapshot_shape_and_household_isolation`; Jest `bags-service.test.ts` and `bags-repository.test.ts` cover malformed types/UUIDs/version/quantity/weight/status/duplicates, wrong bag identity, atomic rollback, and member/household partitioning. |
| Mobile exposes all online bag journeys; packed toggles work offline and sync; structural changes fail clearly offline rather than silently diverging. | Jest `bags-service.test.ts`, `bag-sync-engine.test.ts`, `bag-screens.test.tsx`; native Android flow verifies offline packed toggle/reconnect sync, online create/add/edit/remove/move/delete and offline structural-action explanation. |

## Acceptance criteria

### Functional and regression tests

- Tests implement the Rules → tests table above, with failing-first evidence and explicit `rule → test → result` handoff.
- Cover all bag service operations, create/edit boundary validation, transaction rollback, model/database uniqueness/protection, cross-household IDs, foreign links, move conflicts, independent packed state, statuses, standalone lifecycle, and Trip deletion behavior.
- Verify removal/deletion changes associations only, never GearItem, TripGear, or another bag.
- Verify protected GearItem delete feedback and audit rollback for bag-only references; preserve existing trip/kit protection behavior when present.
- Verify empty states, ordinary form error redisplay, and current live GearItem facts/estimated-vs-confirmed totals.
- Existing suite remains passing; no GitHub Actions added. Full-suite pass is reported as coverage, not a correctness claim beyond named assertions.

### Independent web and mobile QA (not substituted by functional tests)

A separate QA owner inspects the actual running web UI at 1440×900 desktop and 390×844 mobile using current-build screenshots. Exercise create bag → add household gear → pack/unpack → edit quantity → move → remove/delete; inspect empty bag/list, validation/error, confirmation, and read-only terminal-trip states. Verify keyboard-only completion, labels/focus order, contrast, wrapping, clipping, no horizontal overflow, and that estimated/confirmed labels remain clear. Save and inspect screenshots; prior README screenshots and test-client output are not acceptance evidence.

Independently exercise the native app on a real Android emulator/device against a synthetic-only backend: authenticate, select household, download bag list/detail snapshot, create/add/edit/remove/move/delete online, pack while offline, inspect durable pending queue, reconnect and sync acknowledgement, handle version conflict/read-only/invalid snapshot, and verify encrypted/account/household isolation plus sign-out clearing. Capture current-build screenshots or screen recording and record device/API level, app build, backend revision, synthetic fixture, exact steps, and limitations. Run Jest and typecheck, but do not treat them as native evidence. If no authorized device/sandbox can satisfy the native run, keep that acceptance gate open; do not substitute Jest. iOS must similarly be verified where an authorized simulator/device exists, otherwise state the precise blocker.

### Deployment and documentation gates

- Design/implementation work does not itself authorize deployment. No public GitHub push or release metadata publication.
- Before any migration-bearing deployment, verify a current backup and preserve a rollback point; a code/image rollback may not reverse schema changes.
- Deploy only to existing private CampKit after local tests and independent functional/visual QA pass and a separate deployment authorization/gate is satisfied.
- Live verification must use synthetic-only data in a disposable/isolated path; exercise web and mobile behavior and verify cleanup by read-back. Never touch real household records or production CT213 for acceptance. The pre-existing mobile sandbox task `t_f9e8075f` records a concrete host-capacity/TLS/Android OAuth gate; that is an existing verification blocker, not a reason to defer mobile code or tests. Resolve the documented sandbox prerequisite before native live acceptance; do not alter its boundaries or touch production.
- Reconcile README and deployment README with the canonical deployment runbook; document only verified claims and use only current-build screenshots. State what was and was not deployed.

## Open builder calls (non-policy)

- Confirm exact Bags navigation placement and route/template names by following current trip-screen conventions; do not add a navigation framework or redesign.
- Confirm migration numbering at implementation time and follow current model/form/test conventions.
- If backend/SQLite test configuration cannot enforce a cross-row household equality constraint in SQL, retain service/model enforcement and explicitly test both direct service and database-level constraints that are feasible; do not claim database-level household enforcement.
- Keep the proposed service names unless a real existing naming conflict is found; record any API-name deviation in the implementation handoff.

## Approval boundary

This document resolves product policy for an implementation attempt; it does not implement, test, deploy, or approve the resulting code. The existing implementation child owns backend domain services, web UI, and additive mobile API; its original web-only scope is amended by the operator notes on that card. Its backend/API QA child must pass before the separately gated native-client implementation child starts; native independent QA follows that implementation. Keep the graph order and require web plus mobile acceptance for overall feature completion.