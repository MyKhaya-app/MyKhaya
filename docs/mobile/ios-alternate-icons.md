# iOS alternate app icons: Mac validation and device acceptance

This runbook validates the optional seasonal Home Screen icons. The design
is in [Personal app themes](../architecture/app-themes.md) (“Native iOS Home
Screen icon”), and the general Mac workflow is in the
[iOS engineering standards](../engineering/ios-engineering-standards.md) §7.

Validation happens in three separate stages, and passing one proves nothing
about the next:

| Stage | Proves | Needs |
| --- | --- | --- |
| 1. Windows or CI tests | The committed configuration and the web behaviour | Any OS |
| 2. Mac gate (`validate-alternate-icons.sh`) | The app compiles, and the built apps have the right identity, icons and entitlements | A Mac with Xcode, the approved commit |
| 3. Device checklist (below) | The icon appears, switches and restores, and existing features still work | An iPhone **and** the matching frontend and backend deployed to DEV |

## DEV deployment dependency

The iOS shell has no bundled frontend: it loads the live web app for its
environment (DEV `https://dev.mykhaya.app`). The native build alone
therefore can't show App Themes or the Home Screen icon card.

- Stages 1 and 2 don't need a deployment.
- Stage 3 needs DEV running the same approved revision as the native build.
  That means the frontend (App Themes and the card), the backend with its
  migrations (`0133_app_themes_feature_key` and `0134_app_themes`) and the
  PCC Themes administration page.
- Check what DEV runs before starting stage 3. For example:
  - unauthenticated, `GET /api/v1/users/me/appearance` returns 401 when the
    route exists and 404 when it doesn't;
  - signed in, `GET /api/v1/health/build` gives the commit.
- Deploying DEV needs Owner approval ([dev deployment](../operations/dev-deployment.md)).

## Mac environment

- **Xcode:** not pinned; record `xcodebuild -version`. The iOS SDK is the one
  bundled with Xcode. The deployment target is iOS 15.0 for the app and
  16.0 for the widget.
- **Node and pnpm:** Node 22.23.4 or later, and pnpm 10.14.0 through
  corepack (`corepack enable && corepack prepare pnpm@10.14.0 --activate`).
- **Capacitor:** 8.5.1 from the lockfile (`npx cap`). There is no global
  install.
- **Ruby:** the `xcodeproj` gem, which the native install scripts require.
  It ships with CocoaPods (`brew install cocoapods`), or install it with
  `gem install xcodeproj`. Check with `gem list -i xcodeproj`. CocoaPods
  itself isn't used: native packages come through Swift Package Manager
  (`ios/App/CapApp-SPM`).
- **Signing:** the team and `CODE_SIGN_STYLE = Automatic` come from
  `ios/App/Config/Environment-{Dev,Prod}.xcconfig`. Sign Xcode in to that
  team for device builds; simulator builds need no signing.

### Swift Package Manager lockfile

The alternate-icon gate is reproducibility-sensitive. Every `xcodebuild` it
starts passes both:

```text
-disableAutomaticPackageResolution
-onlyUsePackageVersionsFromResolvedFile
```

This requires Xcode to use the committed
`ios/App/CapApp-SPM/Package.resolved` without silently upgrading a package.
The gate still checks the working tree before and after the builds, so any
package-resolution change remains a failure rather than being discarded.

## 1. Check out the exact approved commit

```sh
cd <the existing Mac checkout>
git status --porcelain --untracked-files=all   # must print nothing; never discard work to make it so
git fetch origin
git checkout --detach <approved-40-char-sha>
git rev-parse HEAD                              # must print the approved SHA
```

## 2. Install native sources and check they changed nothing

`mac-bootstrap.sh` refuses a dirty tree or a `HEAD` that doesn't match the
ref. It installs dependencies, runs the iOS shell tests, `cap sync`, the
APNs, scene and Face ID fixers, `install-widget-sources.sh` and
`validate-ios-environments.sh`, then builds and launches DEV in a
simulator. Output goes straight to a file, so the exit status is the
script's own.

```sh
MYKHAYA_IOS_ENV=development MYKHAYA_IOS_REF=<approved-40-char-sha> \
  bash apps/ios-shell/scripts/mac-bootstrap.sh > ~/mykhaya-bootstrap.log 2>&1
echo "bootstrap exit: $?"                       # must be 0

(cd apps/ios-shell && bash scripts/install-widget-sources.sh) > ~/mykhaya-install-2.log 2>&1
echo "second install exit: $?"                  # must be 0 (idempotency)
git status --porcelain --untracked-files=all    # must print nothing
```

If anything prints, **stop**. Send the output and don't commit or discard
it. The install scripts write only widget-target settings and add only
missing App-target files. They never touch the `ASSETCATALOG_*` settings.

## 3. Run the gate

```sh
bash apps/ios-shell/scripts/validate-alternate-icons.sh <approved-40-char-sha>
echo "gate exit: $?"
```

The gate:

1. **Refuses before building** (exit 2) unless all of these hold:
   - `HEAD` is the approved commit;
   - the working tree is clean, with no staged, unstaged or untracked change;
   - the Xcode tools are present;
   - all six installed plugin sources match `native/plugin`;
   - the alternate icon is listed in all four App configurations;
   - `AppIconPlugin.swift` is compiled and registered;
   - the asset set files exist.
2. **Builds:**
   - `MyKhaya-Dev` Debug-Dev and Release-Dev, and `MyKhaya-Prod` Debug-Prod
     and Release-Prod, all for the simulator;
   - `MyKhaya-Dev` Debug-Dev for a device, signed with the existing team.

   Each build writes its own log. A build counts only if `xcodebuild` exits
   0, the log says `** BUILD SUCCEEDED **`, and a freshly built `App.app`
   exists. Nothing is archived, exported, uploaded or installed.
3. **Asserts every successful build** against `ios/App/Config`:
   - bundle ID, display name and URL scheme;
   - primary icon `AppIcon`;
   - a `CFBundleAlternateIcons` entry for `AppIcon-Christmas`;
   - compiled `AppIcon-Christmas` assets: `Assets.car` renditions or bundle
     PNGs, since either form Xcode emits counts;
   - widget bundle ID `<bundle>.widgets`.

   For the device build it also asserts:
   - the app's App Group, `aps-environment` and Sign in with Apple;
   - the widget's App Group.

   A failed build is never inspected.
4. **Requires the working tree to be unchanged afterwards.** Nothing is
   discarded. A re-resolved `Package.resolved` would show up here; review
   it rather than committing it blindly.

Exit status: 0 passed; 1 a build, metadata or post-build check failed; 2
refused before building; 3 `--no-device` was given (entitlements not
validated, so the result is incomplete). The summary keeps these apart:

- repository integrity;
- compilation;
- compiled metadata;
- asset warnings (reported verbatim, not judged, because Xcode's wording
  varies);
- optional information;
- the remaining manual validation.

The iPad alternate-icon entry is reported but not required. It depends on
the iPad variants Xcode generates, and acceptance is on iPhone. Send back the
whole `~/mykhaya-icon-validation/logs` folder.

**A pass proves compilation and compiled metadata only. It is not native
acceptance.**

`src/validate-alternate-icons.test.ts` tests the gate's own logic with
stubbed Xcode tools, on any OS. Those are script tests, not Xcode
validation.

## 4. Install DEV on the iPhone

Use Xcode (scheme `MyKhaya-Dev`, your iPhone, Run), or:

```sh
xcrun devicectl list devices
xcrun devicectl device install app --device <device-id> \
  ~/mykhaya-icon-validation/dd/Build/Products/Debug-Dev-iphoneos/App.app
```

Never install a PROD build over the real MyKhaya app.

## 5. Physical-device checklist (DEV only, synthetic account)

**Before starting:** DEV must run the matching approved revision (see “DEV
deployment dependency”). Record the iOS version and the DEV commit.

### Baseline

- [ ] MyKhaya-Dev installs and launches. The PROD MyKhaya app stays installed,
  signed in and unchanged.
- [ ] Sign-in and Face ID unlock work. The Keychain session survives a
  force-quit and relaunch.
- [ ] The Classic MyKhaya-Dev icon is unchanged. The Christmas in-app theme
  shows its approved header logo, header evergreen, Home tree and More hero.

### The card in the full native app

- [ ] App Themes → Home Screen icon, with the real header and bottom
  navigation present, and safe areas respected at the top and bottom.
- [ ] The whole page scrolls; the card is never hidden behind the tab bar,
  and its last button stays reachable.
- [ ] Card spacing matches the cards above it.
- [ ] Larger Text (Settings → Accessibility → Display & Text Size, at the
  largest standard size): text wraps, buttons stay tappable, and nothing is
  clipped.
- [ ] Take a screenshot of each state: Classic restoration controls, the
  restore-only card with App Themes off, and the Free-plan notice.

### Applying and appearance

- [ ] Use Christmas icon: “Changing…”, then the iOS alert (“You have changed
  the icon for MyKhaya-Dev”), then Christmas “On this device”.
- [ ] Home Screen in Light, Dark, Tinted, and Clear (iOS 26, where offered).
  Note any visual concern, especially with the opaque dark artwork. Don't
  propose new artwork without Owner approval.
- [ ] After a phone restart the icon persists and the app reports it
  correctly. Repeated background and foreground cause no change, alert or
  error.

### Restoration

- [ ] Use Classic icon (App Themes on): the iOS alert, then the Classic icon.
- [ ] **Global pause** (DEV PCC → Modules & Features → App Themes off):
  1. Relaunch the app: More shows App Themes in its usual place, and the page
     shows only the restore card.
  2. Restore Classic, then reopen More: the row is gone.
  3. Turn App Themes back on.
- [ ] **Offline, with App Themes already on screen:** apply Christmas, turn on
  Airplane Mode, then tap Use Classic icon. Expected to work.
- [ ] **Offline, elsewhere in the app:** with Christmas applied, turn on
  Airplane Mode, then open More → App Themes. Expected not to open; record
  what is shown.
- [ ] **Offline cold start:** force-quit the app, turn on Airplane Mode and
  relaunch. Expected: no MyKhaya interface, so no restoration. Record the
  screen, then reconnect and restore.

### Eligibility and sessions

- [ ] **Free plan:** Christmas can't be applied. With the Christmas icon
  already applied, the notice and Classic restoration appear.
- [ ] **Subscription loss** (move the DEV test Home to Free using DEV
  fixtures): the in-app theme returns to Classic, and the icon stays until
  restored.
- [ ] **Christmas disabled** (DEV PCC → Themes → Christmas off): same result.
  Turn it back on.
- [ ] **Seasonal expiry:**
  1. In DEV PCC, move the Christmas window's start later in December. It
     stays inside the permitted range, so no policy is bypassed, and today
     falls outside the window.
  2. Check the result.
  3. Restore the window to 1 December → 1 January.
- [ ] **Switching Homes and accounts:** no automatic icon change, and nothing
  from the previous account appears.

### Deep links, push and widgets

- [ ] In Safari, open `mykhaya://open?path=%2Fsettings%2Fthemes`. It should
  open MyKhaya-Dev on App Themes, with either icon applied.
- [ ] Open `mykhaya-prod://open?path=%2Fcalendar`. It must open the PROD app,
  never DEV. Change nothing in PROD.
- [ ] MyKhaya-Dev widgets open the right DEV screens, with either icon
  applied.
- [ ] A DEV test push notification arrives and opens the right screen.

## Known limitations

These are accepted, and listed in [Personal app themes](../architecture/app-themes.md):

- Restoring Classic needs the web app to be reachable. There is no offline
  cold-start restoration.
- An icon this build doesn't recognise doesn't keep the More restore entry.
