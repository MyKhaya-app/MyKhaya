"use client";

import { useState } from "react";
import Link from "next/link";
import { Check, Lock, Snowflake } from "lucide-react";
import type { AppearanceThemeOption } from "@mykhaya/shared-types";
import { useAuth } from "@/components/auth-provider";
import { featureEnabled, useHomeAccess } from "@/components/home-access";
import { CLASSIC_LOGO_SRC } from "@/components/logo";
import { SettingsPage } from "@/components/settings-page";
import { useAppTheme } from "@/components/themes/app-theme";
import { HomeScreenIcon } from "@/components/themes/home-screen-icon";
import { isClientSupported, presentationFor } from "@/components/themes/registry";
import {
  SeasonalThemesPreference,
  askHomeAdminCopy,
  useCanManageBilling,
} from "@/components/themes/seasonal-themes-preference";
import {
  THEME_CATALOGUE,
  themeStatus,
  updateFailureMessage,
} from "@/components/themes/theme-status";

const BACK = { href: "/settings", label: "Back to More" };
const TITLE = "App Themes";
const DESCRIPTION = "Personalise the look and feel of MyKhaya.";

function ThemePreview({ option }: { option: AppearanceThemeOption }) {
  if (option.key === "classic") {
    return (
      <span className="app-themes-preview">
        <img src={CLASSIC_LOGO_SRC} alt="Classic MyKhaya logo" />
      </span>
    );
  }
  // A seasonal theme this build can draw shows its approved logo, from the
  // same registry the shell draws from. One this build cannot draw keeps a
  // neutral placeholder, never a mock-up of unapproved branding.
  if (isClientSupported(option.key)) {
    return (
      <span className="app-themes-preview">
        <img src={presentationFor(option.key).logoSrc} alt={`${option.name} MyKhaya logo`} />
      </span>
    );
  }
  return (
    <span className="app-themes-preview app-themes-preview-placeholder">
      <Snowflake size={26} strokeWidth={1.6} aria-hidden="true" />
      <span>Preview coming soon</span>
    </span>
  );
}

function UnavailablePage({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <SettingsPage title={TITLE} description={DESCRIPTION} backLink={BACK}>
      <section className="card details">
        <p className="muted">{message}</p>
        {onRetry && (
          <button type="button" className="secondary" onClick={onRetry}>
            Try again
          </button>
        )}
      </section>
      {/* iOS only: a seasonal Home Screen icon can always be switched back
          to Classic, even while App Themes is off or unavailable. */}
      <HomeScreenIcon restoreOnly />
    </SettingsPage>
  );
}

function LoadingPage() {
  return (
    <SettingsPage title={TITLE} description={DESCRIPTION} backLink={BACK}>
      <section className="card details app-themes-loading" aria-busy="true">
        <span className="skeleton-line skeleton-line-title" aria-hidden="true" />
        <span className="skeleton-line skeleton-line-detail" aria-hidden="true" />
        <p className="visually-hidden" role="status">
          Loading your themes…
        </p>
      </section>
    </SettingsPage>
  );
}

export default function AppThemesPage() {
  const { access } = useHomeAccess();
  const theme = useAppTheme();
  const { user } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const isChild = user?.principal_type === "managed_child";
  const canManageBilling = useCanManageBilling();

  // Feature availability follows the existing convention (the shared, cached
  // Home access). Off is a calm "not available", never an error or a prompt.
  if (access.state === "loading") return <LoadingPage />;
  if (access.state === "error") {
    return <UnavailablePage message="We couldn't load App Themes right now. Please try again in a moment." />;
  }
  if (!featureEnabled(access.value.features, "app_themes") || theme.status === "unavailable") {
    return <UnavailablePage message="App Themes isn't available yet. Please check back soon." />;
  }
  if (theme.status === "error") {
    return (
      <UnavailablePage
        message="We couldn't load your themes right now. MyKhaya is showing Classic in the meantime."
        onRetry={() => void theme.refresh()}
      />
    );
  }
  if (theme.status !== "ready") return <LoadingPage />;

  const context = {
    seasonalThemesEnabled: theme.seasonalThemesEnabled,
    selectedTheme: theme.selectedTheme,
    entitled: theme.entitled,
    effectiveTheme: theme.effectiveTheme,
    timezone: theme.timezone,
  };
  // Registered themes the server lists, in its order; nothing else is shown.
  const options = theme.themes.filter((option) => option.key in THEME_CATALOGUE);
  const currentName =
    options.find((option) => option.key === theme.effectiveTheme)?.name ?? "Classic MyKhaya";

  async function choose(option: AppearanceThemeOption) {
    setError(null);
    const result = await theme.update({ selectedTheme: option.key === "classic" ? null : option.key });
    if (result.ok) {
      setAnnouncement(`${option.name} chosen.`);
      return;
    }
    setError(updateFailureMessage(result.reason));
  }

  return (
    <SettingsPage title={TITLE} description={DESCRIPTION} backLink={BACK} className="app-themes-page">
      <section className="card details app-themes-current" aria-labelledby="app-themes-current-heading">
        <h2 id="app-themes-current-heading">Showing now</h2>
        <p className="app-themes-current-name">{currentName}</p>
        {theme.activation === "automatic" && (
          <p className="muted">
            MyKhaya has switched {currentName} on for this season. Choose Use Classic if you&apos;d prefer
            the standard look; it stays off for the rest of the season.
          </p>
        )}
        {theme.selectedTheme && theme.serverEffectiveTheme !== theme.effectiveTheme && (
          <p className="muted">
            Your choice is saved. It will appear once it&apos;s ready in this version of MyKhaya.
          </p>
        )}
        {!theme.entitled && (
          <p className="muted">
            {isChild
              ? "Seasonal themes aren't available to you in this Home,"
              : "Seasonal themes aren't included with this Home's plan,"}{" "}
            so Classic MyKhaya is shown here. This doesn&apos;t change your theme in other Homes.
          </p>
        )}
      </section>

      <section className="card details" aria-labelledby="app-themes-seasonal-heading">
        <h2 id="app-themes-seasonal-heading">Seasonal themes</h2>
        <SeasonalThemesPreference idPrefix="app-themes" />
      </section>

      <section className="app-themes-list" aria-labelledby="app-themes-list-heading">
        <h2 id="app-themes-list-heading" className="app-themes-list-heading">
          Themes
        </h2>
        {options.map((option) => {
          const status = themeStatus(option, context);
          const catalogue = THEME_CATALOGUE[option.key];
          const statusId = `app-themes-${option.key}-status`;
          return (
            <article className="card app-themes-option" key={option.key} aria-labelledby={`app-themes-${option.key}-name`}>
              <ThemePreview option={option} />
              <div className="app-themes-option-text">
                <h3 id={`app-themes-${option.key}-name`}>{option.name}</h3>
                <p className="muted">{catalogue.description}</p>
                {status.availability && <p className="app-themes-availability">{status.availability}</p>}
                <p className={`app-themes-status app-themes-status-${status.situation}`} id={statusId}>
                  {status.situation === "in_use" && <Check size={15} aria-hidden="true" />}
                  {status.situation === "locked" && <Lock size={14} aria-hidden="true" />}
                  <span>{status.label}</span>
                </p>
                {status.situation === "locked" && !canManageBilling && (
                  <p className="muted app-themes-ask">{askHomeAdminCopy(isChild)}</p>
                )}
                {status.situation === "locked" && canManageBilling && (
                  <Link className="button secondary app-themes-upgrade" href="/settings/billing">
                    View plans
                  </Link>
                )}
              </div>
              {/* An in-use theme needs no action: its status already says so. */}
              {status.situation !== "in_use" && (
                <div className="app-themes-option-action">
                  <button
                    type="button"
                    className="secondary"
                    disabled={!status.canSelect || theme.updating}
                    aria-describedby={statusId}
                    onClick={() => void choose(option)}
                  >
                    {option.key === "classic" ? "Use Classic" : `Choose ${option.name}`}
                  </button>
                </div>
              )}
            </article>
          );
        })}
      </section>

      <HomeScreenIcon />

      <span className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </span>
      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}
    </SettingsPage>
  );
}
