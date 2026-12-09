# ADR 0015: Personal app themes, gated at platform level

**Status:** Accepted. The Owner approved it on 2026-11-30 (Seasonal Themes
Phase 0 review). Phase 1 implements it.

## Context

MyKhaya is introducing optional, decorative seasonal themes, starting with
Christmas. Classic MyKhaya stays the permanent default. Themes are chosen by
**individual people**, not by a Home. A person in two Homes has one theme,
and a managed child may choose one too.

Every unfinished capability must be controlled by the central server-side
feature evaluator (Engineering Charter, principle 3). The normal evaluator,
`is_feature_enabled(key, home_id)`, combines a global `FeatureFlag` with a
per-Home `FeatureOverride` that Home Admins (and PCC's per-Home screen) can
write. A per-Home override is meaningless for a personal preference, and
letting a Home Admin turn off another member's personal theme would be wrong.

## Decision

1. Add `FeatureKey.app_themes`, evaluated **only** by
   `features.platform_feature_enabled` (the global flag). This follows the
   precedent of `support`, which is also a per-person capability.
2. Add `ModuleDefinition.home_override_allowed` (default `True`), and set it to
   `False` for `app_themes`. Both per-Home override write paths refuse such a
   module, whatever its release state:
   - `PUT /groups/{id}/{feature}/household` returns 404;
   - `PUT /platform/homes/{id}/feature-flags/{key}` returns 409.

   `home_admin_manageable=False` keeps it off the Home Admin screen and out of
   consumer navigation. Release state `internal` keeps it from being
   Home-toggleable.
3. Seed the flag `enabled=false`, and every seasonal theme `enabled=false`, in
   every environment. No deployment enables seasonal branding by itself.
4. Theme implementations and artwork stay in code. The database only holds
   per-theme kill switches and availability windows, which are
   environment-local and never transferred by Home Migration, plus each
   person's own preference.

5. **Requirements amendment, 2026-11-30:** seasonal themes are a Family and
   Ultimate feature. This is separate from the platform gating above: it is a
   commercial entitlement (`seasonal_themes.enabled`), resolved only by
   `mykhaya.entitlements.explain_user_entitlement` in the person's active Home.
   No parallel subscription logic and no cross-Home inheritance. Classic never
   needs an entitlement. The choice is personal: it applies in any active
   Home where the person is currently entitled, and an ineligible Home shows
   Classic without clearing it (Owner decision 1.2).

## Consequences

- PCC's existing Modules & Features catalogue shows **App themes** as its
  global switch. PCC → Platform → Themes (Phase 4) manages per-theme
  switches and windows and links to that switch rather than duplicating it.
  Turning the global switch off pauses themes. Disabling a theme resets its
  selections.
- The consumer feature matrix lists `app_themes` like other keys. No
  override can exist, so its value always equals the global flag.
- A future per-person capability can reuse `home_override_allowed=False`
  instead of inventing another gating path.

See [Personal app themes](../app-themes.md) for the full contract.

## Amendment: seasonal activation modes (2026-12-07)

**Status:** Approved by the Owner on 2026-12-07. It amends the earlier
decision (2026-11-30) that a seasonal theme is only ever active by explicit
choice. It is a controlled extension of the decision above, not a
replacement.

**Decision.**

- **Manual** (each person chooses the theme) remains the default, and every
  existing configuration stays Manual.
- An Owner or Administrator may authorise **Invite** (a one-off seasonal
  welcome invites eligible people) or **Automatic** (the theme applies to
  eligible people without a stored choice) in PCC → Platform → Themes, with
  the existing recent sign-in, audit reason and confirmation.
- An authorisation covers **one seasonal occurrence** (the theme's permitted
  season containing the reference date, or else the next one). When that
  season ends, Manual applies again. This is worked out at evaluation time,
  so it holds even if nothing runs at the moment the season ends, and it
  never recurs in a later year without a new PCC decision.
- Every existing gate still applies first: the global `app_themes` switch,
  the per-theme switch, the availability windows and the
  `seasonal_themes.enabled` entitlement in the active Home (Family and
  Ultimate, children through Family sponsorship).
- People keep control:
  - Automatic activation never stores or overwrites a choice.
  - Anyone who switched seasonal themes off themselves keeps Classic. (The
    one exception, a separately authorised one-time PCC action, is the
    2026-12-08 amendment below.)
  - Returning to Classic during automatic activation is an opt-out for the
    rest of that season.
  - Explicit choices voided by a PCC disable stay void.
- Native app icons are never changed automatically.
- The seasonal welcome is **part of the theme, not a notification**:
  - It is offered in the theme answer and shown once per person, theme and
    season, on Home.
  - Its wording is edited through the existing notification template
    registry, which renders it as plain text and records revisions and an
    audit trail.
  - It is never delivered through `notify()`: no notification-centre item,
    push or email.
- **Clarification (Owner, 2026-12-08): who receives the Automatic
  welcome.** When Automatic is authorised for the current season and the
  welcome is on, it is offered to every eligible person the theme is
  showing for, whether it shows through automatic activation or through
  their own valid selection (made before or during the season). The
  activation source alone never withholds it. Every existing gate still
  applies, as do an explicit switch-off, an opt-out this season and an
  earlier acknowledgement. Existing selections are never overwritten.
  Invite and Manual are unchanged.

**Why this complies with Charter principle 3.** That principle routes
user-facing *communications* (email, push, in-app notifications) through
`notify()`. The welcome is the theme's own presentation, like the App Themes
page itself:

- nothing is delivered or stored for anyone until they acknowledge it;
- there is no recipient fan-out;
- it appears only inside the theme's own Home surface.

**Consequences.**

- Additive migration `0138_seasonal_theme_activation`:
  - `platform_themes` gains `activation_mode`,
    `activation_season_starts_on` and `welcome_enabled`;
  - `user_theme_preferences` gains `seasonal_themes_changed_at`, which tells
    an explicit "off" from never set;
  - a new table, `user_seasonal_theme_states`, holds opt-outs and welcome
    acknowledgements per (person, theme, season).
- The mechanism is generic: a future seasonal theme needs only a registry
  entry and, optionally, welcome wording.

See [Personal app themes](../app-themes.md) ("Activation modes and the
seasonal welcome").

## Amendment: seasonal themes enablement (2026-12-08)

**Status:** Approved by the Owner on 2026-12-08, including Option A of the
section 24 architectural checkpoint (a grants table, migration 0139). It
amends the 2026-12-07 rule that anyone who switched seasonal themes off
themselves always keeps Classic, with one exception: a separately
authorised, audited, one-time administrative action. Subsequent explicit
decisions by the person are always respected.

**Terms.** These are distinct, and are kept distinct in code, PCC and
documentation:

| Term | What it is |
| --- | --- |
| App Themes capability | The global `app_themes` feature flag (Modules & Features). Off: the appearance API is 404 and everyone sees Classic. |
| Classic | The permanent default and protected fallback. Every plan. Never disabled, scheduled or governed by anything below. |
| Standard themes (future) | Year-round, person-selectable themes. None exist. Their availability, entitlement and administration will be decided when they are introduced; nothing below applies to them. |
| Seasonal themes | Time-limited themes (Christmas, with First Snow as part of it). The only themes the rest of this table governs. |
| Seasonal themes enablement policy | The global seasonal policy: **User controlled** (default; each person's switch decides, never set means off) or **Enabled by default** (never set means on where the person is entitled). |
| Stored user preference | `user_theme_preferences.seasonal_themes_enabled` and `seasonal_themes_changed_at`, written only by the person's own actions. Never written by a policy change or an action. |
| Effective user preference | The switch as it applies now: the stored decision, or the policy default when never set, or the one-time action over an earlier switch-off. Worked out on every evaluation and never stored. |
| One-time administrative enablement | PCC's "Enable for all eligible users". Available only under Enabled by default. Records, at that moment, the people who had switched seasonal themes off themselves and were entitled in at least one Home (`user_seasonal_enablement_grants`). |
| Individual seasonal theme activation | Each theme's Manual, Invite or Automatic mode for one season. The only thing that applies a seasonal theme without a person's choice. Enabling seasonal themes never selects one. |
| Individual seasonal opt-outs | "Return to Classic" during automatic activation, per (person, theme, season). Never reset by enablement. |
| Seasonal welcome acknowledgements | Per (person, theme, season). Never reset or repeated by enablement. |

**Decision.**

- The policy starts as User controlled (no stored row), so deployment
  changes nothing. The Owner configures it in PCC.
- The one-time action overrides only switch-offs made at or before it, and
  only for people entitled in at least one Home at that moment (existing
  resolver; no reconstruction of past eligibility). Someone who becomes
  eligible later (an upgrade, a sponsorship, a new Home) is not included.
  An imported person (Home Migration) is never included by an action taken
  before they arrived: grants are environment-local and never transferred.
- A grant applies only while it belongs to the current action, only while
  the person is entitled in the active Home, and never confers entitlement.
- A decision the person makes after the action always wins, and is
  stamped strictly after the action even under clock skew. Only a new,
  separately authorised and audited action can override it.
- Returning to User controlled ends the action and deletes its grants in the
  same transaction; everyone returns to their own stored decision. Choosing
  Enabled by default again never revives an earlier action.

**Consequences.**

- Additive migration `0139_seasonal_enablement_grants`: a new table,
  `user_seasonal_enablement_grants` (one row per person at most, unique on
  `user_id`, `ON DELETE CASCADE`), environment-local for Home Migration.
- The policy is a `platform_settings` row (`seasonal_themes_enablement`),
  writable only through `/platform/themes/seasonal-enablement` with the
  existing role, recent-authentication, reason and confirmation controls.
- The consumer answer's `seasonal_themes_enabled` is now the effective
  switch, with an additive `seasonal_themes_source`.

**Future standard themes.** Seasonal themes are one category of App Themes.
Nothing here may be reused for a standard theme. Two existing constraints
will need a migration when standard themes are introduced, and were
deliberately not changed now: the single `selected_theme` column, and
`ck_user_theme_selection_requires_seasonal` (a stored selection requires the
seasonal switch). The intended model is a separate standard-theme preference
that a seasonal theme applies over temporarily and never overwrites, with
Classic as the fallback whenever the preferred theme is unavailable or no
longer entitled.

See [Personal app themes](../app-themes.md) ("Seasonal themes enablement").

### Amendment: reissuing the seasonal welcome (Owner approval, 2026-12-08)

**Context.** A welcome acknowledgement suppressed the welcome for the rest
of the season. After an enablement action, people who had dismissed it
could not be welcomed again without clearing their acknowledgement, which
would destroy history.

**Decision.**

- A global announcement revision per seasonal theme and seasonal
  occurrence (`platform_themes.welcome_revision`, scoped by
  `welcome_revision_season_starts_on`). Revision 0 is the original welcome,
  still acknowledged by `welcomed_at`. PCC's "Reissue welcome to all
  eligible users" increments it, for Invite and Automatic only.
- Individual, add-only acknowledgements for revisions 1 and later
  (`user_seasonal_welcome_acknowledgements`), identified by theme,
  occurrence and revision. Nothing is written per person at reissue time;
  eligibility is decided when the welcome is offered.
- Acknowledgements name the exact announcement; another season's or a
  future revision is refused, and an earlier revision never stands for a
  later one. PCC's reissue carries the reviewed season and revision.
- Older clients (without `welcome_revisions=true`) keep exactly the
  original welcome behaviour.
- Targeted reissues to individual people are out of scope.

**Consequences.** Additive migration `0140_seasonal_welcome_revisions`;
new audit action `app_theme.welcome_reissued`; additive API fields
(`welcome.revision`, `welcome_season_starts_on`, `welcome_revision`). A
downgrade loses later-revision acknowledgements and may offer the original
welcome again to people who only acknowledged a later revision.
Seasonal-only: standard themes have no welcome and are unaffected.

See [Personal app themes](../app-themes.md) ("Reissuing the seasonal welcome").
