# Responsive form typography and layout

A workstream of its own, separate from
[Location Services](../architecture/location-services.md). The current form
rules stay in [Forms](forms.md) until Phase 2 changes them.

| Phase | Scope | Status |
|---|---|---|
| 1 | DEV readings on any open form sheet | Implemented and validated locally, 16 December 2026. Not deployed. No device has been read yet. |
| 2 | Wide-sheet layout, Calendar first | Approved in principle. Waits for the Owner's review of the device readings. Not started. |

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

**Not established:** why labels look larger than the title on a device. The
stylesheet draws them smaller. WebKit can enlarge text in blocks wider than a
reference screen width, which would fit. However, its current public source
skips content inside a fixed-height box, and the native shell and full-height
sheets are both fixed-height. The iPad may have a different cause. The
readings are there to settle this.

## Phase 1: DEV readings

The "Keyboard readings" switch in About now also covers every `BottomSheet`
that holds a form (`FormLayout`). No keyboard, focus or location suggestions
are needed. Page forms are not covered. The code is `startFormReadings` in
`apps/web/components/keyboard-readings.ts`.

**Limits, unchanged:** development builds only, off by default, sizes only,
never any text from the form, nothing stored but the switch, nothing sent. The
readings change no styles in the app and let taps through.

| Line | Meaning |
|---|---|
| `web`, `layout`, `visual`, `pixel ratio` | Build, viewport, page scale and root text size. Left out while the location readings show them. |
| `shell` | The active native layout classes |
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
