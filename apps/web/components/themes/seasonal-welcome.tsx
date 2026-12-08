"use client";

import { useEffect, useRef, useState } from "react";
import type { ThemeKey } from "@mykhaya/shared-types";
import { BottomSheet } from "../bottom-sheet";
import { useAppTheme } from "./app-theme";
import { presentationFor } from "./registry";

/**
 * The seasonal welcome (ADR 0015 amendment): a one-off sheet on Home when
 * PCC invites people to use a seasonal theme, or has turned it on for them
 * automatically. It is part of the theme, not a notification: the server
 * offers it in the theme answer the app already fetches (no extra request,
 * no polling), and acknowledging it is recorded per person, theme and
 * season, so it is not shown again on any device.
 *
 * - Home only (mounted by the Home page). The theme provider exists only
 *   inside the signed-in consumer shell, so sign-in, MFA, onboarding and
 *   mandatory legal acceptance always come first.
 * - Reuses BottomSheet (focus trap, Escape, focus restored on close).
 * - Waits while another sheet is already open, rather than stacking on it.
 * - Never changes the native app icon.
 */
export function SeasonalWelcome() {
  const theme = useAppTheme();
  const [handled, setHandled] = useState<string | null>(null);
  const [anotherSheetOpen, setAnotherSheetOpen] = useState(true);
  const welcome = theme.status === "ready" ? theme.welcome : null;
  const id = welcome ? `${welcome.theme}:${welcome.season_starts_on}` : null;
  const shown = useRef(false);

  useEffect(() => {
    if (!id || shown.current) return;
    // Decided once per offer when it first appears: another sheet already
    // open (e.g. a native permission prompt) takes precedence this visit.
    setAnotherSheetOpen(Boolean(document.querySelector(".sheet-backdrop")));
    shown.current = true;
  }, [id]);

  if (!welcome || !id || handled === id || anotherSheetOpen) return null;

  const name = theme.themes.find((option) => option.key === welcome.theme)?.name ?? "Seasonal";
  const Artwork = presentationFor(welcome.theme).HomeHeroDecoration;

  async function respond(change: { enable?: boolean; classic?: boolean }) {
    if (!welcome) return;
    const key: ThemeKey = welcome.theme;
    // Hidden at once; if saving fails it is simply offered again later.
    setHandled(id);
    await theme.update({
      acknowledgeWelcome: key,
      ...(change.enable ? { seasonalThemesEnabled: true, selectedTheme: key } : {}),
      ...(change.classic ? { selectedTheme: "classic" as ThemeKey } : {}),
    });
  }

  const invite = welcome.mode === "invite";
  return (
    <BottomSheet
      title={welcome.title}
      onDismiss={() => void respond({})}
      footer={
        <div className="seasonal-welcome-actions">
          <button
            type="button"
            disabled={theme.updating}
            onClick={() => void respond(invite ? { enable: true } : {})}
          >
            {invite ? `Enable ${name} theme` : `Enjoy ${name}!`}
          </button>
          <button
            type="button"
            className="secondary"
            disabled={theme.updating}
            onClick={() => void respond(invite ? {} : { classic: true })}
          >
            {invite ? "Maybe later" : "Return to Classic"}
          </button>
        </div>
      }
    >
      <div className="seasonal-welcome">
        {Artwork ? (
          <span className="seasonal-welcome-art" aria-hidden="true">
            <Artwork />
          </span>
        ) : null}
        <p className="seasonal-welcome-message">{welcome.message}</p>
      </div>
    </BottomSheet>
  );
}
