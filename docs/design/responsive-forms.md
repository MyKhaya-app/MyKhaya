# Responsive form typography and layout

Which size each sheet has, how the wide layouts work, and the evidence. The
rules to follow are the mandatory standard,
[Responsive sheets](../engineering/frontend-standards.md#responsive-sheets). The
form primitives are in [Forms](forms.md).

| Checkpoint | Scope | Status |
|---|---|---|
| CP1 | DEV comparison with text enlargement refused | Done. Confirmed by the Owner on the Duo's inner screen, web build `a19cdfb`. Its tools have been removed. |
| CP2 | Permanent text size correction | On `dev`, `41a41818`. |
| CP3 | Reusable sheet sizes | On `dev`, `e8bcae7f`. |
| CP4 | Calendar, the reference | On `dev`, `8d1bdd9a`. The Owner reports that it looks significantly better. |
| CP5 | Every other consumer sheet | Approved by the Owner, 16 December 2026. Device acceptance outstanding. |
| CP6 | The mandatory standard | As CP5. |

## Text size

Some web views enlarge the text of wide blocks by themselves. On the Duo's
inner screen that made a full-width label larger than the sheet's title, and
larger than a narrow label beside it.

Every sheet with a `size`, and any sheet that holds a form
(`.bottom-sheet:is([data-size], :has(.form-layout))` in
`apps/web/app/styles.css`), sets `-webkit-text-size-adjust: 100%` and
`text-size-adjust: 100%`. Everything in the sheet inherits it. Pages are not
changed.

- **Never use `none`.** `100%` refuses only the automatic enlargement. WebKit
  still multiplies it by the person's own text zoom, and Android's WebView
  applies the system font size separately (both read in their public source,
  16 December 2026; the devices' versions may differ).
- **Keep the `autoprefixer: ignore next` comment.** Without it the production
  build removes the `-webkit-` property, the only one iPhone and iPad know,
  and Chromium tests still pass. `e2e/location-suggestions-panel.spec.ts` checks
  the stylesheet that is really served.

**Evidence from a device.** Owner's readings, iPhone Duo inner screen, web build
`a19cdfb`:

| Text | Before | With `100%` |
|---|---|---|
| Sheet / page enlargement | x1.57 / x1.00 | x1.00 / x1.00 |
| Full-width label | 20px | 13.2px |
| Narrow label | 13.2px | 13.2px |
| Section heading | 22px | 15px |
| Member name | 19px | 13.2px |

That was the DEV comparison. No iPad, Android or iPhone landscape reading was
taken. The cause is very likely WebKit's text autosizing for small-screen
devices, whose public source explains each reading; on large screens WebKit uses
another method.

## Sheet sizes

`size` sets the widest a sheet may be: `compact` 30rem, `standard` 44rem, `wide`
68rem.

| Module | `compact` | `standard` | `wide` |
|---|---|---|---|
| Calendar | Which repeats to change or delete, Delete Calendar Tag | Copy event, the day, Calendars, Tags, Manage sharing | Add event, Edit event, an event's details |
| Nudges | Add menu, Choose category, Delete MOT reminder | To-do, Manage categories | Routine, Reminder |
| Meal Plans | Add menu, Import recipe, Plan this meal, meal actions, Copy previous week | Planned meal and its details, Add ingredients to list | Saved meal and its details |
| Lists | Rename, list and section actions, move to another scope | New list, template, Edit item | |
| Wishlists | Wishlist actions | New and Edit wishlist, Add and Edit item, all sharing steps | |
| Budget | Add menu, category, notes, planned and actual amounts, Set up next month, settings pickers, partner sharing, confirmations | Income, spending, fixed and variable items and their details | |
| Driveway | Remove vehicle, vehicle photo | Add reminder | |
| Profile, Home and account | Profile menu, Switch Home, profile photo | | |
| Shared | Notification permission, seasonal welcome, privacy notice, Close support ticket | | |

**Roomy.** A sheet is roomy when it is at least 40rem (600px) wide, and at least
66 characters wide in the person's own text size. Only a roomy sheet changes:

- its title is 18px instead of 15.75px;
- a `FormRow` with `whenRoomy` puts its fields side by side. Until then the row
  does nothing, so the one-column form is the released one;
- `.member-list` shows two people per row, each at least 46px tall;
- Save and Cancel keep their order and sit together on the right.

**What decides.** The sheet's own width, through a container query. One media
query leaves out a phone on its side, which can be as wide as the Duo: below
521px tall in both the window and the screen, sizes do nothing and the sheet
stays as released. The screen is asked as well because an Android tablet's
keyboard shortens the window, and a form must not change shape while someone
types in it.

**Desktop.** With a mouse and a window of 760px or more, a sheet is a centred
dialog without the drag handle. Touch screens keep the bottom sheet.

**Outside this standard:**

| What | Why |
|---|---|
| Notifications tray (`size={null}`) | A popover attached to its bell, 380px wide from 768px up. It keeps out of the side safe areas like every sheet |
| Account menu on desktop | A popover attached to the avatar |
| Billing's Manage plan | Its own dialog, up to 600px, inside the payment flow, which is not a presentation change |
| Forms on a page (Driveway details, Members invitation, Support, Notification preferences, Add a Home calendar) | Not sheets. They use the page's own width and the same primitives |
| Face ID and Touch ID offer, sign-in, MFA and re-authentication | Credential handling: see [Coverage and exceptions](forms.md#coverage-and-exceptions) |
| Platform Control Centre | Its own design |

## Calendar, the reference

Add event, Edit event and an event's read-only details use `size="wide"`. The
two forms:

| Sheet | Layout |
|---|---|
| Phone, Duo outer screen, narrow split view, enlarged text | One column, as released |
| Roomy (Duo inner screen, iPad and Android tablet in portrait) | Date, Start and End on one row; two people per row; Calendar beside Calendar Tag |
| About 900px or more (tablets in landscape, desktop) | As above, with When beside People, and Start and End under the date |

Title, Location and the "Reminder, repeat and notes" section are full width.
A multi-day event puts Starts beside Ends, with the times underneath.

**Details.** The same sheet, so pressing Edit or Cancel changes neither its
place, its size nor its text sizes. They are information, not a form with its
fields switched off. In a roomy sheet two people share a row, and so do the
short facts; the date, location, notes, history and actions keep the full width.

**Long names.** At every width a member's whole name is shown, wrapping onto
more lines, and the row grows with it.

| Screen | Sheet width | Add event height | Hidden |
|---|---|---|---|
| Duo inner 951x740 | 720 → 858 | 1,028 → 734 | 547 → 252 |
| iPad portrait 820x1180 | 720 → 820 | 1,028 → 734 | 398 → 103 |
| iPad landscape 1180x820 | 720 → 1,020 | 1,028 → 633 | 496 → 101 |
| Desktop 1440x900 | 720 → 1,020 | 1,024 → 630 | 402 → 0 |

Every phone measured the same before and after.

## Other modules

Most forms already paired their fields, and only needed the right size. These
gained a wide layout, with the same fields in the same order:

| Form | In a roomy sheet |
|---|---|
| Reminder | Title beside Notes. From about 900px, Who beside When |
| Routine | Title beside Description, Remind beside Starts and Ends, and the two settings beside each other |
| Saved meal | Ingredients two to a row; photo link beside tags |
| Saved meal details | Ingredients beside the method |
| Planned meal | Date beside Meal and Time |
| Copy event | Each date beside its times |
| New list | Template beside scope |

Reminder and Routine use `fullHeight="phone"`: full height on a phone, and as
tall as their content elsewhere.

Sheet size in pixels, measured on the audit's screenshots. A height of about 650
on the Duo, or 790 on the desktop, is the most a sheet may have there, so its
form scrolls.

| Sheet | Duo inner 900x740 | Desktop 1440x900 |
|---|---|---|
| New reminder | 720x650 → 807x650 | 720x790 → 1,020x485 |
| New routine | 720x650 → 807x650 | 720x790 → 1,020x765 |
| Saved meal | 720x650 → 807x650 | 720x790 → 1,020x790 |
| Planned meal | 720x650 → 660x630 | 720x715 → 660x615 |
| To-do | 720x580 → 660x520 | 720x575 → 660x565 |
| List actions | 720x195 → 450x195 | 720x195 → 450x185 |

### Validation (local, 16 December 2026)

**Simulated devices; not device evidence.**

| Check | Result |
|---|---|
| `e2e/sheet-sizes.spec.ts`, `event-form-layout.spec.ts` and `location-suggestions-panel.spec.ts`, in Chromium, desktop WebKit and iPhone 13 WebKit | 1,087 passed, 53 skipped (tests for another input type or engine), 0 failed. Includes the Christmas theme |
| Unit tests, ESLint, typecheck, production build | 3,212 passed, 14 skipped, 0 failed; clean |
| Layout harness | 348 states, 0 failing; 18 inspector self-tests, 0 failing |
| Signed-in responsive audit, full, against the released `8d1bdd9a` with the same script, stack and data | 1,408 states in both, none untested. Released: 1,391 passed, 17 failed. New: 1,392 passed, 16 failed |
| Every phone screenshot of the two audits, compared pixel by pixel (320 to 430px, iPhone landscape, Duo outer) | 768 compared. Only two things changed: About lost its diagnostics row, and the notifications tray moved out of the safe area in landscape |
| Signed-in specs `mobile-header` and `calendar-edit-bottom-sheet`, synthetic account | Passed, as on the released version |

The audit's lookups were repaired first: it now finds the current Add button,
opens menus, pickers and confirmations, and waits when sign-in is refused. The one
state that differs is the notifications tray on the Duo's inner screen, which was
a defect and is fixed. The 16 remaining failures are in both versions, come from
three causes, and are recorded as RD-01 to RD-03 in
[test debt](../engineering/test-debt.md#responsive-defects-register-recorded-2026-12-16).

Chromium enlarges text only when told to and desktop WebKit never does, so no
simulated browser proves the iPhone or iPad result.

## Still to check on devices

[Native UI acceptance checklist](../engineering/native-ui-acceptance.md#sheets-and-forms).
