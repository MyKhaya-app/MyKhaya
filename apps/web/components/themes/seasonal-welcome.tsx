"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import type { AppearanceWelcome, ThemeKey } from "@mykhaya/shared-types";
import { BottomSheet } from "../bottom-sheet";
import { openDismissibleCount, subscribeDismissibles } from "../dismissal-stack";
import { useOneShotOverlaysSettled } from "../one-shot-overlays";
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
 * - Never stacks on another sheet and never competes with the native
 *   one-shot prompts: while an offer is pending it waits until AppShell's
 *   biometric offer and notification permission prompt have settled
 *   (one-shot-overlays.ts) and no other sheet is open (dismissal-stack.ts,
 *   where every BottomSheet registers while it is open), then appears by
 *   itself, without leaving Home. It listens only while pending.
 * - Never changes the native app icon.
 * - Reissues (PCC "Reissue welcome"): the offer's identity is the theme,
 *   season and announcement revision, so a reissued revision is a new offer
 *   in an already-open app (picked up by the provider's existing refresh,
 *   at most MAX_EVALUATION_TTL later), and the acknowledgement names exactly
 *   the revision presented. If saving the acknowledgement fails, the sheet
 *   is offered again from the next answer, through the same coordination.
 */
export function SeasonalWelcome() {
  const theme = useAppTheme();
  const overlaysSettled = useOneShotOverlaysSettled();
  // The offer the person answered. `answer` null: saved (or in flight), so
  // that offer is never shown again here. Otherwise saving failed: hidden
  // only while the same answer object is current, then offered again.
  const [handled, setHandled] = useState<{ id: string; answer: AppearanceWelcome | null } | null>(null);
  const [shownId, setShownId] = useState<string | null>(null);
  const welcome = theme.status === "ready" ? theme.welcome : null;
  const id = welcome ? `${welcome.theme}:${welcome.season_starts_on}:${welcome.revision ?? 0}` : null;
  const isHandled =
    handled !== null && handled.id === id && (handled.answer === null || handled.answer === welcome);
  const pending = id !== null && !isHandled && shownId !== id;
  // Other open sheets, watched only while the offer is pending. Once the
  // welcome is showing it stops listening, so its own sheet never counts.
  const openSheets = useSyncExternalStore(
    pending ? subscribeDismissibles : subscribeNothing,
    openDismissibleCount,
    noSheets,
  );

  useEffect(() => {
    if (pending && overlaysSettled && openSheets === 0) setShownId(id);
  }, [pending, overlaysSettled, openSheets, id]);

  if (!welcome || !id || isHandled || shownId !== id) return null;

  const name = theme.themes.find((option) => option.key === welcome.theme)?.name ?? "Seasonal";
  const Artwork = presentationFor(welcome.theme).HomeHeroDecoration;

  async function respond(change: { enable?: boolean; classic?: boolean }) {
    if (!welcome) return;
    const key: ThemeKey = welcome.theme;
    const presented = welcome;
    const answered = id;
    if (!answered) return;
    // Hidden at once.
    setHandled({ id: answered, answer: null });
    const result = await theme.update({
      acknowledgeWelcome: {
        theme: presented.theme,
        season_starts_on: presented.season_starts_on,
        revision: presented.revision ?? 0,
      },
      ...(change.enable ? { seasonalThemesEnabled: true, selectedTheme: key } : {}),
      ...(change.classic ? { selectedTheme: "classic" as ThemeKey } : {}),
    });
    if (!result.ok) {
      // Not recorded: offer it again from the next answer, waiting again
      // for other sheets and the native prompts.
      setHandled({ id: answered, answer: presented });
      setShownId(null);
    }
  }

  const invite = welcome.mode === "invite";
  return (
    <BottomSheet
      size="compact"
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

function subscribeNothing(): () => void {
  return () => undefined;
}

function noSheets(): number {
  return 0;
}
