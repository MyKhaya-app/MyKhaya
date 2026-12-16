# Native UI acceptance checklist

The hands-on check that stands between automated evidence and a native
release. It applies the rules in [Mobile Standards](mobile-standards.md) and
[iOS Engineering Standards §6](ios-engineering-standards.md#6-physical-validation-and-acceptance)
to the consumer forms in [Forms](../design/forms.md).

## Kinds of evidence

Record which kind each result is. They are not interchangeable.

| Kind | What it is | What it can prove |
|---|---|---|
| Browser automation | The responsive audit and layout harness in Chromium, with simulated safe areas and touch emulation | Containment, overflow, overlap, reachability, 16px text on touch profiles, sheet and footer geometry. Not WKWebView, not a keyboard, not a picker. |
| Simulator or emulator | Xcode's iOS Simulator, or an Android Virtual Device | Real WebView rendering, pickers, keyboard resizing and the Android back button. Not real safe areas on the Duo, touch feel or performance. |
| Physical device | A real iPhone, iPhone Duo, iPad or Android phone running the DEV app | Everything above, plus safe areas, the Duo's status overlay, keyboard feel and focus zoom. **Native acceptance needs this.** |

Never record browser or simulator results as device results.

### What Chromium touch emulation does not show

The audit's phone, Duo and iPad profiles turn on Chromium's touch
emulation, so the page matches `(hover: none) and (pointer: coarse)` as it
would on a device. That is all it changes. It is still desktop Chromium:

- **iOS (WKWebView):** no focus zoom happens in Chromium at all; the audit
  can only measure that text is 16px, not that iOS leaves the page alone.
  The native date, time and select pickers, the keyboard and its accessory
  bar, `env(safe-area-inset-*)`, the Duo's status overlay, rubber-band
  scrolling and WebKit's own control sizing are not reproduced. Safe areas
  are simulated with fixed `--safe-*` values.
- **Android (Android System WebView):** the same engine family as Chromium,
  but the keyboard resizing the WebView, the system back button, the
  status and navigation bars and the native file and photo chooser are not
  reproduced.

Each of these is a device check in the list below.

## Before you start

1. Confirm what is deployed. On the DEV app, open **More → About MyKhaya**. Signed
   in, a development build shows:
   - **Web build:** the frontend commit and build time;
   - **API build:** the API commit and build time.

   Note both. A push to `dev` is not a deployment: the Web build must match
   the commit under review.
2. Note the device, OS version, app build (the iOS or Android app row on
   About), orientation, and for the Duo which screen.
3. Use the synthetic test account and disposable records whose names start
   `Native QA`. Never send a real invitation, support request or
   notification:
   - for invitations and support forms, test validation and stop before
     sending;
   - saving a planned meal or wishlist notifies the other Home members, so
     use a Home with no other real members, or delete the notifications
     afterwards.
4. Delete every disposable record when you finish.

## Text size readings (development builds)

For text that looks too large or too small on a device. They need a
development build and stay off until switched on. They show sizes only, and
nothing is stored or sent. What each line means:
[Responsive forms](../design/responsive-forms.md) for forms, and
[Location Services §21.22](../architecture/location-services.md) for location
suggestions.

1. Fully close and reopen the app, and check **Web build** as above.
2. In About, turn **Keyboard readings** on.
3. In Calendar, open **Add event**. The form readings appear at once, with
   the keyboard closed. Take a screenshot before touching anything.
4. Type a made-up place in Location until suggestions appear, and take a
   second screenshot. It shows both sets of readings, with the keyboard open.
   A screenshot also shows the form, including member names: use the synthetic
   test account.
5. Close the keyboard, scroll to the top and take a third, to compare with the
   first.
6. Repeat on each screen being compared, with the same text: for the Duo the
   outer and the inner screen, for an iPad portrait and landscape, and a
   standard iPhone in portrait and landscape.
7. Note the device's Text Size and Display Zoom settings with the result.
8. Turn **Keyboard readings** off.

### Form text size and wide layout

For CP2 to CP4 of [Responsive forms](../design/responsive-forms.md). Use the
steps above for the screenshots, on Add event and then Edit event.

**Text size, on every device and orientation:**

- [ ] `text adjust 100%` and `sheet x1.00`; every label and member name 13.2.
- [ ] With the readings **off**, the text looks the same as with them on.
- [ ] With a larger system text size (Android), or a larger page text size in
      Safari, the form's text still grows, nothing is cut off, and at the
      largest sizes the form returns to one column.

**Layout:**

- [ ] iPhone portrait and landscape, and the Duo's outer screen: one column,
      as before.
- [ ] Duo inner screen and iPad portrait: date and times on one row, two people
      per row, Calendar beside Calendar Tag.
- [ ] iPad landscape: also When beside People.
- [ ] iPad split view and Stage Manager: one column when narrow, and the layout
      follows as the window is resized.
- [ ] Opening an event and pressing **Edit**, then **Cancel**: the sheet does not
      move or change size, and its text does not change size.
- [ ] An event's details: one column on phones; on wider screens two people per
      row and the short facts side by side.
- [ ] A very long member name shows in full in People, and its tick box stays in
      line.
- [ ] Folding, unfolding and rotating with an unsaved draft keep every value.
- [ ] Opening the keyboard does not change the layout, and Save and Cancel stay
      above it.
- [ ] Location suggestions are visible, scroll and can be chosen above the
      keyboard.
- [ ] Desktop browser: a centred dialog; Tab follows the reading order and
      Escape closes it.
- [ ] Classic and Christmas themes.

## Presentations to cover

| Presentation | iOS | Android |
|---|---|---|
| Standard phone, portrait | iPhone | Phone |
| Standard phone, landscape | iPhone, including a 760pt+ model | Phone |
| iPhone Duo outer (closed) screen | Duo | — |
| iPhone Duo inner (unfolded) screen | Duo | — |
| Folding and unfolding with a form open | Duo | — |
| Rotating with a form open | iPhone | Phone |
| Tablet, and a split or Stage Manager window | iPad | Optional |

## Checks for every form

For each form below, on each presentation:

- [ ] Opens with its title, Close or Cancel, and its primary action visible.
- [ ] Nothing extends past the sheet or card; the page never scrolls
      sideways.
- [ ] Every field is labelled; errors appear under their field, and a
      failed save appears above the action.
- [ ] **No zoom on focus:** tapping a text field, select or textarea does
      not zoom the page, and the page is not zoomed after the keyboard
      closes.
- [ ] The keyboard does not cover the focused field or the primary action;
      the sheet scrolls to reveal it. Dismissing the keyboard restores the
      layout.
- [ ] Long forms scroll vertically, and the footer stays clear of the home
      indicator.
- [ ] Close and Cancel stay clear of the status bar, the Dynamic Island and
      the Duo's status overlay.
- [ ] Rotating, or folding or unfolding the Duo, keeps the typed values.
- [ ] Date and time fields open the native picker, and the chosen value
      shows in the field.
- [ ] Number and money fields show a numeric or decimal keyboard and keep
      pence.
- [ ] Photo and file fields open the native picker, and the chosen image
      shows.
- [ ] Android only: the system back button closes an open sheet first, then
      goes back a page; it never leaves the app from inside a form.
- [ ] Android only: content clears the status and navigation bars.

## Forms

| Area | Forms |
|---|---|
| Calendar | Create event, Edit event, Copy event (several dates, different times), all-day and multi-day events, Add a Home calendar, the share invitation, New Calendar Tag |
| Routines, Reminders and Settings | Routine, Reminder and To-do (create and edit), Notification preferences, Profile birthday, a failed save |
| Driveway | Add vehicle, Edit details, MOT nudge, Add reminder, vehicle cards on a narrow phone |
| Budget | Income and spending (add and edit), Update actual amount, planned amount, Add category, Set up next month, pence amounts |
| Meal Plans | Planned meal and saved meal (add and edit), Import recipe, Plan this meal, Add ingredients to list, photo selection, Filter meals |
| Lists and Wishlists | New and edit list, list items, New and edit wishlist, wishlist items with price and link, Share |
| Members and Support | Member invitation with the Family access checkbox, Contact support, Report a bug, a request reply (validation only) |
| Sign-in MFA challenge | With consumer MFA Required: native password, Apple and Google sign-in each show only the "Additional verification required" challenge. No email/password form or provider buttons are underneath. The code field stays visible above the keyboard, errors appear inside the challenge, and "Use a different sign-in method" brings the form back. See [Consumer MFA enforcement](consumer-mfa-enforcement.md). |
| Calendar toolbar (not a form) | The Everyone and view pickers and the Tags pill: no zoom when opened, each picker's native list opens and applies, the pills wrap to a second row only when there is no room, month navigation stays on one row, and nothing is cut off. Check portrait, landscape, both Duo screens and after folding. |

## Sign-up, provider sign-in and linking

Run on a physical iPhone; repeat steps 3–5 on a physical Android phone when
one is available. iPhone uses the Apple SDK and the Google system-browser
routes; Android is the reverse. Automated tests mock both providers, so these
steps are the only live check.

**Setup.** On DEV, set consumer MFA to Required and the signup mode to Beta
only with invitations required. Use synthetic test Apple and Google accounts
whose email has no MyKhaya account, plus two synthetic MyKhaya accounts,
`Native QA A` and `Native QA X`. Delete the new accounts and Homes when you
finish.

1. **Sign-up screens (redesign).** Open `/register` and `/register?beta=1`,
   portrait and landscape:
   - [ ] the password show/hide control sits inside its field;
   - [ ] each legal checkbox row is a 44px target with its version, and
         Create account stays disabled until every box is ticked;
   - [ ] no zoom on focus, and nothing scrolls sideways;
   - [ ] on the Apple/Google choose step there is one primary action, the
         identity card fits, and the action stays above the home indicator
         and the keyboard.
2. **Email sign-up through MFA to onboarding (`/mfa` → onboarding).**
   - [ ] Register with email, verify, sign in and complete the MFA code.
   - [ ] The app goes straight to onboarding. It never stops on "Taking you
         to sign in…" or "Checking your MyKhaya session…".
   - [ ] Repeat three times, including once with Low Power Mode on.
3. **Native Beta sign-up with Apple.**
   - [ ] Issue an invitation in PCC to the Apple test account's email and
         open the invitation link on the phone.
   - [ ] Continue with Apple and choose **Share My Email**. The choose step
         shows the **Founding Beta** badge with "I'm new to MyKhaya"
         selected.
   - [ ] Tick the Terms, Create account, and complete MFA if asked.
   - [ ] The app opens the Founding Beta welcome (Beta Terms and Home
         enrolment), not `/home` or the plan choice.
4. **Native Beta sign-up with Google.** Repeat step 3 with the Google test
   account.
   - [ ] The system browser opens and returns to the app with the same
         result.
5. **Negative sign-up checks.**
   - [ ] With an invitation for a different email, only "I already have an
         account" is offered.
   - [ ] With **Hide My Email**, only "I already have an account" is offered.
         This is a known limitation; see
         [Beta waitlist and invitations](../operations/beta-waitlist-and-invitations.md).
   - [ ] Without `beta=1`, only "I already have an account" is offered.
   - [ ] In PCC, the new users show a pending Beta enrolment, and the API logs
         contain no invitation token.
6. **Linking from Settings.** Signed in as `Native QA A`, open **Settings →
   Security → Sign-in methods**:
   - [ ] **Connect Apple** links an unlinked Apple test account, and it shows
         as connected.
   - [ ] **Connect Google** links an unlinked Google test account through the
         system browser, and it shows as connected.
7. **Linking: shared-device case.** Link the Google test account to
   `Native QA X` first (sign in as X, link it, sign out). Then sign in as
   `Native QA A` on the same phone and choose **Connect Google** with that
   same Google account.
   - [ ] Settings shows "That Google account is already linked to another
         MyKhaya account."
   - [ ] **More → About MyKhaya** and the profile still show `Native QA A`.
         The app did not switch to X.
   - [ ] Close and reopen the app: it is still signed in as A.
   - [ ] Repeat with Apple.

## Recording results

Add a row per device and presentation. Keep private family and child data
out of screenshots.

| Date | Web build | API build | Device and OS | App build | Presentation | Kind | Result | Notes |
|---|---|---|---|---|---|---|---|---|

## Status

| Date | Web build | What ran | Kind | Result |
|---|---|---|---|---|
| 2026-11-01 | `78d2105` + Phase 3 changes, local | Full responsive audit with touch profiles; layout harness | Browser automation | See the Phase 3 report. |
| 2026-11-02 | `78d2105` + Phase 3 and Calendar toolbar changes, local | Full responsive audit including the Calendar toolbar section; layout harness | Browser automation | See the Phase 3 toolbar report. Not deployed to DEV. |
| 2026-11-01 | — | Android emulator (Pixel 6 AVD, Android 16, Google APIs image) | Emulator | **Not run.** The image has no usable browser (Chrome is a library stub), and the Android shell only loads the live DEV or PROD frontend, so local changes cannot be shown in it. A Google Play image, or a DEV deployment, is needed. |
| — | — | iOS Simulator | Simulator | **Not run.** Needs a Mac with Xcode. |
| 2026-12-16 | `a19cdfb` | DEV text comparison on the Duo's inner screen: with `100%`, sheet enlargement x1.57 → x1.00, full-width labels 20 → 13.2px, section headings 22 → 15px, member names 19 → 13.2px | Physical device (Owner) | **Passed** for that comparison only. The permanent correction and the wide layout are not yet device-tested. |
| — | — | Every presentation above | Physical device | **Not run.** Native acceptance is not complete. |
## Subsequent user-reported evidence

The Owner/user reported that **MyKhaya-Dev iOS v0.1.36 (Build 1)** was
distributed through TestFlight, installed and physically tested on an iPhone,
and that the physical-device test passed. The same report says Apple and Google
sign-in had previously been confirmed against live DEV.

This is recorded as user-provided acceptance evidence, not independent agent
verification. It does not establish that every checklist presentation or native
capability was covered. APNs delivery, widgets, Face ID/Keychain persistence,
iPad/Duo layouts, keyboard/picker behaviour and the deployed web SHA remain
unverified unless separately recorded.

Android remains unaccepted. Minimum outstanding evidence is a DEV or PROD
physical-device/Play Internal Testing run covering Firebase project and
`google-services.json` identity, FCM registration and delivery, notification
permission/channels, foreground/background/terminated delivery, tap routing,
biometric resume re-lock and predictive back behaviour.
