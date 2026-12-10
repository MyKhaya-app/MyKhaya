"use client";

import { useState } from "react";
import Link from "next/link";
import { useAuth } from "../auth-provider";
import { useHomeAccess } from "../home-access";
import { useAppTheme } from "./app-theme";
import { APP_THEMES_COPY, INCLUDED_WITH_PLANS, updateFailureMessage } from "./theme-status";

/**
 * Whether the signed-in person may manage this Home's plan: the existing
 * `billing.manage` capability, exposed per person as `can_manage_billing` on
 * the shared, cached billing status. Adults are not assumed to have it, and
 * it fails closed while unresolved. Only then is a plan link offered.
 */
export function useCanManageBilling(): boolean {
  const { access } = useHomeAccess();
  return access.state === "ready" && access.value.billing.can_manage_billing === true;
}

/** Who to ask when the person cannot manage the plan themselves. */
export function askHomeAdminCopy(isChild: boolean): string {
  return isChild
    ? "Ask a parent or Home Admin about seasonal themes."
    : "Ask your Home Admin about Family or Ultimate.";
}

/**
 * The one control for the "seasonal themes" preference, used by both Profile
 * and App Themes so they always show and change the same server-backed
 * setting (no duplicate or competing preference).
 *
 * Turning it on is only offered when the active Home includes seasonal
 * themes; turning it off is always possible. It never selects a theme.
 *
 * `variant="inline"` (App Themes' seasonal header row) renders only the
 * switch: its visible label is hidden but keeps the accessible name, the
 * description is the caller's `describedBy` text, and the caller renders
 * `SeasonalThemesLocked` with `${idPrefix}-locked` below its list. The
 * default rendering (Profile) is unchanged.
 */
export function SeasonalThemesPreference({
  idPrefix,
  variant = "default",
  describedBy: describedByOverride,
}: {
  idPrefix: string;
  variant?: "default" | "inline";
  /** Inline only: id of the caller's visible description. */
  describedBy?: string;
}) {
  const inline = variant === "inline";
  const theme = useAppTheme();
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");

  if (theme.status === "unavailable" || theme.status === "inactive") return null;
  if (theme.status !== "ready") {
    if (theme.status === "error") {
      return (
        <div className="app-themes-inline-notice">
          <p className="notice" role="status">
            We couldn&apos;t load your theme settings right now.
          </p>
          <button type="button" className="tertiary" onClick={() => void theme.refresh()}>
            Try again
          </button>
        </div>
      );
    }
    return (
      <div
        className={inline ? "app-themes-switch-inline" : "check-row check-row-described app-themes-switch-row"}
        aria-busy="true"
      >
        {!inline && (
          <span className="app-themes-skeleton-text" aria-hidden="true">
            <span className="skeleton-line skeleton-line-title" />
            <span className="skeleton-line skeleton-line-detail" />
          </span>
        )}
        <span className="visually-hidden" role="status">
          Loading your theme settings…
        </span>
      </div>
    );
  }

  const enabled = theme.seasonalThemesEnabled;
  // Off and not included: nothing to switch on. On (saved earlier) and not
  // included here: it can still be switched off.
  const lockedOff = !theme.entitled && !enabled;
  const description = inline ? describedByOverride : `${idPrefix}-description`;
  const describedBy = [description, lockedOff ? `${idPrefix}-locked` : null].filter(Boolean).join(" ") || undefined;

  async function change(next: boolean) {
    setError(null);
    const result = await theme.update({ seasonalThemesEnabled: next });
    if (result.ok) {
      setAnnouncement(next ? "Seasonal themes turned on." : "Seasonal themes turned off.");
      return;
    }
    setError(updateFailureMessage(result.reason));
  }

  const status = (
    <>
      <span className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </span>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
    </>
  );
  const input = (
    <input
      id={`${idPrefix}-switch`}
      className="switch"
      type="checkbox"
      role="switch"
      checked={enabled}
      aria-checked={enabled}
      aria-describedby={describedBy}
      disabled={theme.updating || lockedOff}
      onChange={(event) => void change(event.target.checked)}
    />
  );

  if (inline) {
    return (
      <div className="app-themes-switch-inline">
        <label className="app-themes-switch-inline-label" htmlFor={`${idPrefix}-switch`}>
          <span className="visually-hidden">{APP_THEMES_COPY.seasonalSwitchLabel}</span>
          {input}
        </label>
        {status}
      </div>
    );
  }

  return (
    <div className="app-themes-preference">
      <label className="check-row check-row-described app-themes-switch-row" htmlFor={`${idPrefix}-switch`}>
        <span>
          <strong>{APP_THEMES_COPY.seasonalSwitchLabel}</strong>
          <small id={`${idPrefix}-description`}>
            Your theme preferences are personal and do not change the appearance for other members of your Home.
          </small>
        </span>
        {input}
      </label>
      {!theme.entitled && <SeasonalThemesLocked id={`${idPrefix}-locked`} />}
      {status}
    </div>
  );
}

/**
 * Why seasonal themes can't be turned on in this Home, with the plan link
 * only for someone holding `billing.manage`. Shared by both variants of the
 * preference so the wording exists once.
 */
export function SeasonalThemesLocked({ id }: { id: string }) {
  const { user } = useAuth();
  const isChild = user?.principal_type === "managed_child";
  const canManageBilling = useCanManageBilling();
  return (
    <div className="app-themes-locked" id={id}>
      <p className="muted">
        <strong>{INCLUDED_WITH_PLANS}</strong>{" "}
        {canManageBilling ? "Classic MyKhaya is always available." : askHomeAdminCopy(isChild)}
      </p>
      {canManageBilling && (
        <Link className="button secondary" href="/settings/billing">
          View plans
        </Link>
      )}
    </div>
  );
}
