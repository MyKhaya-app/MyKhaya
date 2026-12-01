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
