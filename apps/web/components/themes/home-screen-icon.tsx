"use client";

import { useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import {
  applyNativeAppIcon,
  nativeAppIconAvailable,
  readNativeAppIcon,
  type NativeIconFailure,
  type NativeIconKey,
  type NativeIconState,
} from "../native-app-icon";
import { CLASSIC_LOGO_SRC } from "../logo";
import { useAppTheme } from "./app-theme";
import { CHRISTMAS_LOGO_SRC } from "./christmas";

/**
 * "Home Screen icon" on the App Themes page (Seasonal Themes Phase 6, iOS
 * only). Device state, not an account preference: iOS is the authority on
 * which icon is applied, and nothing here changes the in-app theme.
 *
 * - Renders nothing unless this installed iOS build has the AppIcon plugin
 *   and the device supports alternate icons (web, Android and older builds
 *   see no change).
 * - Classic is always offered, whatever the plan, season or feature state.
 * - Christmas can be applied only while the verified, unexpired server
 *   answer says Christmas is in effect for this person in the active Home
 *   (all eligibility rules). Otherwise, if the device still shows Christmas,
 *   it says so and offers Classic, dismissibly. Nothing is ever changed
 *   automatically.
 * - `restoreOnly` (App Themes switched off or unavailable): only while the
 *   device shows a non-Classic icon, shows that icon and offers Classic.
 *   No theme, seasonal or upgrade control, and no server answer is needed.
 * - The current verified answer is re-checked when the person acts, and a
 *   late native answer only ever updates the device state shown here (never
 *   the in-app theme or any preference). Once iOS has accepted a change it
 *   is not offered as cancellable.
 */

const ICONS: Record<NativeIconKey, { name: string; src: string }> = {
  classic: { name: "Classic", src: CLASSIC_LOGO_SRC },
  christmas: { name: "Christmas", src: CHRISTMAS_LOGO_SRC },
};

function failureMessage(reason: NativeIconFailure): string | null {
  switch (reason) {
    case "busy":
      return null;
    case "not_active":
      return "Open MyKhaya and try again to change the icon.";
    case "unsupported":
    case "unavailable":
      return "This device can't change the MyKhaya icon.";
    default:
      return "We couldn't change the Home Screen icon. Please try again.";
  }
}

export function HomeScreenIcon({ restoreOnly = false }: { restoreOnly?: boolean }) {
  const theme = useAppTheme();
  const [device, setDevice] = useState<NativeIconState | null>(null);
  const [changing, setChanging] = useState<NativeIconKey | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [dismissed, setDismissed] = useState(false);
  // A change made on this visit keeps the card (and its success) on screen.
  const [changedHere, setChangedHere] = useState(false);
  const mounted = useRef(true);
  // The latest verified eligibility, read at the moment of a tap (not the
  // value captured when the button was drawn).
  const eligibleNow = useRef(false);

  // Read once on mount (a bridge call only when the capability exists).
  useEffect(() => {
    mounted.current = true;
    if (nativeAppIconAvailable()) {
      void readNativeAppIcon().then((state) => {
        if (mounted.current) setDevice(state);
      });
    }
    return () => {
      mounted.current = false;
    };
  }, []);

  const christmasEligible =
    !restoreOnly && theme.status === "ready" && theme.effectiveTheme === "christmas" && theme.clientSupported;
  useEffect(() => {
    eligibleNow.current = christmasEligible;
  }, [christmasEligible]);

  if (!device || !device.supported) return null;
  // "unknown" (an icon this build doesn't recognise) counts as not Classic,
  // so Classic restoration is still offered; nothing else is.
  const seasonalOnDevice = device.current !== "classic";
  if (restoreOnly && !seasonalOnDevice && !changedHere) return null;

  async function apply(icon: NativeIconKey) {
    // Re-check at the moment of the action: a seasonal icon needs the
    // current verified answer, Classic never does.
    if (icon !== "classic" && !eligibleNow.current) return;
    setError(null);
    setChanging(icon);
    const result = await applyNativeAppIcon(icon);
    if (!mounted.current) return;
    setChanging(null);
    if (result.ok) {
      setDevice(result.state);
      setChangedHere(true);
      setAnnouncement(`Home Screen icon: ${ICONS[result.state.current as NativeIconKey]?.name ?? "updated"}.`);
      return;
    }
    // iOS stays the authority: re-read what is really applied.
    const actual = await readNativeAppIcon();
    if (!mounted.current) return;
    if (actual) setDevice(actual);
    setError(failureMessage(result.reason));
  }

  // Classic always; Christmas only to apply while eligible, or to show
  // (without an action) that it is the icon on the device now.
  const options: NativeIconKey[] = (["classic", "christmas"] as const).filter(
    (key) => key === "classic" || christmasEligible || device.current === key,
  );
  const showMismatch = !christmasEligible && seasonalOnDevice && (restoreOnly || !dismissed);
  const deviceIconName = device.current === "christmas" ? "Christmas" : "a seasonal icon";

  return (
    <section className="card details app-themes-home-screen" aria-labelledby="app-themes-icon-heading">
      <h2 id="app-themes-icon-heading">Home Screen icon</h2>
      <p className="muted">
        {restoreOnly
          ? "This changes only this device's Home Screen. iOS will confirm the change."
          : "Personalise the MyKhaya icon on this device. It's optional, changes only this device's Home Screen and doesn't change anything for anyone else. iOS will confirm the change."}
      </p>
      {showMismatch && (
        <div className="notice info app-themes-inline-notice" role="note">
          <p>
            {restoreOnly
              ? `Seasonal themes aren't available right now, but your Home Screen icon is still ${deviceIconName}.`
              : `Christmas isn't showing in MyKhaya here, but your Home Screen icon is still ${deviceIconName}.`}{" "}
            You can switch it back to Classic at any time.
          </p>
          {!restoreOnly && (
            <button type="button" className="link-button" onClick={() => setDismissed(true)}>
              Not now
            </button>
          )}
        </div>
      )}
      {options.map((key) => {
        const icon = ICONS[key];
        const current = device.current === key;
        const statusId = `app-themes-icon-${key}-status`;
        return (
          <article className="app-themes-option" key={key} aria-labelledby={`app-themes-icon-${key}-name`}>
            <span className="app-themes-preview">
              <img src={icon.src} alt={`${icon.name} icon preview`} />
            </span>
            <div className="app-themes-option-text">
              <h3 id={`app-themes-icon-${key}-name`}>{icon.name} icon</h3>
              <p className={`app-themes-status ${current ? "app-themes-status-in_use" : ""}`} id={statusId}>
                {current && <Check size={15} aria-hidden="true" />}
                <span>{current ? "On this device" : key === "classic" ? "The standard MyKhaya icon" : "Available now"}</span>
              </p>
            </div>
            {!current && (
              <div className="app-themes-option-action">
                <button
                  type="button"
                  className="secondary"
                  aria-describedby={statusId}
                  aria-busy={changing === key}
                  disabled={changing !== null || (key !== "classic" && !christmasEligible)}
                  onClick={() => void apply(key)}
                >
                  {changing === key ? "Changing…" : `Use ${icon.name} icon`}
                </button>
              </div>
            )}
          </article>
        );
      })}
      <span className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </span>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
