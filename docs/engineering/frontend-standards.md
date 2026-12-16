# Frontend Standards

- Use Next.js App Router and strict TypeScript.
- Use generated API clients and explicit response models.
- Use central design tokens; never scatter raw brand colours.
- Components must be accessible, responsive and keyboard usable.
- Authentication secrets must not be stored in browser localStorage.
- Protected routes do not replace API authorisation.
- Avoid generic dashboard templates and third-party design systems that conflict with the approved design.
- Implement loading, empty, success and failure states deliberately.
- Do not use broad CSP exceptions to fix implementation problems.
- Test critical journeys with Playwright.

## Hybrid presentation contract

MyKhaya has one shared frontend with separate presentation families. Mobile and
native are fixed, app-like and touch-first. Browser/tablet/desktop is adaptive,
spacious and must use available width intentionally. Desktop must not remain a
phone-width centred column, and mobile must not inherit desktop geometry.

Use mobile/base CSS as the protected baseline, then add scoped `min-width`
enhancements for wider screens. Keep business logic, API access, authentication,
permissions, entitlements, domain state and mutations shared. Presentation-
specific wrappers, grids, dialogs and panels are acceptable when they do not
duplicate business logic.

Use `isNativeShell()` and `nativePlatform()` from
`components/native-runtime.ts` for genuinely native behaviour. Use viewport and
media queries for layout. Both modes must be verified, including phone,
tablet and desktop widths; physical iPhone review remains required where the
native shell can be affected. PCC remains separate and desktop-first.

## Shared form layout

Build forms from the shared primitives in `components/form-layout.tsx`
(`FormSheet`, `FormLayout`, `FormSection`, `FormRow`, `FormField`,
`FormActions`) rather than bespoke grids. They contain every control within
its parent at every width, including WebKit's native date/time controls. See
[forms](../design/forms.md) for usage, anti-patterns and the layout harness.

### Responsive sheets

The standard for every new consumer form or dialog in a sheet. Details and
examples: [Responsive forms](../design/responsive-forms.md).

- **Size.** Give the sheet a `size` by its content: `compact` for a question or
  confirmation, `standard` for an ordinary form, `wide` for a long form whose
  fields share rows.
- **Phone first.** Build the one-column form, then mark the rows that a wide
  sheet may put side by side with `whenRoomy`. On a phone, in either
  orientation, a size changes nothing.
- **Width, not device.** Layout follows the sheet's own width. No device names,
  user-agent checks or per-module breakpoints.
- **Text.** A sheet is drawn at its stylesheet text sizes at every width. Do not
  add `text-size-adjust` elsewhere, and never set it to `none`. Enlarged text
  and browser zoom must keep working, and return the form to one column when it
  no longer fits.
- **Existing sheets** outside Calendar's event sheets keep no `size` until the
  Owner has accepted the Calendar pilot on devices.

The production build drops vendor prefixes it thinks are out of date, including
ones iOS still needs. After adding one, check the built CSS, not only the
source or a Chromium test.

## Shared module controls

Reuse established MyKhaya interaction patterns across modules. Segmented
selectors use the shared `.rr-segmented` container and `.rr-segment` buttons,
with the appropriate active-state class. A module's primary create action is
registered with `useConsumerPrimaryAction()` and drawn by the shell's shared
`ConsumerActionDock` (`components/consumer-action-dock.tsx`), which owns its
placement, bottom-navigation and safe-area clearance; modules never render
their own floating Add button. The registered action must be a stable
reference (memoised with `useMemo`), or registration loops on every render.
On phones the dock is one bottom action row above the navigation: Back (iOS
shell only; Android keeps its system Back) at bottom-left, Add at
bottom-right, on the same line and at one compact circular size, each keeping
its side when the other is absent. The visible label is always `Add`; the
action's `label` (for example "Add vehicle") is its accessible name and
tooltip only. On the iPhone Duo / iPad right-hand column the same buttons are
icon-only rail controls instead. Page tests render through `renderWithConsumerActions()`
(`components/consumer-action-dock.testing.tsx`), which composes the page with
the provider and dock the way `AppShell` does. Do not introduce an inline
module-specific `+ New` variant when the module has a single primary creation
flow; preserve the existing search, content width, and module-specific content
around these shared controls.

## Unresolved authorisation and entitlement state

Asynchronous state that decides what a user may see (session, role, plan,
entitlements, feature settings, current Home) is modelled as
`loading | ready | error` (`apps/web/components/resolvable.ts`), never as a
boolean whose initial value means "allowed" or "denied".

`UNKNOWN → RESOLVING → RESOLVED → RENDER`; never `ASSUME → RENDER → FETCH → CORRECT`.

- Render the stable shell immediately; show a same-sized skeleton/placeholder
  (not a full-screen spinner) for unresolved sensitive content.
- Consumer plan/feature state comes from `useHomeAccess()`
  (`components/home-access.tsx`): one per-Home cached resolution shared by nav,
  dock, More and Home. Do not add new per-page `billingStatus`/`featureMatrix`
  fetches with `useState(false)` defaults.
- PCC session state comes from `usePlatformSession()`
  (`components/platform-session.ts`); `PlatformShell` renders nothing
  privileged until it is `authenticated`.
- Gate before render; do not render protected content and redirect from
  `useEffect` afterwards. Client-side gating is presentation only — the API
  remains the authorisation boundary.
- PCC: `middleware.ts` redirects a request with no `mk_admin_session` cookie to
  `/login` before any PCC route renders (presence-only, when Fetch-Metadata shows
  the cookie would have been sent); the client gate covers expired cookies. SSR
  output for PCC routes must contain only the neutral gate, never the shell.
- `e2e/auth-state-flicker.spec.ts` guards this with delayed mocked APIs and a
  MutationObserver.

### Follow-up (not yet done)

- Physical iPhone / native-shell validation of the new startup and nav states.
- Cold-load layout shift (Home sections, Family tab); consider persisting the
  last-known plan per Home.
- Migrate remaining feature pages (Calendar, Lists, Driveway, Meal Plans,
  Wishlists, Nudges, Members, and the Home dashboard's own matrix, `api.me`
  and meal-card fetches) onto `useHomeAccess()` where useful.
- Call `HomeAccessProvider.refresh()` after checkout and complimentary-plan
  changes.
