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
  SeasonalThemesLocked,
  SeasonalThemesPreference,
  askHomeAdminCopy,
  useCanManageBilling,
} from "@/components/themes/seasonal-themes-preference";
import {
  APP_THEMES_COPY,
  THEME_CATALOGUE,
  automaticActivationNote,
  showingNowSubtitle,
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
  // Grouping is a client-side split on the server's `seasonal` flag.
  const options = theme.themes.filter((option) => option.key in THEME_CATALOGUE);
  const standardOptions = options.filter((option) => !option.seasonal);
  const seasonalOptions = options.filter((option) => option.seasonal);
  const current = options.find((option) => option.key === theme.effectiveTheme);
  const currentOption = current ?? options.find((option) => option.key === "classic");
  const currentName = current?.name ?? "Classic MyKhaya";
  const seasonalShowing = current?.seasonal === true;
  // The switch decides whether seasonal themes are listed to choose from.
  // Locked rows are still previewed, and a seasonal theme that is drawn or
  // saved is never hidden behind "turn on" (the server already reports the
  // switch as on during automatic activation; this is only a safeguard).
  const showSeasonalRows =
    !theme.entitled || theme.seasonalThemesEnabled || seasonalShowing || theme.selectedTheme !== null;

  async function choose(option: AppearanceThemeOption) {
    setError(null);
    const result = await theme.update({ selectedTheme: option.key === "classic" ? null : option.key });
    if (result.ok) {
      setAnnouncement(`${option.name} chosen.`);
      return;
    }
    setError(updateFailureMessage(result.reason));
  }

  // Back to the standard look: the same call as choosing Classic. During
  // automatic activation the server records it as this season's opt-out.
  async function showStandard() {
    setError(null);
    const result = await theme.update({ selectedTheme: null });
    if (result.ok) {
      setAnnouncement("Classic MyKhaya chosen.");
      return;
    }
    setError(updateFailureMessage(result.reason));
  }

  return (
    <SettingsPage title={TITLE} description={DESCRIPTION} backLink={BACK} className="app-themes-page">
      <section className="card details app-themes-current" aria-labelledby="app-themes-current-heading">
        <h2 id="app-themes-current-heading">Showing now</h2>
        <div className="app-themes-current-summary">
          {currentOption && <ThemePreview option={currentOption} />}
          <div className="app-themes-current-text">
            <p className="app-themes-current-name">{currentName}</p>
            <p className="muted app-themes-current-subtitle">{showingNowSubtitle(current, theme.timezone)}</p>
          </div>
        </div>
        {theme.activation === "automatic" && seasonalShowing && (
          <p className="muted">{automaticActivationNote(currentName)}</p>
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

      <section className="app-themes-group" aria-labelledby="app-themes-standard-heading">
        <h2 id="app-themes-standard-heading" className="app-themes-group-heading">
          {APP_THEMES_COPY.standardHeading}
        </h2>
        <p className="muted app-themes-group-subtext">{APP_THEMES_COPY.standardSubtext}</p>
        <div className="app-themes-standard-grid">
          {standardOptions.map((option) => {
            const status = themeStatus(option, context);
            const selected = status.situation === "in_use";
            // The heading holds the button (a button may not hold a heading);
            // the button's hit area is stretched over the whole card in CSS.
            return (
              <div key={option.key} className={`app-themes-standard-card${selected ? " is-selected" : ""}`}>
                <ThemePreview option={option} />
                <h3 className="app-themes-standard-name">
                  <button
                    type="button"
                    className="app-themes-standard-button"
                    aria-pressed={selected}
                    aria-disabled={theme.updating || undefined}
                    onClick={() => {
                      // Already drawn: nothing to change. While saving, ignore.
                      if (selected || theme.updating) return;
                      void choose(option);
                    }}
                  >
                    {option.name}
                  </button>
                </h3>
                {selected && (
                  <span className="app-themes-standard-state">
                    <Check size={16} aria-hidden="true" />
                    {APP_THEMES_COPY.inUse}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <section className="card details app-themes-seasonal" aria-labelledby="app-themes-seasonal-heading">
        <div className="app-themes-seasonal-header">
          <div className="app-themes-seasonal-heading-text">
            <h2 id="app-themes-seasonal-heading">{APP_THEMES_COPY.seasonalHeading}</h2>
            <p className="muted" id="app-themes-seasonal-subtext">
              {APP_THEMES_COPY.seasonalSubtext}
            </p>
          </div>
          <SeasonalThemesPreference idPrefix="app-themes" variant="inline" describedBy="app-themes-seasonal-subtext" />
        </div>

        {showSeasonalRows ? (
          seasonalOptions.length > 0 && (
            <ul className="app-themes-seasonal-list">
              {seasonalOptions.map((option) => {
                const status = themeStatus(option, context);
                const statusId = `app-themes-${option.key}-status`;
                // The whole group is locked (not included in this Home): the
                // row is a preview only; the card's locked block explains why.
                const groupLocked = status.situation === "locked" && !theme.entitled;
                return (
                  <li className="app-themes-option app-themes-seasonal-row" key={option.key}>
                    <ThemePreview option={option} />
                    <div className="app-themes-option-text">
                      <h3 id={`app-themes-${option.key}-name`}>{option.name}</h3>
                      {status.availability && <p className="app-themes-availability">{status.availability}</p>}
                      {status.situation !== "in_use" && !groupLocked && (
                        <p className={`app-themes-status app-themes-status-${status.situation}`} id={statusId}>
                          {status.situation === "locked" && <Lock size={14} aria-hidden="true" />}
                          <span>{status.label}</span>
                        </p>
                      )}
                      {/* When the whole group is locked, the card's single
                          locked explanation below carries the plan link or
                          who to ask; a row repeats it only when it alone is
                          restricted. */}
                      {status.situation === "locked" && theme.entitled && !canManageBilling && (
                        <p className="muted app-themes-ask">{askHomeAdminCopy(isChild)}</p>
                      )}
                      {status.situation === "locked" && theme.entitled && canManageBilling && (
                        <Link className="button secondary app-themes-upgrade" href="/settings/billing">
                          View plans
                        </Link>
                      )}
                    </div>
                    <div className="app-themes-option-action">
                      {status.situation === "in_use" ? (
                        <span className="app-themes-badge" id={statusId}>
                          <Check size={15} aria-hidden="true" />
                          {status.label}
                        </span>
                      ) : groupLocked ? (
                        <span className="app-themes-badge app-themes-badge-preview" id={statusId}>
                          <Lock size={14} aria-hidden="true" />
                          {APP_THEMES_COPY.lockedPreview}
                          <span className="visually-hidden">{APP_THEMES_COPY.lockedPreviewHidden}</span>
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="secondary"
                          disabled={!status.canSelect || theme.updating}
                          aria-describedby={statusId}
                          onClick={() => void choose(option)}
                        >
                          {`Choose ${option.name}`}
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )
        ) : (
          <p className="muted app-themes-seasonal-off">{APP_THEMES_COPY.seasonalOff}</p>
        )}

        {!theme.entitled && <SeasonalThemesLocked id="app-themes-locked" />}

        {seasonalShowing && (
          <button
            type="button"
            className="tertiary app-themes-show-standard"
            disabled={theme.updating}
            onClick={() => void showStandard()}
          >
            {APP_THEMES_COPY.showStandard}
          </button>
        )}

        <p className="app-themes-seasonal-footer">{APP_THEMES_COPY.seasonalFooter}</p>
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
