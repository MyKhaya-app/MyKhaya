# Personal app themes

- **Status:** Phases 1 to 6, activation modes (2026-12-07) and seasonal
  themes enablement (2026-12-08) implemented on `dev`. Everything is seeded
  **disabled** in every environment, and the enablement policy starts as
  User controlled.
- **Decision record:** [ADR 0015](adr/0015-personal-app-themes.md)
- **Code:** `apps/api/mykhaya/themes.py`, `GET`/`PUT /api/v1/users/me/appearance`
  in `apps/api/mykhaya/routers/users.py`

## What this is

Classic MyKhaya is the permanent default and fallback. A person may opt in
to seasonal themes and then explicitly choose an eligible seasonal theme, such
as Christmas. A theme is a decorative skin applied through existing asset
slots. It never changes layout, geometry, typography, functional colours,
navigation or behaviour. The visual rules are owned by the frontend phases
and `docs/design/`; this document covers the backend contract.

Themes are **chosen by people, not Homes**: a choice never changes anyone
else's theme, grants nothing and is visible only to that person. Seasonal
themes are a premium personalisation for **Family and Ultimate**. Classic
never needs an entitlement (see [Entitlement](#entitlement)).

## Registry: themes live in code

`mykhaya.themes.THEMES` is the only source of themes:

| Key | Name | Seasonal | Permitted range |
| --- | --- | --- | --- |
| `classic` | Classic MyKhaya | no | always available, never stored |
| `christmas` | Christmas | yes | 1 December inclusive to 1 January exclusive |

Adding a theme is a code, asset and release change. It needs a registry
entry and a migration that widens `ck_platform_themes_key`. Operators
schedule registered themes. They cannot create themes or supply CSS, HTML,
scripts, URLs or artwork, which is consistent with
[ADR 0005](adr/0005-no-user-file-storage.md). Every seasonal theme must
declare a permitted range, and no window can make it available outside that
range.

## Data model

| Table | Owner | Purpose | Home Migration |
| --- | --- | --- | --- |
| `platform_themes` | platform | One row per registered seasonal theme: `enabled` kill switch (seeded false), `selections_reset_at`, (0138) `activation_mode`, `activation_season_starts_on`, `welcome_enabled`, and (0140) `welcome_revision`, `welcome_revision_season_starts_on`, `welcome_reissued_at`, `welcome_reissued_by` | `ENVIRONMENT_LOCAL`, never transferred |
| `platform_theme_windows` | platform | Availability windows for a theme | `ENVIRONMENT_LOCAL`, never transferred |
| `user_theme_preferences` | person | `seasonal_themes_enabled`, `selected_theme`, `selected_at`, `selection_starts_on`, `selection_ends_on`, `selection_home_id` (the Home whose entitlement authorised the choice; `SET NULL` on Home deletion), and (0138) `seasonal_themes_changed_at` | `MIGRATE` with its user, opt-in only (see below) |
| `user_seasonal_theme_states` | person | (0138) Per (person, theme, season): `opted_out_at`, `welcomed_at`. Unique on (`user_id`, `theme_key`, `season_starts_on`), indexed by `user_id`, `ON DELETE CASCADE` | `ENVIRONMENT_LOCAL`, never transferred |
| `user_seasonal_welcome_acknowledgements` | person | (0140) Add-only acknowledgements of reissued welcomes: per (person, theme, season, revision ≥ 1), `acknowledged_at`. Unique on all four, `ON DELETE CASCADE`, indexed by (`theme_key`, `season_starts_on`, `revision`) for PCC's count. Revision 0 stays in `user_seasonal_theme_states.welcomed_at`. See "Reissuing the seasonal welcome" | `ENVIRONMENT_LOCAL`, never transferred |
| `user_seasonal_enablement_grants` | platform action, per person | (0139) `user_id` (unique, `ON DELETE CASCADE`), `action_id` (indexed): the people included in the current one-time seasonal themes enablement action. See "Seasonal themes enablement" | `ENVIRONMENT_LOCAL`, never transferred |
| `platform_settings` row `seasonal_themes_enablement` | platform | The seasonal themes enablement policy and the current action (`mode`, `action_id`, `action_at`, `action_grants`). No row means User controlled | `platform_settings` is never transferred |

If a person has no `user_theme_preferences` row, they get Classic with
seasonal themes off. Reading never creates a row. Database `CHECK`
constraints enforce the window shape for each kind, the theme-key
allow-list, the rule against 29 February boundaries, and the rule that a
selection is complete and only exists while seasonal themes are on.

Migrations `0133_app_themes_feature_key` (enum value) and `0134_app_themes`
(tables and seeds) create all of this and have a full downgrade.

## Availability windows

Windows are **whole local dates, start inclusive, end exclusive**:

| Kind | Fields | Meaning |
| --- | --- | --- |
| `annual` | start/end month and day | Every year, and may wrap the year end (12-01 to 01-01) |
| `single_day` | `start_date` | One specific date |
| `one_off` | `start_date`, `end_date` | One specific run of dates |
| `permanent` | none | Always. Not allowed for a seasonal theme. |

`validate_window` rejects malformed windows, impossible month/days, annual
windows with no length, and any window outside the theme's permitted range.
As defence in depth, the evaluator ignores invalid stored rows and clips every
window to the permitted range, so even a bad row cannot show Christmas
outside December. Where several windows contain a date, their union is used.

The seeded Christmas configuration is one annual window from 12-01 to 01-01,
with the theme disabled.

## Eligibility timezone

Eligibility is judged on the person's **effective timezone**:
`effective_timezone(user.timezone, settings.default_timezone)`. This is the
same resolution notifications, briefings and birthdays use, and it falls back
to UTC for an invalid stored name. The response reports the zone used.

This can differ from the device: the Home date in the header is formatted on
the device, but theme eligibility is always the server's decision in the
person's effective timezone. If someone travels without changing their
profile timezone, their theme still follows their profile timezone. If their
effective timezone changes, the next evaluation follows the new zone
immediately.

Boundary instants are computed with `local_midnight`, which resolves a
skipped or repeated local midnight to the **earlier** instant. A boundary is
therefore never reported later than it really is. Tests check this for every
day of 2026 in several zones whose DST changes happen at midnight.

## Entitlement

Seasonal themes require the plan boolean `seasonal_themes.enabled`, which
follows existing commercial entitlement policy:

| Plan | Value |
| --- | --- |
| Free | false |
| Family | true |
| Ultimate | true |

It is defined in `PLAN_DEFINITIONS` (`mykhaya.entitlements`) and is one key
for every current and future seasonal theme. PCC has no per-theme
subscription rules (Owner decision).

**Operators cannot enable it on Free (decision 1.5).**

- `PLAN_DEFINITIONS` is code. PCC only *displays* it (the subscription
  detail view's entitlement viewer), and there is no write path. PCC theme
  switches and windows also never bypass the entitlement check.
- The only operator route to the entitlement is the existing per-Home
  complimentary Family or Ultimate grant. That is standard commercial policy,
  not a theme-specific bypass.
- The safeguard is a test pinning Free off and Family/Ultimate on
  (`test_the_entitlement_is_family_and_ultimate_only_and_reusable`). Changing
  the policy is a reviewed code change.

**Resolution reuses the existing service only.** The decision is made by
`mykhaya.entitlements.explain_user_entitlement(user, home,
"seasonal_themes.enabled")`, the same `(person, Home)` resolver Family
features use:

- **Who qualifies:**
  - the person's own Home (`personal`);
  - a pre-sponsorship legacy member of a paid Home (`legacy_home_member`);
  - an explicit Family sponsorship from that Home (`home_sponsored`).
- **Plan states:** these all flow from `resolve_effective_plan` unchanged:
  - trials (`trialing`);
  - the `past_due` grace period;
  - a scheduled cancellation, honoured until `current_period_end`;
  - complimentary access, including Founding Beta's lifetime complimentary
    Ultimate (`complimentary_source = founding_beta_lifetime`), until any
    `complimentary_expires_at`.
- **What this does not involve:** no Stripe product or price, no new billing
  dependency, and no client-side decision.

**Multiple Homes.** Existing policy resolves entitlement per `(person, Home)`
and states that "access in one Home does not spill into another" and that
there is no global `is_family_user`. The appearance endpoints therefore take
the client's **active Home** (`home_id`):

Approved behaviour (Owner, Phase 1 review, decision 1.2):

- Seasonal themes are locked unless the person is entitled **in the active
  Home**. Entitlement from one Home never carries into another.
- The choice is personal. It applies in any Home where the person is
  currently entitled.
- Switching to an ineligible or Free Home shows Classic and **never clears**
  the choice.
- Returning to an eligible Home restores it, within its season.
- A selection records the Home that authorised it (`selection_home_id`) only
  to tell a **genuine loss** of entitlement there (which clears the choice)
  from simply viewing another Home.
- Switching Homes never changes a native iOS icon.
- With no `home_id`, or a Home the person does not belong to, the result is
  "not entitled", identical to Free, so nothing is disclosed.

**Managed children.** No new rule. A child membership is created with
`family_sponsorship_decided = false`, so a child is entitled in a paid Home
only after a Home Admin grants it Family sponsorship there.

**Losing the entitlement:**

- Downgrade, cancellation at period end, complimentary expiry and sponsorship
  revocation all resolve through the same service on the next evaluation.
- Classic is restored immediately.
- Turning seasonal themes on and selecting a seasonal theme are refused (403,
  `plan_feature_unavailable`, `entitlement: "seasonal_themes.enabled"`).
- The first evaluation in the selection's authorising Home that finds the
  entitlement gone **clears the selection**. A later upgrade then only
  unlocks themes for explicit selection; it does not reactivate one. The one
  exception is the accepted limitation below.
- Upgrading without a valid current-season choice never activates anything.
- `valid_until` is never later than a known entitlement end (Stripe
  `current_period_end` of a scheduled cancellation, or
  `complimentary_expires_at`; `known_entitlement_end` in
  `mykhaya.entitlements`).
- Immediate, unscheduled changes (cancellation, revocation, downgrade) are
  observed on the next evaluation, within the same `MAX_EVALUATION_TTL`
  (15 minutes) and on resume.

**Accepted limitation (Owner decision 1.3).** If the entitlement lapses and
is regained with no evaluation in the authorising Home in between, the choice
was never cleared, so it applies again **within the same season only**:

- the occurrence bound still ends it on 1 January;
- an ineligible state always shows Classic;
- an ineligible person can never make a new choice.

No billing or sponsorship lifecycle hooks are added to close this. It is
pinned by `test_accepted_limitation_lapse_and_regain_unobserved_within_the_season`.

## Preference state machine

The effective theme is Classic unless **all** of the following hold. (Since
the 2026-12-07 amendment, PCC can also authorise *automatic activation* for
one season, which applies a theme without a stored selection, after the same
gates. See "Activation modes and the seasonal welcome".)

1. The global `app_themes` feature flag is on. If it is off, the endpoints
   return 404.
2. The effective seasonal themes switch is on (since 2026-12-08: the
   person's own decision, or the enablement policy or one-time action; see
   "Seasonal themes enablement"). A stored selection always has the stored
   switch on (`ck_user_theme_selection_requires_seasonal`).
3. `selected_theme` is a registered seasonal theme.
4. That theme's `platform_themes.enabled` is true.
5. A valid window contains today, in the person's effective timezone.
6. Today falls within the occurrence the selection was made in
   (`selection_starts_on` inclusive, `selection_ends_on` exclusive).
7. `selected_at` is later than the theme's `selections_reset_at`, if that is set.
8. The person currently holds `seasonal_themes.enabled` in the active Home.
9. The client has the theme's assets (a client rule: an unknown key renders
   Classic, which is binding on Phase 2).

Transitions (`mykhaya.themes.apply_change`):

| Action | Result |
| --- | --- |
| Turn seasonal themes on without the entitlement | 403 `plan_feature_unavailable` |
| Turn seasonal themes on | On; nothing selected. Christmas is **not** activated. |
| Select a seasonal theme without the entitlement | 403 `plan_feature_unavailable` |
| Turn seasonal themes off | Off **and the selection is cleared**, so turning them back on never revives an old choice. |
| Select `classic` or `null` | Selection cleared; switch unchanged. |
| Select a seasonal theme while the effective switch is off (and not turned on in the same request) | 409 "Turn on seasonal themes…" |
| Select a seasonal theme while the effective switch is on only by the platform default or the one-time action | Stores the switch on with the selection, stamped as the person's own decision, so the choice survives a later policy change. No other effective value is ever stored. |
| Select a seasonal theme that is not available today | 409 "…not available right now." |
| Select an available seasonal theme | Records the theme, `selected_at`, and the current occurrence (Christmas 2026: 2026-12-01 to 2027-01-01). |

Outcomes over time:

- **Selected theme expires** (for example, 1 January local): the effective
  theme is Classic, and `selected_theme` is reported as null. No write is
  needed.
- **Next December:** Christmas is offered again but is **not** reactivated.
  The stored occurrence has ended, so the person must choose it again.
- **Platform kill switch turned off:** the person gets Classic on their next
  evaluation.
- **Kill switch turned back on in the same season:**
  - If `selections_reset_at` is unchanged, a person's explicit choice for
    this season applies again.
  - If `selections_reset_at` was set after their choice, it does not apply,
    and they must choose again.
  - PCC sets `selections_reset_at` whenever it disables a theme (Phase 4),
    so a disabled theme never quietly comes back.
- **Global flag turned off:** the capability disappears (404). Preferences are
  kept but have no effect. When the flag comes back on, rules 1–7 apply
  again unchanged (a pause, not a reset: see "Global pause versus theme
  withdrawal" below).

## API

Both endpoints act only on the signed-in person and take no user identifier.
They work for adults and managed children alike, through cookie (CSRF
required) or native bearer sessions. They return 404 while `app_themes` is
off, and they send `Cache-Control: no-store`.

**`seasonal_themes_enabled` and `seasonal_themes_source` (2026-12-08).**
`seasonal_themes_enabled` is the *effective* switch, never stored by
reading it: the person's own decision; where they never set it, the
enablement policy (and it also reads true while automatic activation is
showing them a seasonal theme, so the app never says "off" over a theme
that is on); or the one-time enablement action over an earlier switch-off.
The additive `seasonal_themes_source` says which: `user`,
`platform_default` or `administrative_enablement`. Older clients ignore it;
the web client reads a missing or unknown value as `user`. The stored
preference is unchanged and stays in `user_theme_preferences`.

`GET /api/v1/users/me/appearance?home_id=<active Home>` returns
`AppearanceResponse`. It may also clear a selection whose entitlement has
lapsed:

```json
{
  "seasonal_themes_enabled": true,
  "seasonal_themes_entitled": true,
  "selected_theme": "christmas",
  "effective_theme": "christmas",
  "themes": [
    {"key": "classic", "name": "Classic MyKhaya", "seasonal": false, "available": true, "available_until": null, "locked": false, "availability_reason": "available", "available_from": null},
    {"key": "christmas", "name": "Christmas", "seasonal": true, "available": true, "available_until": "2027-01-01T00:00:00Z", "locked": false, "availability_reason": "available", "available_from": null}
  ],
  "evaluated_at": "2026-12-10T09:00:00Z",
  "valid_until": "2026-12-10T09:15:00Z",
  "timezone": "Europe/London"
}
```

`PUT /api/v1/users/me/appearance` takes `{"seasonal_themes_enabled"?: bool,
"selected_theme"?: "classic" | "christmas" | null, "home_id"?: uuid}` and
returns the same shape:

- `home_id` is context only and is never a change target.
- Unknown fields, an empty body (or `home_id` alone), unknown keys or a null
  switch return 422.
- A missing entitlement returns 403 with the standard commercial-restriction
  shape.
- Any other refused transition returns 409.
- Rate limit: 30 per minute per client.

A locked seasonal theme is still listed (with `locked: true`), so the
App Themes page can preview it and offer the existing upgrade flow
(Phase 3).

**Availability reasons (Phase 4).** Each option carries the authoritative
`availability_reason`, evaluated in the person's effective timezone
(`mykhaya.themes.availability_reason`). First match wins:

| Reason | Meaning |
| --- | --- |
| `subscription_restricted` | No seasonal-themes entitlement in the active Home. |
| `theme_disabled` | The theme's platform switch is off. |
| `available` | Choosable today (Classic is always `available`). |
| `scheduled` | Not today; a window opens on `available_from`. |
| `outside_window` | Enabled, but no window covers today or any later date. |

`available_from` is the next local date (`YYYY-MM-DD`) the theme becomes
available, or null. It is also given with `subscription_restricted`, but
never for a disabled theme.

Both fields are additive and optional for clients, so older clients ignore
them. Clients must read a missing or unknown reason as "not available right
now". Two states are deliberately not reasons:

- the global `app_themes` switch being off, which is the whole endpoint
  answering 404;
- whether a client build can draw a theme, which only the client knows
  (its theme registry).

The App Themes page uses these instead of guessing from the device's month.

## Caching and propagation

- **No server-side cache.** Each evaluation reads the authoritative rows: two
  tiny platform tables and one row per person, by unique key. A per-process
  cache would let API processes disagree after a kill switch, and invalidating
  one process does not invalidate the others. The read cost is negligible, so
  no Redis, worker, scheduler or polling service is involved.
- **Client validity:** `valid_until = min(next local midnight,
  evaluated_at + 15 minutes)` (`MAX_EVALUATION_TTL`). Availability and
  selection expiry only change at a local midnight, so a client can never
  hold a seasonal theme past a known boundary.
- **Maximum propagation for an emergency disable:**
  - Immediate for the next request.
  - At most 15 minutes for an open, online client that stays in the
    foreground.
  - Clients also re-evaluate on resume and foreground (frontend phases).
  - **Limits (Owner decision 1.6):**
    - An emergency disable cannot reach a disconnected client until it
      reconnects. Until then the client only falls back to Classic once its
      current answer expires, which is at most 15 minutes or the next
      boundary.
    - An emergency disable cannot restore a native iOS icon the person has
      already applied: iOS controls that, and only a user-initiated
      restoration can change it.
- **Client rules** (binding on Phase 2):
  - Measure validity as `valid_until − evaluated_at` from the time of
    receipt, not against the device clock, so clock skew cannot extend it.
  - Show Classic when there is no current evaluation (offline, error, 404,
    expired).
  - Drop all theme state on sign-out or account switch, and discard
    responses from a previous session.
  - Never persist another account's theme state.

## Feature gating

`FeatureKey.app_themes` is a platform-level flag with release state
`internal`, `home_admin_manageable=False` and `home_override_allowed=False`.
It is evaluated with `features.platform_feature_enabled`. This is the
approved exception to per-Home gating, recorded in
[ADR 0015](adr/0015-personal-app-themes.md).

No Home override can be written:

- The Home Admin path returns 404.
- PCC's per-Home path returns 409.

It appears in PCC's existing **Modules & Features** catalogue as the global
switch, classified as a "Platform capability". Per-theme switches and
windows (`platform_themes`, `platform_theme_windows`) are managed in
PCC → Platform → Themes (see below).

## Security and privacy

- **No new trust boundary or exposure.** No new host, port, secret, service
  privilege or dependency.
- **No cross-person access.** The endpoints are self-scoped, and their
  request models forbid extra fields such as `user_id`.
- **Allow-listed keys.** Theme keys are checked against the code registry in
  the API, the database and the evaluator. A stored value can never become
  markup, CSS or a URL.
- **Children.** A managed child may choose a cosmetic theme. This changes no
  capability, permission or parental control.
- **Personal data.** Minimal: a switch (and when it was last set), a theme
  key and dates, plus per-season opt-out and welcome-acknowledgement
  instants (`user_seasonal_theme_states`).
  - User anonymisation (`_apply_user_anonymise`) and child anonymisation
    (`anonymise_child`) delete both, and any seasonal enablement grant,
    through `clear_user_theme_preferences` (anonymisation keeps the user
    row, so the cascade alone would not remove the grant).
  - Account deletion cascades to all three (`ON DELETE CASCADE`).
  - No separate retention period: the rows live exactly as long as the
    account (at most one seasonal row per theme per season).
  - Personal-data export is a designed, not yet implemented, capability
    (see `docs/security/data-subject-rights.md`). When it is built, it must
    include both.
  - Backups are full database dumps, so both are included, and restore's
    revision guard covers 0138 like any other migration.
- **Logging.** Preference changes log only the resulting state, never
  another person's data.

## Home Migration

- `platform_themes` and `platform_theme_windows` are `ENVIRONMENT_LOCAL`:
  DEV's theme switches and schedules never reach PROD.
- `user_theme_preferences` is `MIGRATE` and is listed in
  `PERSONAL_PREFERENCE_TABLES` with `notification_preferences`:
  - A person **matched** to an existing PROD account keeps PROD's own row.
  - A person **created** by the import receives the migrated row.
- The export drops the selection columns (`THEME_SELECTION_COLUMNS`), so
  only the opt-in switch travels. A selection is short-lived, references the
  Home whose entitlement authorised it (possibly not the migrated Home, which
  would otherwise be an unresolvable cross-Home reference), and is re-chosen
  in the target.
- `seasonal_themes_changed_at` travels with the switch, so an explicit
  "off" stays explicit in the target. A package exported before 0138 lacks
  it; the import applies 0138's backfill rule (`_with_switch_provenance`).
- `user_seasonal_theme_states` is `ENVIRONMENT_LOCAL` (0138): opt-outs and
  welcome acknowledgements belong to that environment's own activation
  decisions and are never transferred.
- `user_seasonal_enablement_grants` is `ENVIRONMENT_LOCAL` (0139), and the
  enablement policy lives in `platform_settings`, which is never
  transferred: DEV and PROD policies and actions are independent, and an
  imported person never inherits the target's earlier action (they have no
  grant there). This is why the action records grants rather than relying
  on timestamps: an imported person keeps their source `users.created_at`
  and preference timestamps, which can predate the target's action.
- **A person in several Homes, only one migrated.** Theme state is personal,
  never per Home, and is never duplicated:
  - Their preference row travels only if the import creates them in the
    target. A matched person keeps the target's row, and nothing about
    their other Homes is exported.
  - Their seasonal opt-outs and acknowledgements stay in the source. In the
    target they are treated as not yet decided, so the welcome may be
    offered there once, and an opt-out made in the source does not carry
    over.
- The schema-coverage check (`validate_schema_coverage`) covers all four
  tables.

## Frontend (Phase 2): provider and Classic-only slots

Code is in `apps/web/components/themes/`. Contract types are in
`@mykhaya/shared-types` (`ThemeKey`, `Appearance`, `AppearanceThemeOption`,
`AppearanceUpdate`), and the client methods are `api.appearance(homeId)` and
`api.updateAppearance(body)`.

**Scope.** `AppThemeProvider` is mounted only by `PersistentAppShell`
around the authenticated consumer `AppShell`. It is never mounted on PCC,
marketing, public, auth, MFA, legal, onboarding, `/offline`,
`/service-status` or wishlist-share routes; outside it `useAppTheme()` is
Classic. It renders no element of its own and adds no attribute to the shell.

**Branding slots** (`useThemePresentation()`):

- the `.app-header` decoration (Classic: `HeaderBotanical`);
- the header, Home-hero and desktop-rail mark (`Logo`'s `src`; Classic:
  `/images/mykhaya-logo.png`);
- the More hero decoration (Classic: `HeroFlower`);
- an optional Home hero decoration beside the family avatars (Classic: none;
  added in Phase 5, see "Christmas presentation").

`Logo` defaults to the Classic mark everywhere else.

**Client registry** (`registry.tsx`). This lists only the themes this build
can draw: Classic, and Christmas from Phase 5. Any server theme the build
cannot draw (an earlier build, or a theme added to the server later) renders
Classic. That is the "client supports the required theme assets" condition. Theme CSS must be
`[data-app-theme]`-scoped under `.app-shell` and decorative only;
`apps/web/styles-app-themes-guard.test.ts` enforces this.

**State the provider keeps separate:**

- `seasonalThemesEnabled` (master preference);
- `selectedTheme` (personal choice);
- `entitled` (Family/Ultimate in the active Home);
- `themes` (availability and lock);
- `serverEffectiveTheme`;
- `clientSupported`;
- `effectiveTheme` (what is drawn);
- `nativeIcon` (`"not_managed"` until Phase 6).

**Lifecycle:**

- **Key:** resolution is keyed by `(signed-in user, active Home)`. It waits
  until the active Home is known and shows Classic until then.
- **Session or Home changes:** a sign-out, account switch or Home switch
  clears the state to Classic at once. A late reply for an earlier key is
  discarded, but personal preferences are kept server-side.
- **One request at a time:** in-flight requests are coalesced.
- **Re-resolves on:**
  - a session or Home change;
  - **30 seconds before** an answer's validity ends (validity is
    `valid_until − evaluated_at` on a monotonic clock, capped at 15 minutes),
    so a still-valid theme is replaced without a Classic flash. This is a
    separate timer: the hard expiry never moves, and if the early request has
    not answered by then, the app shows Classic at the boundary. Validities
    too short for an early request (for example a local-midnight boundary)
    simply expire;
  - foreground or resume (browser `visibilitychange`, native
    `appStateChange`), only when the last request is more than 60 seconds
    old or the answer has expired;
  - `online` after a failure;
  - a change in the active Home's already-cached Home access, which
    `HomeAccessProvider` revalidates on every foreground:
    `effective_plan | status | family_access | app_themes enabled`. This
    costs no extra request. It is how an open app discovers App Themes being
    switched on in PCC after an earlier 404, together with resume and
    session or Home changes. A disabled feature is never polled.
- **Never** re-resolves on page navigation or re-render.

**Failures** always render Classic:

- **404** (App Themes off): expected unavailability, not an error, and not
  retried on a timer.
- **401/403:** left to the auth layer; not retried on a timer.
- **Network, server or malformed responses:** retried at 30 seconds,
  doubling to at most 15 minutes. An answer already expired on arrival is
  re-asked no sooner than 30 seconds later. A transient failure of an early
  refresh keeps the still-valid, verified answer until its own hard expiry.
  A 404 or session failure drops to Classic at once, so emergency switch-off
  is not delayed.

Theme resolution never blocks authentication, startup or navigation.

**Contract maintenance.** `apps/api/openapi.json` (`make generate-client`) is
the reference. `packages/shared-types/src/index.ts` is maintained by hand to
match it (despite its "Generated" header; there is no TypeScript generator
in the repository). The Phase 2 appearance types were checked field by field
against the OpenAPI schema.

## Consumer settings (Phase 3)

Both entry points appear only while the shared Home access feature matrix
reports `app_themes` on, which is the existing convention for feature-gated
More rows. With it off, More and Profile are exactly as before, and a direct
visit to `/settings/themes` shows a calm "isn't available yet" message (no
controls, no upgrade prompt). A failure to load Home access or the theme
state is shown separately, as a temporary problem with a retry.

- **More → You → App Themes**: one existing `more-row`, immediately after
  Profile and before Security ("Personalise the look and feel of MyKhaya",
  `Palette` icon, `/settings/themes`). It is never plan-locked: Free can open
  the page and preview.
- **Profile → Seasonal themes**: a card after "Your colour", with the shared
  switch and a link to App Themes.
- **One preference.** `SeasonalThemesPreference`
  (`components/themes/seasonal-themes-preference.tsx`) is the single control
  for the master switch on both screens. It saves through the provider's
  `update()`.
  - Turning it on requires the entitlement.
  - Turning it off is always possible.
  - It never selects a theme.
  - Profile uses the default rendering (label, description and locked
    explanation). App Themes uses `variant="inline"`: the switch alone, with
    a visually hidden label that keeps the accessible name "Use seasonal
    themes", described by the Seasonal themes subtext and, when it is
    locked off, by the shared `SeasonalThemesLocked` explanation the page
    renders under its rows.
- **`/settings/themes`** (design "A · Grouped", 2026-12-09) shows, top to
  bottom:
  - **Showing now**: the preview and name of what is actually drawn, never
    a theme this build cannot draw. The subtitle is "Your standard theme."
    or, for a seasonal theme, "Seasonal, until 31 December. Then back to
    Classic MyKhaya." (the last day comes from the server's
    `available_until` in the person's timezone, never the device date). The
    "saved but not shown in this version", "not included with this Home's
    plan" and automatic-activation messages appear here too.
  - **Standard themes**: the options with `seasonal: false`, in server
    order, as selectable cards in a two-column grid. Each card's `h3` holds
    a `<button aria-pressed>` whose hit area covers the card. A card is
    pressed (2px brand-green border and a check) only when it is what is
    drawn, so Classic is not pressed while a seasonal theme is shown.
    Choosing Classic clears any seasonal selection (`selectedTheme: null`).
    No placeholder or "coming soon" tiles are shown.
  - **Seasonal themes**: one card with the heading, subtext and inline
    switch. Options with `seasonal: true` are listed in server order as
    rows (preview, name, availability, status, then Choose or an "In use"
    badge), with every `themeStatus()` state and the plan link or
    ask-your-Home-Admin wording. When the switch is off, one muted line
    ("Turn on to choose seasonal themes") replaces the rows. Rows are still
    listed when the Home's plan does not include seasonal themes, as
    previews with a lock and "Preview" in place of Choose; the card's single
    `SeasonalThemesLocked` block then gives the explanation and the plan
    link or who to ask. A row carries its own status, plan link or ask line
    only when the Home is entitled but that one option is restricted. Rows
    are also listed whenever a seasonal theme is drawn or saved, and the
    off line and the rows are never shown together. When a
    seasonal theme is drawn, "Show my standard theme instead" makes the
    same call as choosing Classic. A footer says the choice is personal and
    included with Family and Ultimate. If the server lists no seasonal
    themes, there is no filler.
  - the Home Screen icon (iOS), below both groups.

  Previews come from the client registry (Classic: the existing logo;
  Christmas: the approved Christmas logo). A seasonal theme this build
  cannot draw keeps a neutral "Preview coming soon" placeholder. Until a
  separate standard-theme preference exists (see "Future standard themes"),
  Classic is the only standard theme and the fallback after every season.

**State wording** (`components/themes/theme-status.ts`, pure, no raw keys or
codes) distinguishes:

- in use / Classic restored;
- seasonal themes switched off;
- ready to choose;
- out of season (with the server's next date, `scheduled`);
- not available at the moment (`theme_disabled`, `outside_window`, or an
  unknown reason);
- included with Family and Ultimate (locked);
- coming soon to this version (no client assets);
- chosen but not shown yet;
- loading;
- temporarily unavailable.

**Upgrade action.** "View plans" links to the existing Plan & Billing page
(`/settings/billing`). It is offered **only** when the person holds the
existing household `billing.manage` capability (`can_manage_billing` on the
shared, cached billing status). Being an adult is not enough, and while that
is unresolved the link is not shown.

- Anyone without the capability is told to ask their Home Admin about Family
  or Ultimate.
- A managed child is told to ask a parent or Home Admin.

There is no pop-up, no repetition, and no new billing call.

**Entitlement on the page** always comes from the server answer for the
active Home. A managed child's eligibility is the existing sponsorship
policy: a legacy member (decision `NULL`) of a paid Home is entitled, and an
explicitly unsponsored child is locked.

**Saving** (`AppThemeProvider.update`):

- One save at a time. A duplicate returns `busy`, and controls are disabled
  while saving.
- Each save carries the active Home.
- A reply is applied only if the session and Home are unchanged.
- A read that started before a successful save is discarded.
- A failure never changes the shown preference and is explained in plain
  words: not included, can't be chosen right now, couldn't save, or App
  Themes unavailable.
- A 403 commercial refusal or a 409 re-reads the state.
- Changes made from another client reconcile on resume, expiry or the
  15-minute validity.

**Classic restoration.** Choosing Classic under Standard themes is offered
whenever a seasonal choice is saved, even one this build cannot show yet,
and clears it. While a seasonal theme is drawn, "Show my standard theme
instead" does the same. Only during automatic activation does the page say
the theme then stays off for the rest of the season, because only then is
that certain from the client's answer.

**Client asset compatibility.** A seasonal theme whose assets a build does
not register is shown as "Coming soon to this version of MyKhaya" and cannot
be chosen from that client. A choice saved elsewhere is shown as "Chosen.
Coming soon…", and that client keeps drawing Classic. From Phase 5 this
build registers Christmas, so eligible people can choose it during its
window. The "cannot draw" path stays covered by tests that remove Christmas
from a test build's registry.

## Platform Control Centre: Themes (Phase 4)

**PCC → Platform → Themes** (`/themes` on the admin host; API
`/api/v1/platform/themes`, `mykhaya.routers.platform_themes`, rules in
`mykhaya.theme_admin`). It lists the registered themes only (Classic and
Christmas) with:

- name, ID, description, registry version, category;
- platform state, availability today in the reference timezone (with the
  current window's end or the next scheduled date), and the windows;
- the required plan (read-only, from `PLAN_DEFINITIONS`);
- the activation policy (explicit choice only);
- client support for this web build (`isClientSupported`; the PWA and the
  Capacitor shells share it);
- artwork and preview: from Phase 5, Christmas shows its approved logo and
  decorations (`ThemeArtworkPreview`, drawn with the consumer registry's own
  components and PCC stylesheet classes) and states that an app or tab opened
  on an earlier build shows Classic until it reloads;
- the native icon: from Phase 6, for Christmas, iOS only in app builds that include it, applied by each person on their own device. PCC can never change, apply or restore anyone's icon (see "Native iOS Home Screen icon").

The **global switch is not duplicated.** The page reports `app_themes` and
links to Modules & Features, where it is still changed (and where it is now
classified as a "Platform capability", not a "Family module").

**Roles.** Every operator role can read; the response carries `can_manage`.
Only Owner and Administrator can change anything. Every change needs:

- recent authentication (`require_recent_auth`, with the existing
  re-authentication prompt in the UI);
- an audit reason of at least 10 characters and `confirmed: true`
  (`SensitiveActionRequest`).

The routes live under `/platform`, so they inherit the Control Centre
session, CSRF and admin network allowlist. No new public endpoint.

**What operators can change.** Only a registered seasonal theme's switch
and availability windows. There is no create-theme endpoint and no field for
CSS, HTML, scripts, URLs, uploads or artwork; unknown fields return 422.
**Classic is protected server-side:** any change to it returns 409. Unknown
theme keys return 404.

| Change | Endpoint | Audit action |
| --- | --- | --- |
| Enable / disable (emergency kill switch) | `PUT /platform/themes/{key}` `{enabled}` | `app_theme.enabled` / `app_theme.disabled` |
| Add a window | `POST /platform/themes/{key}/windows` | `app_theme.window_created` |
| Change a window | `PUT /platform/themes/{key}/windows/{id}` | `app_theme.window_updated` |
| Delete a window | `DELETE /platform/themes/{key}/windows/{id}` | `app_theme.window_deleted` |
| Set activation (Manual / Invite / Automatic, welcome) | `PUT /platform/themes/{key}/activation` | `app_theme.activation_updated` |
| Reissue the welcome to all eligible users | `POST /platform/themes/{key}/welcome/reissue` `{expected_season_starts_on, expected_revision}` | `app_theme.welcome_reissued` |
| Seasonal themes enablement policy | `PUT /platform/themes/seasonal-enablement` `{mode}` | `app_theme.enablement_policy_updated` |
| Enable for all eligible users | `POST /platform/themes/seasonal-enablement/enable-all` `{expected_eligible}` | `app_theme.enable_all_applied` |

Each audit record has the actor and role, the reason, the request and
session references, previous and new values, and whether selections were
reset (`selections_reset`, `selections_reset_at`). **A refused change
(validation, role, recent authentication, no-op, Classic) changes nothing
and writes no audit record.**

**Distinct controls.** These stay separate and are evaluated in this order
for each person: the global `app_themes` flag (404 when off) → the person's
plan in the active Home → the theme switch → its windows → the person's
opt-in and explicit choice → this client's ability to draw the theme.

**Schedules** (`check_window`):

- Kinds per theme come from the registry. Christmas allows annual, single
  day and one-off dates, and **never permanent**.
- Every window must lie within the registered permitted range (Christmas:
  1 December inclusive to 1 January exclusive) and is validated by
  `validate_window`.
- Windows are whole local dates: start inclusive, end exclusive, evaluated
  in each person's effective timezone. PCC shows dates against a labelled
  **reference timezone** (`settings.default_timezone`, Europe/London).
- **Duplicates and overlaps are refused** (409); adjacent windows are fine.
  This keeps every day's availability attributable to exactly one window.
- A dated window that has already ended in the reference timezone is refused
  (422). At most 12 windows per theme.

**Selection invalidation.**

- **Disable** (also the emergency disable) sets `selections_reset_at` in the
  same transaction, under the theme row lock. The new boundary is the latest
  of: now, the latest stored selection time for that theme, and the previous
  boundary. So it covers every selection already made, whatever the clock
  skew between API processes, and it only ever moves forward.
- **Re-enable never touches the boundary**, so nobody's earlier choice comes
  back. A **no-op** (enabling an enabled theme, or an unchanged window) is
  refused with 409 and resets nothing.
- **A window change that removes any current or future available day**
  (checked from yesterday's UTC date, which covers every timezone, for 400
  days) also resets selections, so shrinking and re-extending a window
  cannot revive a choice. Adding availability never resets anything.

**Concurrency.** Every PCC change locks the theme row (`FOR UPDATE`). The
consumer selection path share-locks the same rows (`FOR SHARE`) before
reading them, so a selection and a change never interleave: either the
selection sees the change, or the change waits and its reset covers the
selection. A selection made after a re-enable is recorded strictly after
the boundary, even from a process whose clock is behind.

**Propagation** is unchanged: immediate for the next request, at most
15 minutes for an open foreground client, on resume otherwise. PCC cannot
change or restore a native iOS icon a person has already applied.

### Global pause versus theme withdrawal (Owner decision, Phase 4)

The two switches do different jobs. Both were approved by the Owner at the
Phase 4 review.

- **Global pause: `app_themes` off.** Seasonal functionality stops,
  everyone gets Classic (the appearance endpoints answer 404) and the
  consumer settings entry points are hidden. **Saved choices are kept.** If
  the flag comes back on within the same occurrence, an existing choice
  applies again, but only if every other rule still passes: the person's
  plan in the active Home, their seasonal-themes preference, the theme's
  switch, its windows, its reset boundary and the client's support. A choice
  never carries into a later season, because selections are tied to their
  occurrence.
- **Theme withdrawal: disabling one theme in PCC.** The theme stops being
  eligible, and `selections_reset_at` moves forward in the same
  transaction, so every earlier choice is void. After re-enabling, each
  person has to choose the theme again. Re-enabling never moves the boundary
  back.

The generic Modules & Features endpoint (`PUT /platform/modules/{key}`) has
**no theme-specific reset logic**, and must not gain any.

Neither action can change or restore a native iOS icon a person has already
applied.

### Reference timezone limitation (accepted)

PCC checks whether a dated window "has already ended" against the reference
timezone (Europe/London). So an operator cannot create a one-off window on
its final day for people in timezones behind London, even though that day is
still running for them. The Owner accepted this for the initial release. It
affects administration only: consumer eligibility always uses each person's
effective timezone.

## Christmas presentation (Phase 5)

Owner-approved on 2026-12-01. Christmas is the same MyKhaya application with
a festive decorative layer: no layout, design token, typography, functional
colour, navigation or component changes, and no animation.

**Assets** (`apps/web/components/themes/christmas.tsx`):

| Slot | Classic | Christmas |
| --- | --- | --- |
| Header, Home hero and desktop rail mark | `/images/mykhaya-logo.png` | `components/themes/assets/christmas-logo.png` (bundled) |
| `.app-header` decoration | `HeaderBotanical` | `ChristmasHeaderEvergreen` |
| More hero decoration | `HeroFlower` | `ChristmasHeroTree` |
| Home hero decoration | none | `ChristmasHomeTree` |

- **Logo.** A 256 x 256 opaque PNG (about 65 KB) derived from the supplied
  `Christmas-Light.png`. The artwork is laid on Classic's exact cream with
  Classic's roof width, so it fills the existing containers exactly as the
  Classic mark does: no nested background, border or smaller logo. It is a
  static import, so Next.js serves it content-hashed from
  `/_next/static/media/` on every host, including the PCC admin host (whose
  middleware serves no `/images/` path), with no middleware or CSP change. The
  supplied source files are kept, unchanged, in `public/images/theme/`.
  They are tracked in Git (Owner decision, 2 December 2026) but not
  referenced by the app. Both files are listed by name in `.dockerignore`,
  so no web image ships them. `Christmas-Dark.png` is the source of the iOS
  dark icon.
- **Decorations.** Static, hand-authored inline SVG, like the Classic
  decorations: no scripts, links, external references, styles, filters or
  animation, and no request. Each reuses its slot's existing class, so the
  slot's size, position, clipping, stacking, colour and opacity apply
  unchanged. They are `aria-hidden` and unfocusable, and the trees carry
  `pointer-events="none"`. `components/themes/christmas.test.tsx` enforces
  this.

**Home hero decoration (Owner-approved new slot).** This was the only element
Phase 5 added. First Snow (below) adds only the mistletoe, the countdown and
the Christmas Day tree; its snow is a background, not an element. `HomeHeroDecoration` renders inside `.home-family-strip`, and
`.home-hero-decoration` in `styles.css` places it out of flow:
bottom-aligned with the avatars and right-aligned to the hero's content
edge. It never moves an element or reaches the first card.

- **Size.**
  - Phones: 56 to 80 px.
  - Browser tablet and desktop: 96 to 148 px.
  - Native expanded one-row hero: 52 px beside the avatars.
  - Native compact rail: 56 px above the avatars.
- **Stepping aside.** It is hidden where the family row needs the room:
  - 5 members under 390 px;
  - 6 members under 434 px;
  - 7 members on any phone;
  - 8 members under 1280 px;
  - the native one-row hero under 1000 px.
- **Scoping.** Every rule is keyed to the decoration's presence, so Classic
  gets no new computed value. The strip and avatars become positioned only
  for paint order. `styles-app-themes-guard.test.ts` enforces this.

**Where it applies.** The Christmas logo and decorations apply only through
the authenticated consumer shell's slots. Auth, legal, public, marketing,
email, widget, notification and PCC shell branding are unchanged. PCC shows
the artwork only as a theme preview.

**Clients.** The web app, PWA and both Capacitor shells load the same live
web build (ADR 0012, ADR 0014), so every client can draw Christmas once a
build that includes it is deployed. An app or tab still running an earlier
build draws Classic until it reloads. The in-app theme never changes the
native app icon (see "Native iOS Home Screen icon").

**Evidence.** `apps/web/test-results/seasonal-themes-baseline/` (git-ignored,
local): the artwork approval checkpoint (`phase5/proposal/`) and the
integrated visual regression (`phase5/integrated/`).

### First Snow (part of Christmas)

**Status: approved by the Owner for DEV validation (2026-12-08). Not yet
accepted for PROD:** physical iOS and Android testing, and the PCC sign-in
and MFA journey on DEV, are outstanding (see "Outstanding acceptance" under
"Activation modes and the seasonal welcome"). First Snow is
the internal name for further visual enhancements of the existing Christmas
theme, from the "Option A · First snow" mockups. It is **not** a theme:

- no registry entry, PCC entry, entitlement, preference, schedule, icon or
  activation mechanism of its own;
- people only ever see "Christmas";
- it shows exactly when Christmas shows.

**Registry slots.** It is supplied through optional `ThemePresentation`
slots (`components/themes/registry.tsx`), so the shared screens contain no
Christmas-specific checks. Classic supplies none of these slots, and a
future seasonal theme can supply its own:

| Slot | Used by | Christmas |
| --- | --- | --- |
| `greenFieldClass` | `.app-header`, `.home-hero`, `.more-hero` | `theme-first-snow` |
| `GreetingMark` | the Home greeting, instead of 🌿 | `MistletoeIcon` (26 px; 30 px on the native wide and Duo layouts) |
| `homeCountdown` | under the Home date | 25 December, `ChristmasCountdownPill` |
| `holidayCell` | Month view | 25 December, the household's own Christmas holiday: `ChristmasTreeMini` instead of 🎅, a `#E2EBDF` tint, "Christmas" or "Christmas Day" |

**Snow and drift: CSS backgrounds, no element.** `theme-first-snow` adds
background-image layers to the existing green fields (app/styles.css,
"First Snow"):

- The artwork is static SVG in `components/themes/assets/`: 35 dots on a
  header or the More hero; 70 on the phone Home hero and 95 on wider
  layouts. The dots use a fixed seed, radii from 1.2 to 3.2 px and
  opacities from 0.35 to 0.9. The drift is the approved 390 x 40 wave,
  `#F4F6F3` at 0.95.
- A flush header (Home, More) gets snow only; the hero below carries the
  drift. On native layouts with little bottom padding, the drift is
  shallower so it stays clear of text, the countdown and avatars.

Backgrounds paint beneath every child and are clipped to the field's
rounded corners. So:

- nothing is added to the DOM, nothing is repositioned and no stacking
  context changes;
- the snow can never take a tap;
- it behaves the same on the web, PWA, iOS and Android, including the
  native short headers;
- the existing native header bough keeps its current position on every
  platform.

PCC's theme preview shows the same artwork, through its own copy of the
rule in `pcc.css`.

**Countdown.**

- It reads "{n} sleeps till Christmas" ("1 sleep" on the 24th) from 1 to
  24 December and is hidden from the 25th.
- It is counted in the household timezone: the primary Home calendar's, or
  else the theme's evaluation timezone.
- It shares the Home date's existing scheduler (`components/day-clock.ts`,
  extracted unchanged from `HomeHeroDate`): local midnight, a bounded
  one-minute recheck, focus, visibility and native resume. So Christmas
  adds no timer of its own, and Classic does no countdown work at all.

**Layout impact.** Only the countdown is in flow (Owner decision,
2026-12-07):

- While it shows, the Home hero is taller by the pill's height (about 42 px
  on a phone).
- The native grid heroes gain a countdown row, keyed to a
  `.home-hero-countdown` class that is present only while the pill shows.
- Switching to Christmas causes one small layout shift (about 0.017) as the
  pill appears; the Owner accepted this.
- Classic is unchanged.

`styles-app-themes-guard.test.ts` ("First Snow CSS safeguard") keeps
`.theme-first-snow` rules to background properties, every other First Snow
rule to its own elements, and forbids `:has()` and positioning.

## Activation modes and the seasonal welcome

ADR 0015 amendment (Owner, 2026-12-07). Code: `mykhaya.themes`
(`effective_activation_mode`, `season_of`, `evaluate`),
`mykhaya.theme_admin.set_activation`,
`PUT /api/v1/platform/themes/{key}/activation`, and on the client
`components/themes/seasonal-welcome.tsx`.

**Modes.** Set per theme in PCC → Platform → Themes → Activation:

| Mode | What eligible people get | Welcome |
| --- | --- | --- |
| Manual (default) | Nothing until they choose it (as before) | None |
| Invite | Nothing until they choose it | Once: "Enable Christmas theme" / "Maybe later" |
| Automatic | The theme, without a stored choice | Optional (`welcome_enabled`): "Enjoy Christmas!" / "Return to Classic" |

**Authorisation is for one season.**

- Invite and Automatic store the first day of the season they were
  authorised for (`activation_season_starts_on`). That is the theme's
  permitted season containing the PCC reference date, or else the next one.
- In any other season the mode in force is Manual. This is worked out on
  every evaluation, so no job resets it, nothing depends on the platform
  being up when the season ends, and it never recurs next year.
- PCC shows the stored mode with a **Pending** badge (authorised for a
  season that has not started) or a **Lapsed** badge (its season has
  ended, so Manual applies). An operator authorises the next season by
  choosing Invite or Automatic again.

**Precedence.** The existing gates come first and are unchanged: the global
`app_themes` switch (404 when off), entitlement in the active Home, the
theme switch, the availability window, and the client's ability to draw the
theme. After those, first match wins:

1. A valid explicit selection (as before; `activation: "selection"`).
2. Classic, if the person switched seasonal themes off themselves. The
   switch has an explicit off once `seasonal_themes_changed_at` is set;
   rows from before 0138 were backfilled because only that switch ever
   created them. Since 2026-12-08 the one exception is a switch-off made
   before a current one-time enablement action that included the person
   (see "Seasonal themes enablement").
3. Classic, if they returned to Classic during automatic activation this
   season (an opt-out).
4. The theme, if Automatic is in force for this season. Nothing is stored
   (`activation: "automatic"`, `selected_theme` stays null).
5. Classic.

**Per-season state.** Opt-outs and welcome acknowledgements are kept in
`user_seasonal_theme_states`, one row per (person, theme, season):

- One theme's or season's record can never affect another's, and every
  year starts clean.
- Records are written only by the person's own actions, as an atomic
  `INSERT … ON CONFLICT` that keeps the first instant.
- PCC disabling or re-enabling the theme never touches them.
- Anonymisation deletes them, and account deletion cascades to them.
- Home Migration treats the table as `ENVIRONMENT_LOCAL`.

**Lifecycle.**

| Event | Result |
| --- | --- |
| PCC authorises Automatic before the season | Pending; Manual until it starts |
| The season starts | Automatic applies to everyone eligible who has not switched seasonal themes off |
| PCC disables Christmas | Classic for everyone; explicit choices voided (existing contract); opt-outs and acknowledgements kept |
| PCC re-enables in the same authorised season | Automatic resumes for those not opted out; voided choices stay void; acknowledged welcomes are not shown again |
| PCC changes the mode mid-season | Takes effect within the propagation bound; nobody's choice, opt-out or icon changes |
| Window or season ends | Classic; the authorisation lapses |
| Entitlement gained or lost (plan, sponsorship, Home switch) | Applies or stops at the next evaluation; nothing implicit needs clearing |
| Returning to Classic during automatic activation | Opt-out for the rest of the season; choosing Christmas again in App Themes still works |
| Next year | A new season: Manual unless PCC authorises it again |

**The welcome.**

- **Who and when.** It is offered in the theme answer the app already
  fetches (no extra request, no polling):
  - to eligible people only, never outside the window, and never to anyone
    who switched seasonal themes off;
  - in Invite mode, only if they have not already chosen the theme;
  - in Automatic mode (with the welcome on), to everyone the theme is
    showing for, whether through automatic activation or their own valid
    selection, made before or during the season (Owner clarification,
    2026-12-08). The activation source never withholds it on its own. It
    is not offered after an opt-out this season, even if the person later
    chooses the theme again, nor once acknowledged.
- **Where.** It is shown once per person, per theme, per seasonal
  occurrence, on Home: the first suitable visit after
  sign-in, resume, joining mid-season or gaining entitlement. It never
  appears on other screens and never redirects anyone.
- **What comes first.** It exists only inside the signed-in consumer shell,
  so authentication, MFA, onboarding and mandatory legal acceptance come
  first. It never stacks on another sheet and never competes with the
  native one-shot prompts. While an offer is pending on Home it waits
  until:
  - AppShell's biometric offer and notification permission prompt have
    settled (shown and answered, including any OS permission dialog, or
    nothing to show; `components/one-shot-overlays.ts`). A failed native
    lookup counts as nothing to show, so a plugin failure never holds the
    welcome back; and
  - no other sheet is open. Every `BottomSheet` registers in the existing
    dismissal stack (`components/dismissal-stack.ts`) while it is open; the
    welcome subscribes to it only while pending, and stops once shown,
    dismissed or Home is left.

  It then appears by itself, without leaving Home. Leaving Home while it is
  pending acknowledges nothing; it is offered again on the next visit.
- **How it works.** It reuses `BottomSheet` (focus trap, Escape, focus
  restored). Dismissing it counts as "Maybe later".
- **Wording.** The title and message are the template
  `theme.christmas.welcome`, edited in PCC → Notifications → Templates and
  rendered as plain text. It is marked `deliverable = false`, so test-send
  is refused, the Test Centre does not list it, and it is never passed to
  `notify()`. Initial copy: "It's Christmas! 🎄" / "Enjoy the Christmas
  Theme! 😊".
- **Guarantees.** Acknowledgement is server-side, per (person, theme,
  season), and idempotent. Once acknowledged, it is not shown again on any
  device, after switching Homes, signing in again, restarting, a PCC
  disable and re-enable, or a wording edit. **Not exactly-once:** two
  devices that both receive the offer before either acknowledges can both
  show it once. The first acknowledgement wins and neither shows it again.

**Native app icon.**

- Nothing here changes an icon.
- While Christmas applies, including through automatic activation, App
  Themes may offer the optional Christmas Home Screen icon, which the
  person applies themselves (unchanged; see below).
- Returning to Classic never changes an icon already applied.

**Recovery.**

- 0138 is additive. Code from before 0138 ignores the new columns and the
  table.
- Downgrade removes exactly what 0138 adds. Existing preferences and
  selections are preserved (rehearsed on the disposable stack).
- **After a downgrade and re-upgrade** (or a restore of a pre-0138 backup
  followed by the upgrade), recovery is conservative:
  - activation returns to Manual and must be authorised again in PCC;
  - opt-outs and welcome acknowledgements are gone, so the welcome can be
    offered again;
  - every preference row is treated as having its switch set explicitly,
    because the backfill cannot tell an acknowledgement-only row from a
    deliberate choice. People whose switch is off are then not given
    automatic activation until they switch seasonal themes on.

  Nobody gets a theme they did not choose.
- The known readiness limitation is unchanged: the previous code's
  readiness check requires its exact revision. The documented recovery
  stays roll-forward, or a restore into a fresh database.

**Closing it.** Close (✕), Escape and tapping outside all mark it as seen,
in both modes: Invite leaves Classic and Automatic leaves the theme on, with
no opt-out. "Enjoy Christmas!" does the same. None of these change an
existing selection. Only "Return to Classic" opts out, and only for that
theme and season: it also clears an existing Christmas selection (as "Use
Classic" in App Themes does), leaves the seasonal-themes switch on, and
does not affect other seasons. Choosing Christmas again in App Themes still
works.

**Outstanding acceptance (status 2026-12-08).** Approved for DEV validation
only. Before PROD:

- the Owner's physical iOS and Android checks, including the Duo and wide
  native layouts, resume and the alternate icon;
- the PCC sign-in and MFA journey on DEV;
- confirming that PROD's database is at `0137_canonical_terms_metadata`
  before 0138 is applied.

**Operating it.** To switch Christmas on for everyone eligible for one
season:

1. Enable Christmas, with its windows in place.
2. Set Activation to Automatic, with the welcome on if wanted.
3. Edit the wording in Notifications → Templates if needed.

Nothing carries into next year.

## Reissuing the seasonal welcome

Owner approval, 2026-12-08 (ADR 0015 amendment). PCC can offer a seasonal
theme's welcome again to everyone eligible, for example after the wording
changes or after an enablement action switched seasonal themes on for
people who had already dismissed it.

**Model: a global announcement revision, not per-person rows.**

- `platform_themes.welcome_revision` is the announcement revision for one
  seasonal occurrence (`welcome_revision_season_starts_on`). Revision 0 is
  the original welcome. A revision stored for another occurrence counts as
  0 (`current_welcome_revision`), so each season starts with the original
  welcome and nothing runs at a season's end.
- Reissuing increments the revision: one row update. Nothing is written
  per person, so its cost does not depend on the number of people.
- Revision 0 is acknowledged by the existing
  `user_seasonal_theme_states.welcomed_at`, unchanged: no existing value is
  rewritten, cleared or backfilled. Revisions 1 and later are acknowledged
  by add-only rows in `user_seasonal_welcome_acknowledgements`, identified
  by theme, seasonal occurrence and revision.

**Who is offered it (decided when it is offered, not when it is reissued).**
Exactly the existing welcome rules: eligible (entitled in the active Home,
sponsored children included), the theme enabled and available, Invite (not
chosen yet) or Automatic with the welcome on and the theme showing for
them, not switched off by the person (an enablement grant counts as on),
not opted out this season. The only addition: not having acknowledged the
current revision. Someone who becomes eligible after the reissue is offered
it then. People only ever get the latest revision, never a queue of earlier
ones. A reissue changes no entitlement, switch, grant, activation, opt-out,
selection, window or icon.

**Acknowledging exactly what was presented.** `PUT /users/me/appearance`
(method and contract unchanged) accepts, additively,
`welcome_season_starts_on` and `welcome_revision` with
`welcome_acknowledged`:

- another season's announcement is refused (409), so a December 2026
  acknowledgement can never acknowledge December 2027's, even with the same
  revision number;
- a revision not yet issued is refused (409);
- an earlier revision of this season is recorded as itself and never as
  the current one: acknowledging revision N never acknowledges N+1;
- recording is one atomic, idempotent statement (the first instant is kept;
  a repeat or a second device changes nothing). The acknowledgement reads
  the revision under the existing share lock on the theme rows, so a
  concurrent reissue is either visible or waits.

**Older clients.** A client declares that it acknowledges by revision with
the query parameter `welcome_revisions=true` on `GET` and `PUT
/users/me/appearance` (the current web app, and so every native shell,
which loads the live web origin). Without it, the server behaves exactly
as before reissues existed: only the original welcome (revision 0) is
offered, until `welcomed_at` is set, and a theme-only acknowledgement
records revision 0. An older client is therefore never shown a revision it
cannot acknowledge, and a legacy acknowledgement never counts for a later
revision. A person who acknowledged a later revision but never the original
may be offered the original once on an older client. No client-version
framework or native change is involved.

**Consumer presentation.** `SeasonalWelcome` and `BottomSheet` are reused,
with the same native-prompt and dismissible-sheet coordination. The offer's
identity is (theme, season, revision), so a reissue is a new offer in an
app that is already open. It arrives through the provider's existing
refresh: before `valid_until` (at most `MAX_EVALUATION_TTL`, 15 minutes),
and on foreground or resume. No sign-out or navigation away from Home is
needed. If saving the acknowledgement fails, nothing is recorded and the
sheet is offered again from the next answer, through the same coordination
(never in a loop).

**PCC.** Activation tab → Welcome announcement shows: whether the welcome is
shown, the current revision, the number of acknowledgements of that
revision (acknowledgements only, not deliveries, impressions or the
eligible population; aggregate, no individual listed), the last reissue and
who made it, and a read-only preview of the resolved wording with a link to
Notifications → Templates. "Review reissue…" opens a dialog that promises
no recipient count, requires a reason (≥ 10 characters) and an explicit
acknowledgement, and sends the reviewed season and revision.

- Owner and Administrator only (`OPERATORS`), with recent authentication,
  CSRF, the network allowlist and the admin host (404 on the consumer
  host), like every theme change.
- Invite and Automatic only (Manual is refused), the theme enabled and
  available, and under Automatic the welcome switched on.
- The theme row is locked (`lock_theme_row`) and the reviewed season and
  revision must still be current, so repeated or concurrent confirmations
  add exactly one revision, and a review from an earlier season can never
  reissue a later one (409, nothing changed, nothing audited).
- Audited as `app_theme.welcome_reissued` with the theme, season, previous
  and new revision, the administrator and the reason.
- Editing the wording, changing activation, enabling seasonal themes or
  toggling the welcome never changes the revision.

**Data lifecycle.** Acknowledgements are deleted on anonymisation
(`clear_user_theme_preferences`) and cascade with account deletion. They are
environment-local for Home Migration: a revision only means something next
to that environment's own `platform_themes` row. Backups include them with
the rest of the database.

**Rollback (0140).** Additive. Code before 0140 ignores the new columns and
table. Downgrade drops the table and the columns, so acknowledgements of
revisions 1 and later and the revision metadata are lost; `welcomed_at` is
untouched in both directions. Consequence: a person who acknowledged a
later revision but never the original welcome may be offered the original
welcome again after a downgrade. This is accepted and not concealed by
writing `welcomed_at`. Rehearsed 0139 → 0140 → 0139 → 0140 on the
disposable stack.

## Seasonal themes enablement

ADR 0015 amendment (Owner, 2026-12-08). Code: `mykhaya.themes`
(`SeasonalEnablementPolicy`, `effective_preference`, `granted_action`),
`mykhaya.theme_admin` (`set_enablement_mode`, `enablement_impact`,
`apply_enable_all`), `/api/v1/platform/themes/seasonal-enablement`, and PCC →
Platform → Themes (the "Seasonal themes enablement" bar, between the App
Themes capability bar and the theme cards).

**Seasonal only.** The policy, the effective switch, the action and its
grants govern seasonal themes only. Classic never depends on them, and a
future standard theme must not reuse them (see "Future standard themes").

**Policies.**

| Policy | Never set | Switched on | Switched off |
| --- | --- | --- | --- |
| User controlled (default; no row) | Off (Automatic activation can still show a theme, and the switch then reads on) | On | Off |
| Enabled by default | On, where entitled in the active Home (existing people, new accounts, and anyone who becomes eligible later) | On | Off, unless the current one-time action included them and they have not decided since |

**Effective switch (`effective_preference`), first match wins.**

1. Stored on: on (`user`).
2. Switched off by the person: on (`administrative_enablement`) only if the
   current action included them (a grant with the current `action_id`),
   their switch-off was at or before `action_at`, and they are entitled in
   the active Home. Otherwise off (`user`).
3. Never set: on (`platform_default`) under Enabled by default where they
   are entitled in the active Home; otherwise off (`platform_default`), and
   reported on while automatic activation is showing them a seasonal theme.

Policy-derived values apply only where the person is entitled, so a Free
or unsponsored context looks exactly as before. Nothing here confers the
entitlement; every evaluation still resolves it through
`explain_user_entitlement`. Enabling seasonal themes never selects a theme:
Manual, Invite and Automatic still decide.

**What is stored.** Only the person's own actions: the switch (stamped by
the server) when they set it; the switch on, also stamped, when choosing a
seasonal theme turns a stored "off" into "on" (the selection constraint
requires it, and it is their decision); nothing otherwise. Every stamp is
ordered strictly after a current enablement action.
Reading, welcome acknowledgements, "Return to Classic" and profile saves
never store an effective value. Policy changes and actions never write a
preference or seasonal-state row.

**The one-time action ("Enable for all eligible users").**

- Available only under Enabled by default.
- PCC first shows a review (`GET …/seasonal-enablement/impact`): exact
  counts of people who switched seasonal themes off themselves, of those
  entitled in at least one Home now (included), and of the rest (unchanged).
  Counts only, never identities. Above 5,000 switch-offs it reports the
  switch-off count exactly and does not resolve eligibility, and the action
  is refused rather than applied to part of the population.
- The confirmation needs a reason, an explicit acknowledgement that earlier
  switch-offs are overridden, and recent authentication.
- On confirm, in one transaction: lock the policy row; share-lock every
  switch-off; take `action_at` from the theme clock after the locks; keep
  switch-offs at or before it; resolve current entitlement; refuse if the
  count differs from the one reviewed; delete any earlier action's grants;
  insert one grant per included person; record the action; audit it. Any
  failure rolls everything back, so a partial population is never active.
- The review is bound to the count, not to individuals (Owner decision): the
  population is recalculated when the action runs, so the people can differ
  from the review while the number is the same, but every recipient is
  eligible at that moment. The audit records the reviewed count
  (`reviewed_eligible`) and the counts the run applied; never identities.
- Who is included is fixed at that moment. A person who becomes eligible
  later (an upgrade, a sponsorship grant, joining a Home) is not included;
  an imported person never is (see "Home Migration").

**Lost and regained entitlement (accepted, tested).** A grant is not
removed when the person loses entitlement: they get Classic and an "off"
switch wherever they are not entitled, exactly as today. If they regain it
while the same action is current, the grant applies again. They were part
of the eligible population when the action was authorised, so this is not a
later-eligible person inheriting it. Entitlement-loss selection clearing is
unchanged.

**Repeated actions and reversal.**

- A new action replaces the previous one (its grants are deleted with it).
  It can override a switch-off made after the earlier action, which is the
  point of authorising it separately; it is audited on its own.
- Returning to User controlled deletes the grants and clears the action in
  the same transaction. Everyone returns to their stored decision; people
  who decided since keep that decision; a choice made under the action
  stays (it stored the switch on). Choosing Enabled by default again starts
  with no action.

**Grant lifecycle and retention.** At most one action's grants exist. They
are deleted when superseded or reverted, with the account
(`ON DELETE CASCADE`) and on anonymisation. The history is the audit log
(`app_theme.enable_all_applied`, `app_theme.enablement_policy_updated`),
which records each action's id, instant, counts and the action cleared by a
reversal; per-person grants are not kept to duplicate it. No cleanup job is
needed.

**Concurrency.**

- Every PCC write locks the policy row first (`lock_enablement_row`, which
  creates it as User controlled with `ON CONFLICT DO NOTHING` if missing),
  so policy changes and actions apply one after the other.
- The action share-locks the switch-off rows it reads (ordered by id). A
  consumer update in flight on one of them commits first and is then read;
  one that starts later waits, reads the action after its own row lock, and
  is stamped strictly after `action_at` even if its clock is behind.
- Lock order is always the policy row, then preference rows. The consumer
  path locks only its own preference row and the theme rows and reads the
  policy without locking it, so there is no cycle.

**Performance.** A consumer evaluation reads the policy by its unique key,
and makes one lookup by the unique `user_id` index for a person whose own
switch-off predates a current action; nobody else causes a grant query, and
nothing scans the grants. The action resolves each candidate (person, Home)
pair with the authoritative resolver, after excluding Homes whose effective
plan cannot include the entitlement with the existing
`effective_plan_sql_filter` (a narrowing only), in batches of 500, with
grants inserted in batches of 500.

**Recovery.** 0139 is additive; code before it reads neither the table nor
the policy row. Downgrade drops the table (the current action's grants are
lost) and deletes the policy row, so the platform is User controlled with no
action, which is exactly the behaviour before 0139. It is not lossless: the
policy and any action must be set again in PCC after a re-upgrade, and the
audit log keeps what they were. Nobody's stored preference, choice, opt-out
or acknowledgement is affected either way. Rollback follows the existing
roll-forward convention; a schema downgrade is only for a restore into a
fresh database.

### Future standard themes

Seasonal themes are one category of App Themes. A future standard
(year-round) theme must not inherit the seasonal switch, the enablement
policy or action, windows, season authorisation, activation modes, welcomes,
opt-outs or seasonal expiry. Two existing constraints will need a migration
then, and were deliberately not changed now:

- `selected_theme` is a single column holding a seasonal selection;
- `ck_user_theme_selection_requires_seasonal` ties any stored selection to
  the seasonal switch.

The intended model: a separate standard-theme preference; a seasonal theme
applies over it temporarily and never overwrites it; when the seasonal theme
expires, is disabled or is opted out of, the preferred standard theme
returns if the person is still entitled to it; otherwise Classic. The
fallback is decided in one place (`DEFAULT_THEME` in `evaluate`), so that
change stays contained.

## Native iOS Home Screen icon (Phase 6)

The Home Screen icon is **installation-level device state**, separate from
the account's in-app theme. iOS is the authority on which icon is applied.
Nothing about it is stored on the server, and it is not part of this data
model (Owner decision). Android launcher icons are out of scope; Android and
the web get the in-app theme only.

**Native assets and build** (`apps/ios-shell`):

- `Assets.xcassets/AppIcon-Christmas.appiconset` mirrors the primary
  `AppIcon` set: a 1024 x 1024 light image, a 1024 x 1024 dark image and an
  empty tinted slot. The images are byte-identical copies of the supplied
  `Christmas-Light.png` and `Christmas-Dark.png`. The originals are tracked,
  unchanged, in `apps/web/public/images/theme/`. Git stores identical
  content once, so the copies add no repository size.
- The App target's four configurations set
  `ASSETCATALOG_COMPILER_ALTERNATE_APPICON_NAMES = "AppIcon-Christmas"`, next
  to the unchanged `ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon` and
  `ASSETCATALOG_COMPILER_INCLUDE_ALL_APPICON_ASSETS = NO`. Xcode generates
  `CFBundleIcons` / `CFBundleAlternateIcons`; `Info.plist` declares no icon
  keys. The widget target is untouched.
- DEV and PROD keep their identities (bundle IDs, names, App Groups, schemes,
  entitlements, signing). They already share one icon and are told apart by
  their display names (`MyKhaya-Dev` / `MyKhaya`). The Christmas icon keeps
  that unchanged, so no DEV-specific artwork is needed.

**Native bridge.** `AppIconPlugin` (`native/plugin/AppIconPlugin.swift`, JS
name `AppIcon`, registered in `MainViewController`) wraps Apple's documented
API: `supportsAlternateIcons`, `alternateIconName` and
`setAlternateIconName(_:completionHandler:)`.

- `getState()` returns `{ supported, current }`, where `current` is
  `classic`, `christmas` or `unknown`.
- `setIcon({ icon })` takes an approved **key** only (`classic` = primary,
  `christmas` = `AppIcon-Christmas`). Anything else is refused
  (`unknown_icon`). PCC, remote configuration and the frontend can never name
  an icon set.
- UIKit runs on the main thread. There is one change at a time: a second
  request is refused (`busy`), never queued. A change from the background is
  refused (`not_active`). A change resolves only after the system's
  completion handler, with the icon iOS then reports, and raw system errors
  are never passed to the web layer (`failed`).
- The web side is `apps/web/components/native-app-icon.ts`. It is available
  only when `nativePlatform() === "ios"` and `nativePluginAvailable("AppIcon")`,
  so the web, Android and older iOS builds show nothing and make no call.

**App Themes page: "Home Screen icon"** (`components/themes/home-screen-icon.tsx`)
reuses the page's existing card, option and preview classes. It reads the
device once when shown and after each change, never during rendering.

- It shows the icon iOS reports, with a Classic option and a Christmas
  option.
- Each change is a user action, with pending, success and failure states and
  a retry. iOS shows its own confirmation alert.
- A failure re-reads the real icon and never touches the in-app theme or the
  server preference.

**Eligibility.** Christmas can be applied only while the provider holds a
current, unexpired server answer whose effective theme is Christmas
(`status === "ready"`, `effectiveTheme === "christmas"`, client supported).
That one answer already combines every rule:

- the global capability is on and Christmas is enabled in PCC;
- the date is inside the window;
- the person has Family or Ultimate in the active Home (or a sponsored
  child's entitlement);
- Christmas is explicitly and validly selected, or (since the 2026-12-07
  amendment) applies through PCC automatic activation for this season. The
  icon is still only ever applied by the person themselves.

Classic restoration is always available, whatever the plan, season or feature
state.

**Limitation: bundled assets.** The icon images ship inside every installed
app. The gate is the server-verified answer in the client, so a modified
client could in principle apply a bundled icon outside the rules. Only
MyKhaya's own origin runs in the shell, so this needs a tampered app. It is a
cosmetic, device-local outcome with no data or entitlement exposure, and it
is accepted.

**Never automatic.** Nothing changes the icon on startup, foregrounding,
logout, account or Home switch, subscription change, PCC disablement or
expiry, and no Apple alert is suppressed. When Christmas stops applying in
the app, the in-app theme returns to Classic under the existing rules, and the
icon **stays Christmas until the person restores it**. In that case the App
Themes page says so and offers Classic, and the person can dismiss the notice.

**Restoration while App Themes is unavailable (Option A, Owner-approved).**

- *Entry point.* More keeps its existing You → App Themes row, in its usual
  place and styling, when the module is off (or Home access could not be
  loaded) **and** this is an iOS build with the AppIcon plugin **and** iOS
  reports a recognised seasonal icon (`isSeasonalIcon`: never `unknown`,
  never Classic). Profile is unchanged, and there is no new route or notice.
- *One native read.* More (`components/themes/use-seasonal-icon.ts`) reads the
  icon once when it opens. There is no read per render, no polling, no
  startup work and no server request, and simultaneous reads share one
  bridge call. The web, Android and older iOS builds make no bridge call.
  While that read is in flight on a capable build, the row is a same-size
  placeholder, so with the Classic icon the original More layout appears
  with no flash. The read happens again the next time More opens, so the row
  disappears once Classic has been restored.
- *Restore-only page.* The App Themes route keeps its "not available" (or
  "couldn't load") message and adds a card that shows the icon iOS reports,
  explains that seasonal themes aren't available right now, and offers only
  "Use Classic icon", with pending, success and failure states. After a
  successful restore, the card stays on screen with Classic marked "On this
  device" for the rest of that visit. No theme, seasonal, plan or upgrade
  control returns. Classic restoration needs no plan, season, selection,
  feature state or server answer, so a temporary theme or Home-access
  failure does not block it. An icon this build doesn't recognise
  (`unknown`) is described as "a seasonal icon", and only Classic is offered.

**Operation and session safety.** Eligibility is read from the current render
at the moment of the tap, not from when the button was drawn. Expired,
loading, failed or unavailable answers never allow Christmas. There is one
change at a time (`busy`) on both the web and native sides. A native answer
that arrives after an account or Home switch only updates the device icon
shown: it never touches the in-app theme or any preference, and the new
session's answer decides what is offered. An answer that arrives after the
page has closed is ignored. A change iOS has accepted is never offered as
cancellable; the buttons are disabled until iOS answers.

**Appearance notes.**

- **iOS 18 and later:** the light and dark images are used, and the tinted
  appearance is system-generated (as for the primary icon).
- **iOS 15 to 17:** only the light image is shown.
- **iOS 26:** the system applies its own treatment to asset-catalogue icons
  (no Icon Composer file is used, as for the primary icon).
- **Dark artwork:** Apple recommends a transparent background for dark
  artwork. The supplied dark icon, like the primary dark icon, is opaque.
  Any dedicated tinted, clear or transparent-dark artwork needs Owner visual
  approval first.

**Validation.** Only `xcodebuild` on a Mac and physical devices can prove that
the icon compiles, appears and switches. `apps/ios-shell/src/alternate-app-icon.test.ts`
checks the committed configuration on any OS. On the Mac,
`apps/ios-shell/scripts/validate-alternate-icons.sh` is the build and
compiled-metadata gate. [iOS alternate app icons](../mobile/ios-alternate-icons.md)
is the runbook and the physical-device checklist.

## Known limitations of the native icon (Phase 6, accepted)

- **Offline restoration.** The iOS shell loads the live web app (no bundled
  copy, no service worker), and every App Themes route is dynamic. Classic
  restoration therefore needs the MyKhaya web app to be reachable:
  - A cold start with no connection shows no MyKhaya interface, so no
    restoration is possible until the connection returns.
  - If the connection drops while the app is running, the restore controls
    keep working only while App Themes is already on screen. Opening it from
    More needs the server.
  - A partial failure (the web app loads but the theme or Home-access
    requests fail) is covered: the page shows the restore-only card.
  - Nothing is lost by waiting: the icon stays as it is until the person
    restores it. Changing this would need new native UI, which needs Owner
    approval first.
- **Unrecognised icons.** An icon this build doesn't recognise (`unknown`,
  for example a seasonal icon added by a later build and then downgraded)
  doesn't keep the More row. If the page is reached, it offers only Classic
  and describes the icon as "a seasonal icon". When more seasonal icons are
  added, add each one to both allowlists, so it is recognised rather than
  `unknown`.

## Not yet implemented (after Phase 6)

- Mac build and physical-device validation of the native icon.
