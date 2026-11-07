# Reusable Gear Kits and Trip Seeding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let household members manage reusable gear kits and safely seed a planned/confirmed trip from a saved kit or completed trip without mutating shared gear or historical packing records.

**Architecture:** Add household-owned `GearKit`/`GearKitItem` models and transactional operations in `apps.trips`; keep UI views thin and call those services. Existing inventory remains the canonical gear data. The work is limited to server-rendered CampKit UI and domain services; no REST/MCP or provider changes.

**Tech Stack:** Existing Django 5.2 app, Django templates/forms, PostgreSQL deployment, pytest/pytest-django, existing Docker deployment.

**Spec:** `docs/superpowers/specs/2026-11-06-reusable-gear-kits-design.md`

## Global Constraints

- Test every product rule failing-first; run `python -m pytest -q` from `/root/campkit` with its venv active and report the real count.
- Enforce household authorization in domain services, not only in views; foreign IDs must not leak records.
- Never mutate `GearItem` quantity, owner, availability, weight, provenance, confidence, verification status, or confirmation attribution during kit/seed operations.
- `TripGear.packed` resets to `False` for each newly seeded row; duplicate target rows retain their quantity and packed value.
- Completed and cancelled trips preserve packing history; reject all packing mutations at service level.
- `GearKitItem.gear_item` is protected; do not silently cascade-delete kit or trip associations.
- Do not add dependencies, REST/MCP contracts, provider calls, public sharing, GitHub Actions, or unrelated redesigns.
- Preserve current untracked files and user changes. Do not push to the public GitHub remote or publish release metadata without separate authorization.
- Private CampKit deployment is in scope after tests and independent QA; follow `/root/lab-docs/runbooks/campkit-deploy-2026-11-02.md`, verify a backup and rollback path, and use only isolated synthetic data for live acceptance.

## Execution workflow

- At implementation kickoff, inspect the active `system-improvements` board and reuse any canonical CampKit parent task; create only missing task records and never duplicate the completed competitor/QA research tasks.
- Execute Tasks 1–4 serially because each consumes prior interfaces. Use one fresh implementer and a fresh independent reviewer per task, then a whole-branch reviewer before QA/deployment. Assign only profiles verified active at kickoff.
- The controller owns CodeGraph queries before/after each implementation task and includes blast-radius findings in handoffs. A review pass and tests are required before each task is committed/closed.

## Review Focus

- Foreign household kit/trip/gear IDs must reveal no records and make no writes; test each lookup/mutation boundary.
- A repeated seed must preserve an existing target row’s quantity and packed flag; test duplicate and mixed duplicate/new submissions.
- A source row or gear item removed/changed between display and submit must fail atomically, with no partial target rows.
- Completed/cancelled trips must reject add, seed, remove, and packed-state mutations through the service, not merely hide controls.
- Gear deletion protected by a trip or kit must not leave a partial audit record or return a 500; test trip-only, kit-only, and both-reference cases.

---

## File Map

- Modify `apps/trips/models.py` and create `apps/trips/migrations/0002_gearkit.py` (or the next migration number if the live tree has advanced): household-scoped kit and item records with positive quantities enforced in validation and the database.
- Modify `apps/trips/services.py`: authorization, kit lifecycle, snapshot-from-trip, seeding, remove, and trip-status rules.
- Create `apps/trips/forms.py`; modify `apps/trips/views.py`, `apps/trips/urls.py`, `apps/trips/templates/trips/trip_detail.html`, `apps/trips/templates/trips/trip_list.html`; create `apps/trips/templates/trips/gear_kit_list.html`, `gear_kit_form.html`, and `trip_gear_seed.html` as the existing layout patterns warrant.
- Modify `apps/inventory/views.py` only for a friendly protected-delete result; keep `delete_gear_item` and inventory rules in `apps/inventory/services.py`.
- Modify `tests/trips/test_trip_planning.py`, `tests/inventory/test_gear.py`, `tests/ui/test_dashboard_views.py`, `tests/ui/test_accessibility_smoke.py`; add focused test files only if the existing files become unwieldy.
- Update the canonical invariant section in `/root/lab-docs/docs/superpowers/specs/2026-11-01-campkit-design.md` for kit-reference protection and completed/cancelled trip history; inspect and preserve its existing working tree state.
- Reconcile verified README/deploy README statements with the canonical runbook after acceptance; do not claim backup recovery or flows that were not exercised.

## Interfaces

- `list_gear_kits(*, actor, household) -> QuerySet[GearKit]` returns only the authorized household’s kits.
- `create_gear_kit_from_trip(*, actor, trip_id, name) -> GearKit` snapshots a non-empty trip’s gear associations and quantities.
- `update_gear_kit(*, actor, kit_id, name, items: list[tuple[UUID, int]]) -> GearKit` atomically renames and replaces kit membership/quantities after validating all IDs and positive quantities. The UI may preserve an unchanged name; names are trimmed, max 160 chars, and unique case-insensitively per household using a database-enforced portable constraint.
- `delete_gear_kit(*, actor, kit_id) -> None` deletes only the kit and its membership rows.
- `SeedResult(added: int, skipped: int)` reports the outcome of `seed_trip_gear(*, actor, target_trip_id, source_kind, source_id, selections: list[tuple[UUID, int]]) -> SeedResult`, where `source_kind` is a closed `kit`/`completed_trip` choice.
- `remove_trip_gear(*, actor, trip_id, entry_id) -> None` removes only the target trip association.
- Existing `add_trip_gear` and `set_trip_gear_packed` reject mutations when trip status is completed/cancelled.

### Task 1: Models, migration, and kit lifecycle services

**Files:** `apps/trips/models.py`, `apps/trips/services.py`, `apps/trips/migrations/0002_gearkit.py`, `tests/trips/test_trip_planning.py`.

**Interfaces:** Produces `GearKit`, `GearKitItem`, `list_gear_kits`, `create_gear_kit_from_trip`, `update_gear_kit`, and `delete_gear_kit` as defined above.

- [ ] Add failing model/service tests for household-scoped case-insensitive unique trimmed names; positive item quantity; unique `(kit, gear_item)`; cross-household links rejected; non-empty snapshot; kit rename/edit/delete; and source trip/gear rows unchanged.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_trip_planning.py -q`; confirm the new tests fail for the intended missing behavior.
- [ ] Add `GearKit` with household, creator, name, timestamps and `GearKitItem` with kit, protected `GearItem` FK, and positive quantity. Validate both rows belong to the same household. Add a portable case-insensitive per-household unique constraint (for example `UniqueConstraint(Lower("name"), "household", ...)`) and migration.
- [ ] Implement the four kit lifecycle services with `transaction.atomic`, membership checks, household-filtered lookups, validation of the full replacement payload before writes, and no direct model mutations in views.
- [ ] Run the focused trip tests and migration checks: `/root/campkit/.venv/bin/python -m pytest tests/trips/test_trip_planning.py -q` and `/root/campkit/.venv/bin/python manage.py makemigrations --check --dry-run`.
- [ ] Have a fresh independent reviewer check model constraints, household isolation, migration reversibility, and service invariants; fix and re-review findings.
- [ ] Commit only the task’s model, service, migration, and tests as `feat: add household gear kits`.

### Task 2: Trip seeding, association removal, and immutable trip history

**Files:** `apps/trips/services.py`, `apps/trips/models.py` only if needed for validation, `tests/trips/test_trip_planning.py`.

**Interfaces:** Consumes kit services from Task 1; produces `SeedResult`, `seed_trip_gear`, and `remove_trip_gear`; adds status guards to existing add/packed operations.

- [ ] Add failing service tests for seeding selected kit rows and selected completed-trip rows; quantity overrides; `packed=False`; added/skipped counts; duplicate state preserved; repeated submission idempotence; association-only removal; and no changes to source trip, kit, or shared `GearItem`/provenance.
- [ ] Add failing tests for invalid/zero/negative/out-of-range quantity, malformed and foreign IDs, non-completed source trips, empty selection, stale source rows, and atomic rollback with no partial rows.
- [ ] Add failing tests proving completed/cancelled targets reject seed, remove, add, and packed-state changes; planned/confirmed targets allow them.
- [ ] Run focused trip tests and verify the new cases fail for the intended reasons.
- [ ] Implement `seed_trip_gear` to authorize and resolve all source/target/gear records within the household, validate the complete selection before writes, create target rows with `packed=False`, skip existing target gear without changing it, and return exact counts. Implement `remove_trip_gear`; add service-level status checks to `add_trip_gear` and `set_trip_gear_packed`.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_trip_planning.py -q`; confirm all service tests pass.
- [ ] Update only the canonical CampKit classification/business invariant section in `/root/lab-docs/docs/superpowers/specs/2026-11-01-campkit-design.md` to record positive kit quantities, protected gear references, and completed/cancelled packing history; preserve unrelated changes and commit only that file in its own repository.
- [ ] Have a fresh independent reviewer check the isolation, transaction/duplicate behavior, status guards, and invariant update; fix and re-review findings.
- [ ] Commit as `feat: seed trip packing from kits and history`.

### Task 3: Kit management UI and protected gear deletion feedback

**Files:** `apps/trips/forms.py`, `apps/trips/views.py`, `apps/trips/urls.py`, kit templates, trip list/detail templates as needed, `apps/inventory/views.py`, `tests/trips/test_trip_planning.py`, `tests/inventory/test_gear.py`, `tests/ui/test_dashboard_views.py`.

**Interfaces:** Consumes Task 1 services. Provides signed-in household kit list, rename/edit/delete, save-current-trip-as-kit, and user-facing protection when a referenced gear item is deleted.

- [ ] Add failing view/form tests for household kit listing isolation, save from a non-empty trip, empty-trip validation, rename and item edit, kit deletion, CSRF-safe POST-only delete, invalid quantity preservation, duplicate-name feedback, and no cross-household disclosure.
- [ ] Add failing inventory view test: deleting gear referenced by a trip or kit leaves it and its associations intact and returns a clear message instead of a 500. Verify audit writes roll back on `ProtectedError`.
- [ ] Run focused trip, inventory, and UI tests and confirm failures are due to missing views/feedback.
- [ ] Implement server-rendered forms and views that call domain services only. Use current trip navigation/style patterns; make deletion confirmation explicit. Catch `ProtectedError` at the UI boundary and return a useful message; do not bypass the service or loosen FK protection.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_trip_planning.py tests/inventory/test_gear.py tests/ui/test_dashboard_views.py -q`.
- [ ] Have a fresh independent reviewer check kit management, form/view service boundaries, CSRF-safe deletion, and protected-gear feedback; fix and re-review findings.
- [ ] Commit the scoped UI and protected-delete changes as `feat: manage saved gear kits`.

### Task 4: Seed/remove trip UI and responsive/accessibility acceptance

**Files:** `apps/trips/forms.py`, `apps/trips/views.py`, `apps/trips/urls.py`, `trip_gear_seed.html`, `trip_detail.html`, `tests/trips/test_trip_planning.py`, `tests/ui/test_dashboard_views.py`, `tests/ui/test_accessibility_smoke.py`.

**Interfaces:** Consumes `SeedResult`, `seed_trip_gear`, and `remove_trip_gear` from Task 2; connects a source-selection form to those services.

- [ ] Add failing view tests for saved-kit/completed-trip source choice, selected items and editable quantities, success counts, duplicate skip feedback, remove confirmation, read-only completed/cancelled display, and manual add/packed controls blocked on those statuses.
- [ ] Add UI tests for labeled source controls, keyboard focus/order, quantity field labels, actionable empty-source state, validation redisplay, and no horizontal overflow at responsive widths where existing browser tooling supports it.
- [ ] Run focused trip/UI tests and confirm the new cases fail before implementation.
- [ ] Implement source selection and selected-row submission as ordinary Django forms usable without JavaScript. Add **Remove from this trip** only for planned/confirmed trips; show new entries as not packed. On completed/cancelled trips, remove mutation controls and rely on service rejection as the backstop. Preserve existing visual hierarchy and estimated/confirmed labels.
- [ ] Run `/root/campkit/.venv/bin/python -m pytest tests/trips/test_trip_planning.py tests/ui/test_dashboard_views.py tests/ui/test_accessibility_smoke.py -q`.
- [ ] Launch the local Django app against a disposable local database and synthetic household (never production data) using `/root/campkit/.venv/bin/python manage.py runserver 127.0.0.1:8000`; verify the process is serving the current feature branch. Capture and inspect the real UI at 1440×900 and 390×844. If the browser/screenshot path is unavailable, report that concrete blocker and do not substitute test-client output or prior README screenshots.
- [ ] Have a fresh independent reviewer check spec compliance, accessibility, status-specific controls, and responsive behavior; fix and re-review findings.
- [ ] Commit as `feat: seed and manage trip packing lists`.

### Task 5: Whole-suite verification, independent QA, documentation, and private deployment

**Files:** `README.md`, `deploy/README.md`, verified screenshots under `docs/screenshots/` only if produced by the current implementation; CampKit service only after gates pass.

**Interfaces:** Uses all prior feature routes/services; no public API contract changes.

- [ ] Have a fresh whole-branch code reviewer check spec compliance, security/household boundaries, migration safety, and regressions after Task 4; fix and re-review every finding before deployment.
- [ ] Have an independent QA reviewer launch the local app against a disposable database and synthetic household (never production data), then exercise kit save/edit/delete, kit and completed-trip seeding, quantity changes, duplicate handling, pack/unpack/remove, empty/error/success states, and keyboard-only operation at 1440×900 and 390×844. Require current-build screenshots and specific defect notes; fix and re-verify each finding.
- [ ] Reconcile README/deploy README statements against the runbook’s synthetic live workflow record. Document only verified steps; do not imply photo-backup restoration is proven by the earlier empty-media rehearsal.
- [ ] Run `/root/campkit/.venv/bin/python manage.py check --deploy`, `/root/campkit/.venv/bin/python manage.py makemigrations --check --dry-run`, then `/root/campkit/.venv/bin/python -m pytest -q`; record exact outputs and counts after all fixes.
- [ ] Commit the CampKit documentation and current-build QA evidence as `docs: document verified gear kit workflow`; inspect both repositories’ `git status --short`, preserve the known pre-existing untracked files, and stage only this feature’s intended files.
- [ ] Before migration-bearing deployment, verify a current CampKit backup and retain a rollback point using the existing deployment runbook. Use a private, controlled transfer/build path; do not push to public GitHub, update the rolling release tag, or publish release metadata.
- [ ] Deploy to the existing private CampKit service only after independent code and UI QA pass. Verify migration completion, container health, login/static assets, feature behavior, and rollback readiness. Exercise live writes only in an isolated synthetic household/test path with verified cleanup; never use real household records for acceptance tests.
- [ ] Read back live service health and the deployed revision/artifact. Report exactly what was deployed, what was verified, and any evidence limitation. Leave the feature undeployed if backup, isolation, or rollback cannot be proven.

## Self-review

- Spec coverage: models and kit lifecycle (Task 1), safe seeding/removal and history rules (Task 2), manage/edit/delete and protected references (Task 3), responsive forms/empty/errors/keyboard states (Task 4), independent visual QA, documentation, backup, and private deployment (Task 5).
- Every Review Focus input has tests in the task that owns the relevant service/view.
- All view mutations call domain services; API/MCP contracts are unchanged.
- The plan preserves the existing dirty/untracked repository state and names no public publication action.
- Execution workflow follows the existing CampKit plan: serial implementation tasks, one fresh implementer and an independent reviewer per task, plus a whole-branch review before deployment; controller owns CodeGraph exploration and records impact findings in handoffs.
