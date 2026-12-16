# Responsive form typography and layout

How form sheets keep their text size, and how a form uses a wide sheet. The
primitives and the rules for every form are in [Forms](forms.md).

| Checkpoint | Scope | Status |
|---|---|---|
| CP1 | DEV comparison with text enlargement refused | Done. Confirmed by the Owner on the Duo's inner screen, web build `a19cdfb`. |
| CP2 | Permanent text size correction | Approved by the Owner and committed to `dev`, 16 December 2026. Device acceptance outstanding. |
| CP3 | Reusable sheet sizes, the standard for new forms and dialogs | As CP2. |
| CP4 | Calendar pilot: Add and Edit event, and an event's details | As CP2. |
| CP5 | Existing sheets in other modules | Not started. Needs the Owner's device acceptance of the pilot. |

## Text size (CP2)

Some web views enlarge the text of wide blocks by themselves. On the Duo's
inner screen that made a full-width label larger than the sheet's title, and
larger than a narrow label beside it.

Every sheet that holds a form (`.bottom-sheet:has(.form-layout)` in
`apps/web/app/styles.css`), sets `-webkit-text-size-adjust: 100%` and
`text-size-adjust: 100%`. Everything in the sheet inherits it: suggestions,
the country list, the colour picker and the footer. Pages, and other sheets,
are not changed.

- **Never use `none`.** `100%` refuses only the automatic enlargement. WebKit
  still multiplies it by the person's own text zoom, and Android's WebView
  applies the system font size separately (both read in their public source,
  16 December 2026; the devices' versions may differ).
- **Keep the `autoprefixer: ignore next` comment.** Without it the production
  build removes the `-webkit-` property, the only one iPhone and iPad know,
  and Chromium tests still pass. `e2e/location-suggestions-panel.spec.ts` checks the
  stylesheet that is really served.

### Evidence from a device

Owner's readings, iPhone Duo inner screen, web build `a19cdfb`:

| Text | Before | With `100%` |
|---|---|---|
| Sheet / page enlargement | x1.57 / x1.00 | x1.00 / x1.00 |
| Full-width label | 20px | 13.2px |
| Narrow label | 13.2px | 13.2px |
| Section heading | 22px | 15px |
| Member name | 19px | 13.2px |

This was the temporary DEV comparison. The permanent rule has not been on a
device yet, and no iPad, Android or iPhone landscape reading has been taken.
iPhone landscape is also wide, so its forms may have been enlarged until now;
they would then return to the sizes above.

## Still to check on devices

[Native UI acceptance checklist](../engineering/native-ui-acceptance.md#form-text-size-and-wide-layout)
has the steps. The Owner decides after it whether other modules follow.

## DEV readings

The "Keyboard readings" switch in About also measures every open `BottomSheet`
that holds a form. Development builds only, off by default, sizes only, never
any text from the form, nothing stored but the switch, nothing sent. They stay
until device acceptance is complete. CP1's "Compare text" button is gone: the
correction no longer depends on it. The code is `startFormReadings` in
`apps/web/components/keyboard-readings.ts`.

| Line | Meaning |
|---|---|
| `web`, `layout`, `visual`, `pixel ratio` | Build, viewport, page scale and root text size. Left out while the location readings show them. |
| `shell` | The active native layout classes |
| `text adjust` | The sheet's `text-size-adjust`: `100%` for a form |
| `sheet`, `body`, `form` | Width and height. `body` is the visible scrolling area and `form` the whole form. |
| `title`, `section`, `label`, `member`, `button` | `w` width, `css` computed text size and line height, `drawn` height of the first line as drawn, `box` element height, `x` drawn width over the width its computed font should give |
| `label` twice | The widest and the narrowest label, when they differ |
| `text`, `date`, `select` | As above, but a control's own text cannot be measured. `inner` is the height it has for text. |
| `row` | Width and height of the first member row |
| INFERRED | Hidden samples, one inside the sheet and one on the page, drawn with the setting they inherit and with enlargement refused |

A `css` above the stylesheet's size, or an `x` of 1.03 or more, means the web
view is enlarging text.

## Cause, for reference

The enlargement is very likely WebKit's text autosizing for small-screen
devices. Its public source (main branch, read 16 December 2026) explains each
reading: only blocks wider than the screen width it uses grow, sizes are
rounded to whole pixels, `input` text is skipped, a style used once is skipped,
and only text whose `text-size-adjust` is `auto` is touched. On large screens
WebKit uses another method, so the iPad needs its own reading.
