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

### Browser breakpoints

The consumer browser shell has two layers above the phone baseline. Neither
ever applies inside the native app, at any size.

| Layer | When | JS | CSS |
|---|---|---|---|
| Tablet/desktop shell | Browser, 760px and wider | `useDesktopShellActive()` | `@media (min-width: 760px)` under `.app-shell:not(.native-shell-app)` |
| Desktop layer | Browser, 1280px and wider | `useWideDesktopShellActive()` | The "Desktop web (>=1280px, browser only)" section at the end of `app/styles.css` |

The desktop layer only adds: no rule elsewhere targets 1280px, every rule in
its section is inside `@media (min-width: 1280px)` and scoped to
`.app-shell:not(.native-shell-app)`, and nothing below 1280px or in the native
app changes (`styles-desktop-web.test.ts`). Crossing 1279/1280px, by a window
resize or a 13" iPad Pro rotating, changes presentation only: use the hook or
CSS to show and hide, never to mount or unmount something that holds state,
so an open sheet keeps its draft and a page does not load its data again
(`e2e/desktop-web-shell.spec.ts`).

A touch screen at 1280px and wider (a 13" iPad Pro in landscape, an Android
tablet in landscape) gets the desktop layout but keeps the released forms,
sheets and always-visible row actions. Anything meant for a mouse or trackpad
only (the two-column Add event dialog, an event's details in Calendar's side
panel, actions shown on hover) is additionally gated by
`(hover: hover) and (pointer: fine)`: `useFinePointer()` in JS, or a
`@media (min-width: 1280px) and (hover: hover) and (pointer: fine)` block in
the same CSS section. A wider step inside the layer uses
`@media (min-width: 1440px)` in the same section; no other queries are
allowed there (`styles-desktop-web.test.ts`).

A module page can be opened at its create form with `?create=` (`event`,
`reminder`, `routine`, `todo` or `meal`; anything else is ignored), through
`useCreateIntent` in `components/use-create-intent.ts`. It runs only the
page's own Add action, under the page's own permission and plan gates, once,
and then removes the parameter with `router.replace`.

Calendar opens on a view and day given in its URL (`?view=week&date=2026-12-17`,
`linkedCalendarView` in `app/calendar/calendar-utils.ts`), as Home's This week
links do. An unknown view or an impossible date is ignored, and the link never
changes the person's saved view.

In the desktop layer, Lists and Wishlists show the open item beside their
index, chosen in the URL (`/lists?list=<id>`, `/wish-lists?wishlist=<id>`),
through `useDeskSelection` in `components/use-desk-selection.ts`: choosing a
row adds a history entry, so Back returns to the previous one. Below 1280px
and in the native app the rows link to the item's own page as released, and
arriving at `?list=` or `?wishlist=` goes there. The item's own page
(`/lists/<id>`, `/wish-lists/<id>`) keeps working everywhere. An id that is
not a server id is ignored. The detail is one component in either frame
(`DetailFrame` in `components/detail-frame.tsx`), so its requests, sheets and
rules (a wishlist owner never sees reservations) are the same.

## Shared form layout

Build forms from the shared primitives in `components/form-layout.tsx`
(`FormSheet`, `FormLayout`, `FormSection`, `FormRow`, `FormField`,
`FormActions`) rather than bespoke grids. They contain every control within
its parent at every width, including WebKit's native date/time controls. See
[forms](../design/forms.md) for usage, anti-patterns and the layout harness.

### Responsive sheets

**Mandatory** for every consumer form, dialog, menu and picker shown in a sheet.
`size` is a required property of `FormSheet` and `BottomSheet`, so a sheet
without one fails the type check. Which size each sheet has, the measurements
and the reasons are in [Responsive forms](../design/responsive-forms.md).
The Platform Control Centre is not covered.

**Size.** Choose by what the sheet holds, never by device. If unsure between
two, take the smaller.

| `size` | Widest | Use it for |
|---|---|---|
| `compact` | 30rem (450px) | A question, confirmation, menu or picker, or a form of one or two short fields |
| `standard` | 44rem (660px) | An ordinary form, a list to manage, or the details of one thing |
| `wide` | 68rem (1,020px) | A form that is long enough to scroll on a tablet and has fields that can share rows |

- Views that replace each other in one sheet, or that one action moves between
  (details and Edit, a form and its result), use the same size.
- `size={null}` is only for the notifications tray, which hangs from its bell.
  A test allows no other.

**Mobile first.**

- Build the one-column phone form first. It is the protected baseline, in
  portrait and landscape: a size must change nothing on a phone.
- Use `fullHeight` only for a form that fills a phone. Use
  `fullHeight="phone"` when it is short once it is wide, so that a large screen
  shows no empty half.

**Columns.**

- Put fields side by side with `FormRow whenRoomy`. It does nothing until the
  sheet is roomy: at least 40rem wide, and 66 characters wide in the person's
  own text size.
- Pair fields that belong together. Keep titles, locations and long text full
  width, and start and end times beside each other.
- Give `minColumnWidth` for what the row holds (see
  [Grouping fields](../design/forms.md#grouping-fields)), so that it stacks
  before anything is cut off.
- Never change the order of fields to fill a gap. Reading order, Tab order and
  the order in the markup are the same.
- Do not widen a single column: use a smaller size instead.

**Tablets, foldables and desktop.**

- Layout follows the sheet's own width. No device names, user-agent checks or
  per-module breakpoints.
- Rotating, folding, unfolding, split screen and resizing must keep every typed
  value and the focused field. Change the layout with CSS, never by rendering a
  different form.
- On touch screens a sheet stays at the bottom. With a mouse and room around it,
  it is a centred dialog. Do not build a separate desktop dialog.

**Text and spacing.**

- A sheet is drawn at its stylesheet text sizes at every width; only its title
  grows, from 15.75px to 18px, when it is roomy.
- Do not add `text-size-adjust` elsewhere, and never set it to `none`.
- Text fields are at least 16px on touch screens, so that iOS does not zoom.
- Use the shared spacing: 1rem between sections, 0.75rem between fields, 1.25rem
  between columns. Do not set a form's own gaps.

**Keyboard and safe areas.**

- `BottomSheet` keeps the footer above the on-screen keyboard and the sheet out
  of the side safe areas. Do not position anything in a form by the window's
  height or add your own insets.
- Opening a keyboard must not change the layout.
- A sheet is a containment root: do not render a `position: fixed` element, or
  another sheet, inside it.

**Accessibility.**

- Touch targets are at least 44 by 44px at every width.
- Enlarged text, up to 200% browser zoom, must keep working: nothing cut off, no
  sideways scrolling, and back to one column when there is no room.
- Long names and values wrap. They are never cut off without another way to
  read them.
- Focus stays in the sheet, Escape and the Android back button close it, and
  Cancel is in the footer.

**Acceptance.** A new or changed sheet is done when:

1. its states are in the responsive audit, or in its **popups** section for a
   menu or confirmation, and pass at all 11 sizes;
2. phone screenshots match the previous release, or the Owner has approved the
   difference;
3. it has been checked on real devices with the
   [acceptance checklist](native-ui-acceptance.md#sheets-and-forms): a standard
   iPhone in both orientations, both Duo screens, an iPad in both orientations,
   and an Android phone. A browser result is never recorded as a device result.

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
icon-only 44px circles stacked on the rail's centre line above the rail (Back
below Add). The column reserves their room (`--native-action-reserve`, set from
the actions the dock renders), so the tools or pill above never cover them;
`e2e/native-right-column.spec.ts` measures this on every column layout. A
module never places its own control in the column: it registers its action
here, and anything new that must live in the column is added to the shared
reserve in `app/styles.css`, keeping the 12px `--native-rail-gap` and 44×44px
targets, never a page- or device-specific offset. Page tests render through `renderWithConsumerActions()`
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
