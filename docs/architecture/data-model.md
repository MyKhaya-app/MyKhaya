# Initial Data Model

## Identity

- users
- auth_identities
- sessions

**Personal Country or region preference** (migration `0143_user_country_code`, Location Services Release B.1): `users.country_code`, an optional ISO 3166-1 alpha-2 code. It is nullable, with no default or backfill, and a format check. The API validates membership against the one authoritative dataset, `packages/shared-types/src/iso-3166-1.json` (checked copy: `mykhaya.countries`). It is required at self-registration (D-24 as amended) and can be changed, but not cleared, on Settings → Profile (`PUT /users/me/country`, adult sessions only). It is returned in `UserResponse`. Legacy accounts without one see a one-time Home reminder; `users.country_reminder_dismissed_at` (migration `0144`) records its dismissal. Authorised PCC operators can read it on the user detail (D-29). It belongs to the person, not to a Home, and is independent of Home membership. Location search is its only consumer; no other module reads it. The downgrade refuses while any value exists unless explicitly authorised. See [Location Services §21.15](location-services.md).

## Home tenancy

- groups
- group_memberships
- group_invitations

## Security and operations

- audit_events
- outbox_events
- worker_job_records where required

`household_routines.repeat_unit` is `weekly` for legacy anchor-plus-interval schedules
or `daily` for one occurrence per date. `interval_weeks` remains the weekly interval
field so existing routine rows and APIs stay compatible.

A user may belong to multiple Homes. Every Home-owned entity must be queried through an authorised Home context. Managed Child profiles do not receive adult login accounts by default.

## Personal app themes

- platform_themes, platform_theme_windows — environment-local platform configuration for registered seasonal themes
- user_theme_preferences — one row per person, never Home-owned
- user_seasonal_theme_states — a person's opt-out and welcome acknowledgement per (theme, season); environment-local, never Home-owned
- user_seasonal_welcome_acknowledgements — a person's add-only acknowledgements of reissued seasonal welcomes, per (theme, season, revision ≥ 1); environment-local, never Home-owned
- user_seasonal_enablement_grants — the people included in PCC's current one-time seasonal themes enablement action (at most one row per person); environment-local, never Home-owned

See [Personal app themes](app-themes.md).

## Household relationship and authority

`group_memberships.relationship` describes the person's place in a Home: Home Admin, Partner, Child, Extended Family or Friend. It is deliberately separate from `permission_profile`, capability overrides and explicitly shared resources. Code must authorize against central capabilities, never infer authority directly from a relationship label.

Home Admin is the full household-administration profile. Partner receives ordinary Calendar collaboration without household administration. Extended Family and Friend use explicit sharing. Child authority comes from a managed `child_profiles` record and restrictive permission switches. The final active Home Admin cannot be demoted or removed.

Migration `0006_household_relationships` maps legacy owner/administrator memberships to Home Admin. All other historical roles become `review_required`; personal relationships are not guessed. Existing memberships, invitations, Calendar data and feature overrides are preserved, and the migration has a downgrade path.

Managed Child profiles store an age band rather than a full date of birth and have explicit guardian assignments to active Home Admin or Partner memberships. They have no adult invitation or authentication identity. Permission, age-band, guardian and transition-review changes require confirmation, reason and audit. Anonymisation revokes access and replaces identifying account fields.

## Location Services

- `calendar_events.location_snapshot` (JSONB, nullable): the place chosen from search behind `location_text` — name, address, coordinates, coarse precision, provider, opaque provider reference, attribution source ids and selection time. Never a raw provider payload or query. Checked by a database constraint (object, approved provider, coordinates in range, at most 4 KiB).
- `calendar_event_exceptions.location_mode` (`inherit` | `replace` | `clear`, default `inherit`) and `location_snapshot`: how one recurring occurrence's location relates to its series (decision D-8). Legacy rows with a label read as `replace`. Constraints: `clear` carries neither label nor snapshot; `inherit` carries no snapshot.

See [Location Services](location-services.md) §8.
