# Layout and Navigation

## Desktop

Use the mock-up's rounded left navigation rail, calm top bar and spacious central Home layout on wide screens. Navigation is generated from the server module registry: Home, enabled released modules, Household members and Settings. Hidden modules never appear. Home Admins also receive the household Khaya Control Centre; this is separate from the restricted platform operator Control Centre.

On phones, use a safe-area-aware bottom bar with no more than five contextual destinations. Calendar uses Month, Week, Day and Agenda views, remembers the chosen view, and defaults small screens to Agenda when no preference exists. Day details and event forms are accessible bottom sheets.

## Presentation families

### Mobile/native

The mobile/native presentation is app-like, stacked, compact and touch-first.
It uses the warm header, safe-area-aware fixed bottom navigation, mobile FAB
clearance and bottom sheets/full-height sheets. It is the protected baseline and
must not receive desktop rails, wide canvases, horizontal scroll, zoomed-out
content or desktop breakpoint leakage.

### Tablet

Tablet is the adaptive bridge: retain touch-friendly controls while using two
columns, wider Calendar/planning surfaces and expanded navigation where useful.
Do not assume tablet is either a stretched phone or a reduced desktop.

### Desktop consumer web

Consumer desktop web should deliberately use available width through wider Home
composition, Calendar grids, multi-column layouts, keyboard/mouse-efficient
forms and desktop dialogs or side panels. It must not be a narrow phone-width
centre column inside a large blank viewport.

### PCC

PCC is a separate desktop-first administrative surface. Consumer mobile layout
and navigation rules do not govern PCC unless explicitly requested.

## Mobile

Use a warm branded header, stacked cards and a bottom navigation bar with a central quick-add action. Mobile must be designed natively rather than simply shrinking the desktop layout.

## One question per screen

Every screen answers exactly one question — Home: what matters today?
Calendar: what is happening? Family: who is in my home? Settings: what can I
change? If a screen needs several sentences to explain its purpose, redesign
it rather than document around the problem. Full rationale in
`visual-identity.md`.

## Home screen section invariants

**Around the House is a permanent Home capability, but its presentation is
responsive.** The underlying capability — the same shortcuts, the same
entitlement/permission rules, the same navigation targets — must always be
reachable; which surface presents it depends on layout:

- **Mobile/native:** render the Around the House Home card beneath the
  primary Home content sections, exactly as today.
- **Browser, 760 to 1279px** (the browser tablet/desktop shell — see
  `useDesktopShellActive` in `apps/web/components/use-desktop-shell.ts`,
  reusing the same `>=760px` breakpoint the dock's own CSS uses to appear):
  hide the Home card. The persistent Around the House dock is the one
  surface for these shortcuts there; showing both would duplicate the same
  actions on screen at once.
- **Browser, 1280px and wider** (the desktop layer — see
  `useWideDesktopShellActive` in the same file): the Home card stays hidden
  and the dock is hidden too. The left rail's Around the house group presents
  the destinations (Nudges, Meal plans, Lists, Wishlists, Driveway, Budget)
  and the header Add menu presents the create actions (Add event, Invite
  family). The native app never gets this layer, at any size.

In short: the card on mobile and native, the dock at 760 to 1279px in the
browser, the rail and Add menu at 1280px and wider in the browser.

The Home card, the dock and the rail are mutually exclusive *presentations*
of one capability, not independent features — hiding the card on desktop
must never mean removing, disabling or diverging the underlying capability
itself. The dock and the rail render one shared definition
(`apps/web/components/around-house-actions.ts`), so they cannot drift; the
mobile Home card must keep using the same entitlement checks, permission
checks and navigation targets. If one needs to change, check whether the
others should change identically before assuming they are unaffected.

Moving, duplicating, surfacing or exposing Around the House shortcuts
elsewhere in the product must not be interpreted as permission to remove the
capability from any surface, or to let the two surfaces drift onto different
rules, unless that is explicitly requested as a product requirement.

Changes to Home cards such as Nudges, Meals, Coming up, Today or other Home
content must preserve unrelated Home sections. When refactoring the Home
render tree, preserve Around the House and its existing entitlement/feature
visibility behaviour, permissions and invitation-related access rules,
navigation targets, and this mobile-card/desktop-dock responsive split unless
those are explicitly being changed. Do not replace the Home card with another
shortcut surface without an explicit requirement.

Home tests should protect the expected section structure and ordering on every
presentation (mobile card shown; 760 to 1279px card hidden and dock shown;
1280px and wider card and dock hidden and the rail group shown), rather than
only asserting the sections being actively modified.

The regression identified in `e62efdc` is an example of the failure mode this
rule guards against: Around the House was removed outright when its
shortcuts moved into a separate browser dock, and the tests were changed to
expect the card's absence on every layout, not just the desktop one where the
dock now covers it. Moving or adding a shortcut surface must not implicitly
remove the underlying capability from the layouts that still need their own
surface for it.

### Home in the desktop layer (browser, 1280px and wider)

The same Home sections, recomposed, plus four that exist only here
(`apps/web/app/home/home-desktop.tsx`): glance tiles in the hero (events
today, nudges due, items on household lists), This week (seven day tiles;
a day opens Calendar's Week view on it), Today's meals (every slot, from the
Meals card's own request; the Meals card is hidden here) and Household
lists. Today gains a "Now" line in the Home's timezone. The hero's content
is not centred with the card grid below it: the greeting, date, countdown
and family row sit at the module pages' side padding from the rail, and the
seasonal tree and glance tiles at the same padding from the right edge.
Rules:

- These sections and their requests (the week's events, the week-start
  preference, the household lists) exist only in the desktop layer: never
  below 1280px and never in the native app. Each Home asks once; crossing
  1280px again reuses the answer.
- Each section follows its module's release and plan: no section, tile or
  request for a module that is not released or not in the plan.
- Each fails on its own, with its own empty or error message, and never
  breaks Home. A glance tile whose count is unavailable is left out rather
  than showing a zero that might be wrong.

### Calendar in the desktop layer (browser, 1280px and wider)

Week and Day are a time grid: an all-day row (multi-day events as one bar
across their days), overlapping events side by side, and a "now" line on
today. Month keeps its bars (multi-day events wrap at each week row) and shows
up to four lanes a day before "+N more"; touch swiping still changes the month
(a 13" iPad Pro in landscape). A 360px side panel stays in view while the
page scrolls: the selected event's details (Edit opens the released edit
sheet) or the selected day, then the Who and Calendars filters, which drive
the same filters as the toolbar and the Calendars sheet. Left and Right move
the period only while the grid has focus; there are no single-key shortcuts
(WCAG 2.1.4). An event opened at 1280px shows in the panel; if the window
narrows, it shows as its sheet, so nothing open is lost. The floating Add
button is hidden here, as on Nudges, because it would sit over the panel; the
toolbar's Add event and the panel's "Add event on …" take its place. Each
Month day has its own "+" (named "Add event on" and the date), shown while the
day is hovered or has keyboard focus; choosing the day selects it rather than
adding, so the "+" is its own tab stop straight after its day. With a mouse or
trackpad an event's details show in the panel and Add event is a two-column
dialog; a touch screen at this width keeps the event's sheet and the released
Add event sheet.

### Nudges, Meal plans, Lists and Wishlists in the desktop layer (browser, 1280px and wider)

- Nudges: the side column (Quick add, Categories, Nudge settings) is 360px.
  With a mouse or trackpad, a card's Edit and Delete sit at its right and show
  while the card is hovered or has focus; they stay in the tab order. A touch
  screen keeps the strip along the bottom of each card. The grouping (Overdue,
  Today, Upcoming, Completed, Later, then by category) is the released one.
- Meal plans: opens on the week (the Day/Week toggle still chooses, and a
  choice is kept across 1280px) as a grid of seven days by Breakfast, Lunch
  and Dinner, with "x of 21 meals planned", from the same week request the
  Week view already makes. A planned cell opens its meal; an empty one opens
  Add meal for that day and meal. A meal's name wraps only at its spaces; a
  word too long for its cell ends in an ellipsis, and the full name is the
  cell's tooltip and accessible name. The side column (Quick add, Shopping
  list, Family favourites) sits below the week from 1280 to 1439px and beside
  it, 360px, from 1440px. Family favourites are the existing saved-meals
  request (favourites only), made once per visit and Home, in the browser at
  1280px and wider, only while the Plan tab shows the side column; if it
  fails the section is not shown. A favourite opens the existing Plan this
  meal sheet.
- Lists and Wishlists: master-detail, the index in a 360px column and the open
  list or wishlist beside it, in the URL (see frontend-standards.md). With
  nothing chosen, the first one shown opens, without changing the URL (so arriving never navigates again after the page has loaded). Lists' New list moves into the
  heading, in place of its art, side tools and floating Add. Wishlists keeps
  its own sections (My wishlists, Home wishlists, Shared with me), because a
  member can keep several wishlists, each with its own occasion and sharing.
- Below 1280px and in the native app, these pages are as released, including
  their empty, loading and error states.

### Family, Driveway, Budget and More in the desktop layer (browser, 1280px and wider)

- Family: the member cards lead, four to a row at 1440px, each with the
  member's relationship, this week's events, reminders due and colour (the
  same data and figures as below 1280px), then an Invite someone tile; Invite
  family sits in the heading. Today with the family and Our week sit side by
  side below, then the chat preview. The member strip, Quick add and the art
  give way to the cards and the heading button. A card still opens Manage
  members; a per-member calendar would need a new Calendar link.
- Driveway, Budget and More: the desktop frame only, the same 1320px width
  and side padding as the other module pages. Their content, actions and
  forms are unchanged. Driveway keeps its own overview columns and its narrow
  nudge form; More lays its groups out in two columns.
- Below 1280px and in the native app, these pages are as released.

### Scope protection for Home changes

When a task explicitly scopes changes to particular Home cards or sections,
all other Home sections are protected and must remain unchanged unless the
requirement says otherwise.

## Terminology

The main screen is Home. Do not use Dashboard, Workspace, Overview or Control Panel. Avoid tenant, RBAC, module and group ID in user-facing copy. Prefer "Your family" over "Household members" and "Manage your home" over "Control Centre" in household-facing copy — see `tone-and-copy.md`.
