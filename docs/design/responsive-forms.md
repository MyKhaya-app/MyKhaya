# Responsive form typography and layout

A workstream of its own, separate from
[Location Services](../architecture/location-services.md). The current form
rules stay in [Forms](forms.md) until Phase 2 changes them.

| Phase | Scope | Status |
|---|---|---|
| 1 | DEV readings on any open form sheet | In web build `da00fc1`. The Duo's inner screen has been read. |
| CP1 | DEV comparison with text enlargement refused | Implemented and validated locally, 16 December 2026. Not deployed. Waits for the Owner's device comparison. |
| CP2 | Permanent correction of the enlargement | Not started. Needs the CP1 result. |
| CP3 to CP6 | Wide-sheet layout (Phase 2 below), Calendar pilot, other modules, standards | Approved in principle. Not started. |

## Why

On the Duo's inner screen and iPad, the Owner sees field labels and values
larger than the sheet title, oversized member rows, and wasted width.

**Confirmed in simulated browsers** (Chromium, and desktop WebKit for Add
event; the same on every phone, Duo and tablet size):

| Element | Size on touch screens |
|---|---|
| Sheet title | 15.8px, weight 700 |
| Section heading | 15px, weight 700 |
| Field label, member name | 13.2px |
| Field text | 16px, weight 700 (16px is required: iOS zooms smaller fields) |
| Member row | 52px tall, one person per row at any width |

- The title is smaller than the field text.
- Sheets grow to 720px wide, but their contents stay in one stretched column.

**Measured on a device** (Owner's readings, Duo inner screen, web build
`da00fc1`, form 681px wide, page scale 1.00):

| Text | Stylesheet | Device |
|---|---|---|
| Sheet title | 15.75px | 15.8px |
| Full-width label | 13.2px | **20px** |
| Narrow label | 13.2px | 13.2px |
| Member name | 13.2px | **19px** |
| Field text | 16px | 16px |
| Suggestion name | 15px | **20px** |
| Suggestion address | 12.2px | **19px** |
| Save button | 15px | 15px |
| Hidden sample in the sheet / on the page | | **x1.45** / x1.00 |

## Cause

**Confirmed:** the web view enlarges the text. The stylesheet, root text size
and page scale are right, the enlargement depends on width, and a sample that
refuses it is not enlarged. The app sets no `text-size-adjust` anywhere, so
the web view is free to do this.

**Very likely, to be confirmed by CP1:** this is WebKit's text autosizing for
small-screen devices. Its public source (main branch, read 16 December 2026;
the device's version may differ) explains each reading:

| WebKit's rule | What it explains |
|---|---|
| Only blocks wider than the screen width it uses are enlarged | Full-width labels grow, narrow ones do not |
| Sizes are rounded to whole pixels | 19px and 20px |
| Text in `input` and `textarea` is never enlarged | Field text stays 16px |
| A text style used only once on the page is left alone | The sheet title stays 15.8px |
| Fixed-height boxes are skipped, but only those inside the part being laid out again | The page, inside the fixed-height native shell, stays x1.00 while a sheet laid out on its own does not |
| Only text whose `text-size-adjust` is `auto` is enlarged | `100%` should stop it |

**Not established: iPad.** WebKit uses a different method on large-screen
devices, so the iPad may not be enlarging text at all. It needs its own
reading.

## CP1: comparing on a device

With **Keyboard readings** on, every open form sheet also has a **Compare
text** button. It sets `-webkit-text-size-adjust: 100%` and
`text-size-adjust: 100%` on that sheet, which its contents inherit, including
the location suggestions. Nothing outside the sheet changes.

- Off whenever a form opens, and never remembered.
- Switching it either way keeps the draft, the focused field and the
  suggestions, and sends no search.
- The `text adjust` line says which state a screenshot shows: `auto` or
  `100%`.
- While it is on, the app's text styles do change. That is its purpose, and
  the only exception to the limits below.

**It works if**, with the button on: both labels read 13.2, member names 13.2,
suggestion names 15.0 and addresses 12.2, and the INFERRED line reads
`sheet x1.00`. Nothing should change on a standard iPhone in portrait.

**To check before CP2 makes it permanent:**

- **Enlarged text must still work.** In WebKit's source, `100%` is still
  multiplied by the person's own text zoom. Confirm on devices with Safari's
  page text size, and on Android with a larger system font size, where the
  web view may treat a set percentage differently.
- **iPhone landscape** is also wide, so its forms may be enlarged today. A
  correction would then change them too, back to the intended sizes.

**Validation (local, 16 December 2026). Simulated devices; not device evidence.**
With Chromium told to enlarge text by 125%, the button returned the labels,
suggestion names and addresses to their stylesheet sizes while the page stayed
enlarged, and switching it off restored every size. Desktop WebKit does not
enlarge text, so there only the draft, focus and suggestions were checked.

| Check | Result |
|---|---|
| `e2e/location-suggestions-panel.spec.ts`, in Chromium, desktop WebKit and iPhone 13 WebKit | 640 passed, 5 skipped, 0 failed |
| Unit tests, ESLint, typecheck, production build | 3,215 passed, 14 skipped, 0 failed; clean |
| Layout harness | 314 states, 0 failing; 18 inspector self-tests, 0 failing |
| Stable (production channel) build with the switch already stored as on, Add and Edit event | No button, readings or samples in any of the three browsers, and no commit in the bundle |

## Phase 1: DEV readings

The "Keyboard readings" switch in About now also covers every `BottomSheet`
that holds a form (`FormLayout`). No keyboard, focus or location suggestions
are needed. Page forms are not covered. The code is `startFormReadings` in
`apps/web/components/keyboard-readings.ts`.

**Limits, unchanged:** development builds only, off by default, sizes only,
never any text from the form, nothing stored but the switch, nothing sent. The
readings change no styles in the app and let taps through. Only the Compare
text button takes taps.

| Line | Meaning |
|---|---|
| `web`, `layout`, `visual`, `pixel ratio` | Build, viewport, page scale and root text size. Left out while the location readings show them. |
| `shell` | The active native layout classes |
| `text adjust` | The sheet's `text-size-adjust`: `auto` as released, `100%` while comparing |
| `sheet`, `body`, `form` | Width and height. `body` is the visible scrolling area and `form` the whole form. |
| `title`, `section`, `label`, `member`, `button` | `w` width, `css` computed text size and line height, `drawn` height of the first line as drawn, `box` element height, `x` drawn width over the width its computed font should give |
| `label` twice | The widest and the narrowest label, when they differ |
| `text`, `date`, `select` | As above, but a control's own text cannot be measured. `inner` is the height it has for text, which grows with the text unless the control has a fixed height, as dates do. |
| `row` | Width and height of the first member row |
| INFERRED | Hidden samples, one inside the sheet and one on the page, drawn with the page's setting and with enlargement refused |

**How to read it.** Compare `css` with the table above, as well as `x`:

| Reading | Means |
|---|---|
| `css` above the stylesheet's size, or `x` of 1.03 or more | The web view enlarges the app's text |
| The wide `label` enlarged and the narrow one not | Enlargement by block width |
| Every line at its stylesheet size and `x1.00` | No enlargement: look at scale, Display Zoom or layout |

Some engines, Chromium among them, report the enlarged size as the computed
one, so `x` alone is not enough.

How to collect them:
[Native UI acceptance checklist](../engineering/native-ui-acceptance.md#text-size-readings-development-builds).

**Validation (local, 16 December 2026). Simulated devices; not device evidence.**

| Check | Result |
|---|---|
| `e2e/location-suggestions-panel.spec.ts`, in Chromium, desktop WebKit and iPhone 13 WebKit, including the new form readings tests | 634 passed, 5 skipped (tests for another input type or engine), 0 failed |
| With the readings on, every text size, position and size in the event sheet is the same as with them off | Passed in all three |
| Text enlargement forced to 125% in Chromium | Reported. Desktop WebKit cannot refuse enlargement and says "cannot tell here" |
| Stable (production channel) build with the switch already stored as on, Add and Edit event | No readings or samples in any of the three, and no commit in the bundle |
| Unit tests, ESLint, typecheck, production build | 3,214 passed, 14 skipped, 0 failed; clean |
| Layout harness | 314 states, 0 failing; 18 inspector self-tests, 0 failing |

Tested in a browser on Calendar's Add and Edit event only. Other modules' form
sheets use the same `BottomSheet`.

## Phase 2: agreed direction

Subject to the device findings, with Calendar as the pilot:

- Related fields share a row where the sheet has room, and return to one
  column where it does not. This follows the container's width, never a
  device name.
- The sheet title is 18px on wide sheets only. Phone titles do not change.
- Existing mobile forms, including iPhone landscape, do not change.
- Tab order, accessibility, enlarged text and keyboard behaviour are kept.
- No global change to text autosizing.
