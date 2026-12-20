"use client";

import { useState } from "react";
import Link from "next/link";
import { Globe } from "lucide-react";
import { api } from "@mykhaya/api-client";
import { useOptionalAuth } from "./auth-provider";

/**
 * One-time, dismissible reminder on Home for an existing adult account that
 * has no Country or region yet (D-28 as amended,
 * docs/architecture/location-services.md §21.17). Never blocks anything;
 * the API decides whether it is due (`country_reminder_due`: adult, no
 * country, not dismissed), and dismissal is stored server-side so it is not
 * shown again on any device. Without a country, place search stays Worldwide.
 */
export function CountryReminder() {
  const auth = useOptionalAuth();
  const [hidden, setHidden] = useState(false);
  const [busy, setBusy] = useState(false);
  const user = auth?.user ?? null;
  if (hidden || !user || !user.country_reminder_due || user.principal_type !== "adult") return null;

  async function dismiss() {
    setBusy(true);
    try {
      await api.dismissCountryReminder();
    } catch {
      // Hide for now either way; the API shows it again only if the
      // dismissal was not recorded.
    } finally {
      setHidden(true);
      setBusy(false);
    }
  }

  return (
    <section className="card home-section country-reminder" aria-labelledby="country-reminder-heading">
      <div className="country-reminder-copy">
        <h2 id="country-reminder-heading">
          <Globe size={18} aria-hidden="true" /> Add your country or region
        </h2>
        <p className="muted">
          Helps MyKhaya personalise local information, services and features. You can change this in
          your profile at any time.
        </p>
      </div>
      <div className="country-reminder-actions">
        <Link className="button" href="/settings/profile">
          Choose country
        </Link>
        <button type="button" className="tertiary" disabled={busy} onClick={() => void dismiss()}>
          Not now
        </button>
      </div>
    </section>
  );
}
