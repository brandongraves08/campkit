# CampKit Bag Packing Implementation Plan

> **For agentic workers:** Use the repo’s configured implementation workflow and work task-by-task; steps use checkbox (`- [ ]`) syntax for tracking. Do not implement this design card; this plan is for the dependent implementation and QA chain.

**Goal:** Add household bag checklists with independent packed state to CampKit web and native mobile clients, preserving shared GearItem facts and supporting offline packed-state sync.

**Architecture:** Add `Bag`/`BagItem` as distinct household-scoped associations in `apps.trips`, with all domain rules in shared services. Extend the additive bearer-auth mobile API and its existing T4/T5 versioned/idempotent packing-sync protocol; extend the existing encrypted snapshot repository, desired-state queue, screens, and `PackingRow` on the existing mobile worktree. Web and native online journeys ship together; only structural mobile edits require connectivity, while packed toggles queue offline.

**Tech Stack:** Django 5.2, PostgreSQL deployment / project test DB, Django templates/forms, pytest/pytest-django; Expo + React Native + TypeScript, SQLite encrypted per-account storage, Jest; Android emulator/device evidence.

**Spec:** `docs/superpowers/specs/2026-12-06-campkit-bag-packing-design.md`

## Global Constraints

- Every product rule has a failing-first test and a named `rule → test → result` handoff.
- Household membership and same-household foreign keys are enforced in shared domain services; foreign IDs reveal nothing.
- `BagItem.gear_item` is `PROTECT`; deleting a referenced GearItem shows friendly UI feedback and rolls back the preceding audit insert.
- `BagItem.packed` is independent from other BagItems and `TripGear.packed`; GearItem facts/provenance are referenced live, never copied or promoted.
- Standalone bags are mutable; Planned/Confirmed trip-linked bags are mutable; Completed/Cancelled trip-linked bags reject all mutations at service level.
- Gear only; Pantry/consumables remain in meals/pantry. No kits, mobile app-store submission, MCP, provider calls, GitHub Actions, public push, or public release.
- Mobile endpoints are additive under `/api/mobile/v1/`, bearer-token authenticated with `mobile:packing`; native write routes are CSRF-exempt and tested with `Client(enforce_csrf_checks=True)`.
- Extend T4/T5 `clientOperationId` + row-version sync; do not build a parallel protocol. Strictly validate snapshots before atomically storing in the encrypted member+household partition.
- Online mobile parity includes bag CRUD, entry CRUD, move, and packed toggle. Only structural mutations are connectivity-gated; offline packed toggles remain queued/synced.
- Preserve known dirty/untracked files in `/root/campkit`, `/root/campkit/.worktrees/campkit-mobile-backend`, and `/root/campkit-mobile/.worktrees/campkit-mobile-client`; inspect status and HEAD at kickoff and stage explicit paths only when authorized.
- Use synthetic-only disposable data. Never use production CT213 or real household data. No deployment until tests, independent web/mobile QA, backup/rollback, and explicit deployment gate pass.

## Review Focus

- Foreign household IDs across every service and endpoint must not disclose existence or write state; test the full lookup/mutation matrix.
- Independent packed state across two bags and TripGear must be exercised, including after move and server refresh.
- Stale/replayed clientOperationId payloads must return the exact existing T4/T5 outcomes without double mutation; CSRF exemption must not weaken bearer authentication.
- Malformed mobile snapshots (wrong IDs, missing/extra critical fields, duplicate entries, unsafe integer, wrong primitive, invalid status, bad version/weight) must not replace a valid encrypted snapshot.
- Protected GearItem deletion must retain both GearItem and associations and roll back audit; Completed/Cancelled bags must reject every service/API write, not only hide controls.

---

## File Map

### Backend `/root/campkit` (base branch `feat/campkit-v1`)

- Modify `apps/trips/models.py`: `Bag`, `BagItem`, unique `(bag, gear_item)`, `CheckConstraint(quantity >= 1)`, `CheckConstraint(version >= 1)`, GearItem PROTECT, Trip SET_NULL, and `BagItem.version` for optimistic sync.
- Create next `apps/trips/migrations/NNNN_bag_packing.py` after checking live migration graph; reversible schema changes, no data copy.
- Modify `apps/trips/services.py`: authorized bag operations, locking, trip status policy, move atomicity, bag counts/weight.
- Modify `apps/inventory/views.py` (and service only if necessary) for friendly protected GearItem delete; preserve `transaction.atomic` audit rollback.
- Modify `apps/trips/forms.py`, `views.py`, `urls.py`, `templates/trips/*`; follow existing trip UI patterns.
- Modify/add `tests/trips/test_bag_packing.py`, `tests/inventory/test_gear.py`, UI/accessibility tests under `tests/ui/`.
- Update canonical invariant section in `/root/lab-docs/docs/superpowers/specs/2026-11-01-campkit-design.md` in the same implementation change, preserving that repo’s dirty state; do not commit unrelated changes.

### Mobile backend `/root/campkit/.worktrees/campkit-mobile-backend` (branch `feat/campkit-mobile-backend-20261110`)

- Modify `apps/mobile_api/urls.py`, `views.py`, `serializers.py`, `services.py`, `models.py`; create migration for bag-sync idempotency record only if existing `PackingOperation` cannot safely generalize while preserving current trip semantics.
- Add `tests/mobile_api/test_bag_snapshots.py`, `test_bag_mutations.py`, and `test_bag_packing_sync.py`; follow current `apps/mobile_api` bearer-token and `PackingOperation` patterns.
- Keep T4/T5 trip endpoints/backward compatibility unchanged; new bag routes and operation identity must be additive.

### Native client `/root/campkit-mobile/.worktrees/campkit-mobile-client` (branch `feat/campkit-mobile-client-20261110`)

- Extend `src/trips/trips-service.ts` (or rename only if all current call sites/tests migrate consistently); add strict bag DTO parsers and API calls in `src/api/http.ts`.
- Add encrypted snapshot persistence in `src/storage/bags-repository.ts` and schema/migration changes to `src/storage/database.ts`; partition by authenticated member + household and clear on sign-out via `AccountVault`.
- Extend `src/storage/operations-repository.ts`, `src/sync/operation-types.ts`, `src/sync/sync-engine.ts` for bag packed desired-state operations using existing row version, stable UUID `clientOperationId`, retry/conflict/ack semantics.
- Add bag list/detail screens under `app/` and UI components; extend `src/components/PackingRow.tsx` where shared presentation is appropriate. Keep existing trip packing tests green.
- Add Jest tests in adjacent `__tests__`/`*.test.ts(x)` files; inspect actual test layout before writing. Do not modify unrelated dirty `app.json`, docs, auth/token files, or existing screenshot artifacts.

## Interfaces

- Backend shared services (from spec): `list_bags(*, actor, household)`, `get_bag_for_actor(*, actor, bag_id, lock=False)`, `create_bag(*, actor, household, name, trip_id=None)`, `update_bag(*, actor, bag_id, name, trip_id=UNCHANGED)` (omitted relation means unchanged; explicit `None` unlinks), `delete_bag(*, actor, bag_id)`, `add_bag_item(*, actor, bag_id, gear_item_id, quantity)`, `update_bag_item_quantity(*, actor, bag_id, entry_id, quantity)`, `set_bag_item_packed(*, actor, bag_id, entry_id, packed)`, `remove_bag_item(*, actor, bag_id, entry_id)`, `move_bag_item(*, actor, source_bag_id, entry_id, destination_bag_id)`, `bag_packing_list(*, actor, bag_id)`, `bag_readiness(*, actor, bag_id)`.
- `BagItem.version` starts at 1; successful mutable row writes increment it; stale mobile base versions return conflict with current packed/version and do not write. Move carries quantity into a new destination row at version 1 and `packed=False`; it rejects destination duplicate atomically.
- Mobile API routes and request/response shapes are defined in the spec’s “Mobile API and native-client contract”. Set exact URL names and snake/camel conversion consistently with existing mobile API. Preserve `clientOperationId` semantics and error codes from trip packing.
- Client snapshot is validated as `unknown`, then atomically persisted encrypted. Queue operation keeps `memberId`, `householdId`, `bagId`, `entryId`, desired `packed`, `baseVersion`, UUID operation ID, status, timestamp/error code. Structural edits require an online response and fresh snapshot; do not enqueue them.

## Task 1: Bag schema, domain services, and core invariants

**Files:** Backend `apps/trips/models.py`, next migration, `apps/trips/services.py`, `tests/trips/test_bag_packing.py`.

**Produces:** Models and services from Interfaces; versioned row semantics are implemented here so API/UI callers share them.

- [ ] Write failing tests for household-scoped list/get/create/rename/delete, optional Trip link, same-household validation, blank/whitespace/overlength name, duplicate bag labels allowed, positive quantity create/edit, unique `(bag, gear_item)`, independent packed state, and same-household GearItem requirements.
- [ ] Write failing tests for Planned/Confirmed acceptance; Completed/Cancelled rejection on every mutation; standalone mutability; trip delete SET_NULL preserving bag/items; bag delete association-only; entry remove association-only; move success quantity preservation/packed reset; move destination duplicate and foreign/terminal bag rollback.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_bag_packing.py -q`; confirm intended missing behavior failures.
- [ ] Implement `Bag`/`BagItem` with household FK, optional Trip `SET_NULL`, GearItem `PROTECT`, `version=PositiveIntegerField(default=1)`, unique constraint, positive quantity validation and next reversible migration. Do not add a separate bag status field.
- [ ] Implement service operations transactionally; resolve all supplied IDs inside the authorized household, validate full move/change before writes, lock bag/trip/entry rows as needed, increment versions on entry edits, and convert unique races into a stable validation/conflict error.
- [ ] Add bag readiness that reports total entries, packed entries, packed quantity units and packed confirmed/estimated/total grams using live GearItem facts.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_bag_packing.py -q` and `/root/campkit/.venv/bin/python manage.py makemigrations --check --dry-run`.
- [ ] Independently review migration reversibility, row-lock/order behavior, service household scoping and version increments before proceeding.

## Task 2: Web screens and protected inventory deletion

**Files:** Backend `apps/trips/forms.py`, `views.py`, `urls.py`, trip templates; `apps/inventory/views.py`; bag/UI/inventory tests.

**Consumes:** Task 1 services only; forms/views must never directly mutate model rows.

- [ ] Write failing view/form tests for list/detail/create/rename/link/unlink, item add/edit quantity/pack/unpack/remove/move, bag delete, empty household/bag, no gear, validation redisplay, duplicate destination error, foreign IDs, and read-only terminal-trip UI.
- [ ] Add `Client(enforce_csrf_checks=True)` POST tests for each representative mutation and GET/POST method restrictions.
- [ ] Write failing inventory test where bag-only GearItem reference blocks delete: GearItem and BagItem remain; audit count unchanged; UI returns friendly message and never 500. Cover existing trip reference and combined references for regression.
- [ ] Run focused tests and verify failures before implementation.
- [ ] Add server-rendered screens with CSRF-protected POST forms, keyboard-operable controls, explicit confirmation, empty/read-only states and no-JS core flow. Catch `ProtectedError` at UI boundary without weakening PROTECT.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_bag_packing.py tests/inventory/test_gear.py tests/ui/test_dashboard_views.py tests/ui/test_accessibility_smoke.py -q`.
- [ ] Capture current-build web screens at 1440×900 and 390×844 for independent QA; inspect overflow/keyboard focus locally, but do not self-approve visual QA.

## Task 3: Additive mobile backend contract

**Files:** Mobile backend `apps/mobile_api/urls.py`, `views.py`, `serializers.py`, `services.py`, `models.py`, migration if needed; `tests/mobile_api/test_bag_*.py`.

**Consumes:** Task 1 shared bag services and `BagItem.version`.

- [ ] Write failing API tests for bearer-token list/detail/add/edit/remove/move and bag packed sync; test active membership scoping and indistinguishable foreign-vs-absent IDs for household/bag/trip/entry/gear.
- [ ] Write CSRF regression tests with `Client(enforce_csrf_checks=True)`: valid bearer-token writes succeed without CSRF token; missing/invalid token is rejected; ordinary session cookies alone cannot authorize native write.
- [ ] Write snapshot serializer tests for exact mobile contract: bag identity/name/trip/status/read-only, entry ID/GearItem identity/name/category/quantity/packed/version/weight/verification status; verify no cross-household rows or unnecessary fields.
- [ ] Write T4/T5-style sync tests for exact replay response, UUID reused with changed request, operation in progress, stale `baseVersion`, current version/packed conflict details, terminal trip rejection, duplicate operation concurrency, successful version increment, and no mutation on error.
- [ ] Run `/root/campkit/.worktrees/campkit-mobile-backend/.venv/bin/python -m pytest tests/mobile_api/test_bag_snapshots.py tests/mobile_api/test_bag_mutations.py tests/mobile_api/test_bag_packing_sync.py -q` (use repo’s actual venv/runner if different and record it); confirm intended red failures.
- [ ] Add additive `/api/mobile/v1/households/{household_id}/bags/...` routes and serializers. Use `@csrf_exempt` only on bearer-auth write views, apply `@authenticate_mobile`, resolve member’s active household before object lookups, and call shared services.
- [ ] Persist idempotency receipt keyed by actor + `clientOperationId`, canonical request hash binds household/bag/entry/packed/baseVersion, and stored acknowledgement; preserve existing trip `PackingOperation` behavior and migration compatibility.
- [ ] Run focused API tests and existing `tests/mobile_api/` suite. Run backend full suite `/root/campkit/.worktrees/campkit-mobile-backend/.venv/bin/python -m pytest -q` if venv exists; report exact real command/count.

## Task 4: Strict encrypted mobile snapshots and packed-state sync

**Files:** Mobile client `src/api/http.ts`, `src/trips/trips-service.ts`, `src/storage/database.ts`, new `src/storage/bags-repository.ts`, `src/storage/operations-repository.ts`, `src/sync/operation-types.ts`, `src/sync/sync-engine.ts`, relevant Jest tests.

**Consumes:** Task 3 endpoints; reuses `AccountVault`, repositories, `clientOperationId` and `SyncEngine` architecture.

- [ ] Write failing parser tests for malformed response root, wrong household/bag identity, malformed UUID/IDs, invalid status, blank/overlong text, non-positive quantity, non-boolean packed, unsafe/nonpositive version, negative weight, invalid verification status, duplicate row/GearItem IDs, excessive array size, and missing required critical fields. Assert invalid refresh leaves existing good snapshot unchanged.
- [ ] Write failing repository tests for atomic snapshot replace, member/household isolation, packed-state persistence, version update, sign-out/account clear, and separate bag/trip snapshots.
- [ ] Write failing sync tests for offline queue, UUID `clientOperationId` stability across retries, exact version+packed ack, bounded retry, auth pause, version conflict current-state handling, duplicate/idempotent response and account/household mismatch pause.
- [ ] Run `/root/campkit-mobile/.worktrees/campkit-mobile-client/npm test -- --runInBand --runTestsByPath <new bag test paths>`; confirm intended failures.
- [ ] Implement strict schema parsing before atomic encrypted repository save. Preserve all existing fields needed for current screens and reject malformed contract without partially replacing the snapshot.
- [ ] Extend `PendingOperation` compatibly with a discriminant or bag identifiers; existing trip operations and stored database rows must continue to parse. Packed bag toggles enqueue desired state immediately, update optimistic local packed state, and use same bounded retry/conflict lifecycle.
- [ ] Run focused Jest tests, then `/root/campkit-mobile/.worktrees/campkit-mobile-client/npm test -- --runInBand` and `npm run typecheck`.

## Task 5: Native bag screens and online structure operations

**Files:** Mobile client `app/` bag routes/screens, `src/components/PackingRow.tsx`, `src/trips/trips-service.ts`, UI tests.

**Consumes:** Task 3 API, Task 4 repositories/service/sync engine.

- [ ] Write failing component/screen tests for bag list/detail, empty/loading/error states, linked-trip read-only presentation, accessibility labels/state, packed/unpacked, quantity, live gear/weight badges, and structural action disabled/error state offline.
- [ ] Write failing service/screen tests for online create/rename/delete, add/edit/remove, move, duplicate destination, completed/cancelled status and server/API errors; assert structural changes never enqueue offline operations.
- [ ] Run focused Jest tests and confirm expected red behavior.
- [ ] Implement bag list/detail through existing Expo Router conventions. Reuse `PackingRow` affordances where appropriate. Add create/edit/add/remove/delete/move controls for online use; offline packed toggles use durable queue, structural writes show an explicit reconnect message. Read-only status is presentational only; backend service is authoritative.
- [ ] Run all Jest tests and TypeScript typecheck. Keep existing trip packing/operation behavior green.
- [ ] Build/run the app on the authorized Android synthetic test device; document its identity/API level, app build, backend revision, and fixture, and attach evidence. If the sandbox TLS/OAuth blocker prevents a real authenticated flow, do not fake acceptance; record the precise blocker and keep native gate incomplete.

## Task 6: Integration, invariant/docs update, independent-QA handoff, and ship gates

**Files:** canonical invariant doc in `/root/lab-docs`; `README.md`, `deploy/README.md` only after verification; current-build artifacts only when captured.

- [ ] Update the canonical **Classification invariants** section with bag positive quantity, unique association, household-bound references, independent packed state, live GearItem fact/provenance, protected deletion, standalone/trip lifecycle, and versioned mobile sync; keep prose aligned with failing-first tests.
- [ ] Run backend checks from `/root/campkit`: `/root/campkit/.venv/bin/python manage.py check`, `/root/campkit/.venv/bin/python manage.py makemigrations --check --dry-run`, and full suite `/root/campkit/.venv/bin/python -m pytest -q`. Record exact commands and real counts.
- [ ] Run mobile backend focused and full suite and client `/root/campkit-mobile/.worktrees/campkit-mobile-client/npm test -- --runInBand` plus `npm run typecheck`; record real outputs/counts separately.
- [ ] Have independent web QA exercise the complete journey and inspect 1440×900/390×844 current-build screenshots, keyboard, empty/errors/read-only states.
- [ ] Have independent mobile QA audit API contract and tests, run real Android authenticated journey, offline packed queue/reconnect sync/conflict, move and online structural actions; Jest is not a substitute. Verify iOS only if available and authorized; report exact blocker otherwise.
- [ ] Preserve unrelated dirty/untracked content in all three repos; recheck status and exact changed paths at handoff. No GitHub Actions, no staging/commit/push/publish/deploy on this design card.
- [ ] Before migration-bearing deployment, verify current CampKit backup and rollback point; deploy only with separate authorization after independent QA; synthetic-only live verification; cleanup read-back; README/screenshot reconciliation containing only verified claims.

## Self-review

- Spec coverage: models/migrations/services (Task 1); web and protected delete (Task 2); authenticated API, CSRF exemption, idempotency/versioning (Task 3); strict encrypted snapshots and sync (Task 4); native screens and parity (Task 5); invariants, independent QA, tests and release gates (Task 6).
- Required rule/test table maps every specified policy to named backend/API/client tests; test writers must confirm each test fails for the intended missing rule before implementation.
- Mobile structural edits are online-only for a concrete reason (uniqueness, lifecycle, atomic move freshness); no platform slice is deferred by preference. Native execution remains blocked only by existing sandbox TLS/OAuth/host capacity gate until separately cleared.
- Existing graph is design `t_af1390fc` → backend + web + mobile API implementation `t_4588100a` → backend/API QA `t_fb045248` → mobile client implementation `t_74c10724` → independent mobile QA `t_18a85ba7`. Preserve those dependency edges. The mobile-client implementation starts only after backend/API QA freezes the contract; native QA follows client implementation. The backend/API QA does not self-approve native UI.
- Keep cross-worktree integration linear and explicit: the mobile-backend worktree must contain the exact reviewed Bag/BagItem model/service interfaces from `/root/campkit` before API integration; record the source commit/patch and verify no parallel divergent implementation. Keep client on the separately gated mobile card.
- No deployment or external publication is authorized by this plan.
