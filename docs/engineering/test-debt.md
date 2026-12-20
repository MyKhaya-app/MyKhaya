# Known test debt

## Resolved Ruff and mypy gate debt

The merged DEV quality gate previously stopped at Ruff formatting, with 27
files requiring the repository's pinned formatter. Those files are now
formatted without changing the Ruff configuration.

The same Docker toolchain and `mypy mykhaya` command previously reported 24
baseline errors on clean DEV HEAD. They were resolved with narrow annotations,
explicit `None` narrowing and typed SQLAlchemy result handling. The current
result is `Success: no issues found in 176 source files`.

Ruff lint, Ruff format validation and mypy are therefore no longer outstanding
test debt. The remaining items below are independent pre-existing test and
fixture issues.

## API tests that cannot be rerun against the same database

Several API tests use fixed identifiers, so they pass on a fresh test stack
(how `infrastructure/scripts/run-tests.sh` and CI always run) but fail if rerun
against the same database and Redis. Reproduced 2026-11-08 on the release
candidate:

- `test_mobile_auth.py`: the passkey tests register the fixed credential id
  `AQI` ("That passkey is already registered"). Affected:
  `test_family_passkey_registers_logs_in_revokes_individually_and_keeps_password_fallback`,
  `test_registration_records_the_browser_reported_authenticator_attachment`,
  `test_registration_leaves_attachment_null_when_the_browser_does_not_report_it`
  and `test_passkey_login_honours_required_browser_mfa_policy`.
- `test_native_external_auth.py::test_native_link_is_explicit_and_single_use`:
  the fixed provider subject `native-link-subject`.

Fix by generating these identifiers per test, following the
[deterministic tests](testing-standards.md#deterministic-tests) rule already
applied to `test_concurrent_native_claims_leave_one_provider_owner`.

## PCC metadata fixtures

The API test `test_apple_review_fixture.py::test_managed_demo_service_has_scoped_security_guards`
fails at the Phase 3.6 baseline SHA `002ac3ddae369b3b04413e446cd26e9fbc8ae7b9` and
on the analytics worktree. It expects the string `Refusing to adopt an existing
customer account`, which is absent from the existing managed-demo service.

Representative PCC web tests for `control-centre/users/[id]` and
`control-centre/homes/[id]` likewise reproduce at baseline and current branch
with `TypeError: Cannot read properties of undefined (reading 'configured')`.

These are pre-existing fixture/test-contract failures, not analytics regressions.
They do not block the analytics Phase 4 work, but should be remediated before
claiming the full repository suite is green.

## Unexplained, unreproduced observations (recorded 2026-12-01)

These have not been resolved. Later runs passing does not explain them.
Investigate only if they recur or can be tied to a cause.

- **Web suite: first-run test-file load failures.** One full
  `pnpm --filter @mykhaya/web test` run reported four files failing to load
  at file level (`components/app-shell.test.tsx`,
  `app/help-support/page.test.tsx`,
  `app/control-centre/communications/page.test.tsx`,
  `app/driveway/report/vehicle-report.test.tsx`), with no error captured.
  All four passed on their own, and in two immediate full re-runs (238/238
  files). None of the four exercises Seasonal Themes code directly.
  Seen again on 2026-12-16 with `app/help-support/contact-support/page.test.tsx`,
  while Docker was shutting down on the same machine. Again no error was kept,
  and the next three full runs passed.
- **Responsive audit: parallel sign-in.** With `--jobs=4` against a
  disposable e2e stack, two of four audit workers reported "Sign-in did not
  reach /home", although all four `POST /auth/login` calls returned 200. An
  immediate re-run with the same settings authenticated on all workers.
  **Explained on 2026-12-16**, with two causes. Sometimes a worker pressed Sign
  in before the page was interactive, so no request was sent. Sometimes the API
  answered 429, because it limits sign-ins and other tests had just used the
  limit up. The audit now waits for the page, and waits and tries again when
  refused. The limit is unchanged.

## Responsive defects (register, recorded 2026-12-16)

Found by the signed-in responsive audit, its screenshots and the browser tests.
Each one is in the released baseline `8d1bdd9a`, run with the same audit script,
stack and synthetic data as the responsive sheet rollout, which caused none of
them. The baseline's 17 audit failures come from **four** causes, RD-01 to RD-04;
the others were found by eye or by another test.

This replaces the list recorded on 2026-12-15. Its 77 states that could not be
prepared and 61 that were not tested were faults in the audit, which looked for
a retired Add button and matched two Edit buttons. They are repaired: all 1,408
states are now inspected.

**Recording a defect accepts nothing.** Each stays open, and stays a failure in
the audit, until it is fixed. Do not suppress one, and do not add it to the
inspector's exceptions.

Severity: **medium**, something is hard to read or use for some people; **low**,
it looks wrong but works. Priority: **P1**, now; **P2**, next time the module is
worked on; **P3**, when convenient.

| ID | Where | Viewports | Audit failures | Severity | Priority | Status |
|---|---|---|---|---|---|---|
| RD-01 | Register, password field | All 11 | 11 | Low (audit fault, nothing visible) | P3 | Open |
| RD-02 | Calendar toolbar | 320x568 | 3 (the page, Month, Schedule) | Medium | P2 | Open |
| RD-03 | Members | 320x568 | 2 (the page, invite validation) | Medium | P2 | Open |
| RD-04 | Notifications tray, Close | Duo inner 900x740 | 1 | Medium | P1 | **Fixed**, 2026-12-16. Device check outstanding |
| RD-05 | Budget settings, currency picker | All | None: found by eye | Low | P3 | Open |
| RD-06 | Budget, planned item details | All | None: found by eye | Low | P3 | Open |
| RD-07 | Home, family avatars | 320px | None: `mobile-viewport-and-invitations.spec.ts` | Medium | P2 | Open |
| RD-08 | Notifications tray and Around the house | Phone in landscape, browser only | None: found by eye | Medium | P2 | Open |
| RD-09 | Calendar toolbar and the floating Add button | Phone in landscape, browser only | None: found by eye | Low | P3 | Open |

- **RD-01, password button over its field.**
  - What: the audit reports that the show/hide button overlaps
    `#register-password`. The button is inside the field by design, is marked
    `data-input-adornment`, and the field keeps 52px clear for it. It controls
    both password fields, so its `aria-controls` lists two ids, and the audit
    reads the list as one id.
  - Impact: none for people. Eleven false failures hide real ones, and the
    button's own checks do not run.
  - Fix: in `scripts/layout-inspector.mjs`, accept a list of ids and check the
    input the button is drawn in. Add a self-test. Do not change the page.
- **RD-02, long name widens the Calendar toolbar.**
  - What: the member picker is as wide as the Home's longest name. A
    31-character name pushes Calendars and the picker past the edge at 320px;
    about 49 characters does the same at 375px.
  - Impact: the page scrolls sideways, and Calendars and Add can be partly off
    the screen.
  - Fix: limit the picker to the row's width and shorten the shown name. The
    names in the list stay whole.
- **RD-03, long names on Members.**
  - What: at 320px the name, the relationship and the note under it run past
    their card.
  - Impact: part of the text is cut off.
  - Fix: let the text wrap, as `.member-row-name` now does.
- **RD-04, tray under the status column.**
  - What: from 768px wide, the tray's own rule replaced the safe-area padding
    every sheet has. Its Close button fell inside the Duo's status column, and
    the tray ran into the sensor area of an iPhone in landscape.
  - Impact: Close could be covered. Tapping outside, Escape and Android's back
    button still worked.
  - Fixed: the tray keeps out of both side safe areas. Nothing moved where there
    is no inset. Tested in `e2e/sheet-sizes.spec.ts` and
    `styles-form-layout.test.ts`. The status column is simulated, so the
    [device checklist](native-ui-acceptance.md#sheets-and-forms) has a step for it.
- **RD-05, currency buttons touch.**
  - What: the choices are four buttons with no space between them, unlike the
    app's other pickers. "Month starts on" and "Default view" use the same list.
  - Impact: easy to press the wrong one. The choice can be changed back.
  - Fix: use the shared picker rows (`.budget-picker-row`).
- **RD-06, Notes label runs into its text.**
  - What: with a long note, the "Notes" label touches the first word.
  - Impact: untidy; the text can be read.
  - Fix: add a gap to `.budget-item-detail-row` and keep the label from
    shrinking.
- **RD-07, family avatars wider than the phone.**
  - What: with eight people in the Home, the row of avatars makes Home 439px
    wide on a 320px screen.
  - Impact: Home scrolls sideways for large families on small phones.
  - Fix: let the row wrap, or scroll inside itself.
- **RD-08, Around the house covers the tray.**
  - What: at 852x393 in a browser, the fixed Around the house panel is drawn over
    the lower half of the open notifications tray. The native apps do not show
    that panel.
  - Impact: the first notifications and "Clear notifications" can be hidden. Close
    works.
  - Fix: draw the panel under an open sheet, or hide it on short screens.
- **RD-09, Add covers Tags.**
  - What: at 852x393 in a browser, the floating Add button sits over the Tags
    button in the Calendar toolbar.
  - Impact: Tags is harder to press. Scrolling moves it clear.
  - Fix: keep the button clear of the toolbar on short screens. The native apps
    have a related item in the
    [iOS standards](ios-engineering-standards.md#9-known-open-issues).

## Native layout browser tests are not run in CI (recorded 2026-12-17)

The specs that measure the native and responsive layouts on the real app run
only when someone runs them by hand:

- `native-right-column`: the right-hand column on the Duo, iPad, iPhone,
  Android and desktop;
- `sheet-sizes`, `event-form-layout`: sheet sizes and the wide form layout;
- `location-suggestions-panel`: the Location field above the keyboard.

They mock every API answer and need only a production build, not a stack. CI
runs the unit tests instead. Those read the stylesheet's text: they catch a
changed rule, but not two controls that overlap.

- Impact: a layout regression in a native presentation can pass CI.
- Fix: a CI job that builds `apps/web` and runs these specs in Chromium. This
  changes a CI gate, so it needs Owner approval first.

## Browser tests that do not match the app (recorded 2026-12-16)

CI does not run `apps/web/e2e`. On a disposable stack these fail in the same way
on the released baseline `8d1bdd9a` and on the responsive sheet rollout. They are
out of date, or need an address or data the run did not have; none reports a
fault in the rollout.

| Spec | Reason |
|---|---|
| `calendar-density` (2 tests) | Goes forward to August 2026, which has passed. Breaks the [deterministic tests](testing-standards.md#deterministic-tests) rule |
| `household-calendar`, `onboarding`, `mobile-viewport-and-invitations` (invitation), `child-login` | Look for headings, text or links that have since changed |
| `persistent-login` (1 test) | Expects `/login`. The app now goes to `/login?next=%2Fhome` |
| `control-centre-csp` | Written for the admin address. On the consumer address it meets the consumer policy, which allows inline styles by design (`apps/web/middleware.ts`). Not a security finding |
| `legal-document-layout` (6 tests), `auth-state-flicker` (1 test) | The legal rows, and a plan link on a locked page, never appeared. Not investigated further |

Several specs sign in with a password written in the file, so the synthetic
account must use it. `mobile-header` and `calendar-edit-bottom-sheet` pass with
such an account, on both versions.
