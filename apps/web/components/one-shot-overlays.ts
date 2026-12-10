"use client";

import { createContext, useContext } from "react";

/**
 * Whether AppShell's one-shot native onboarding overlays (the biometric
 * offer, then the notification permission prompt; see app-shell.tsx) have
 * settled: each has either shown and been answered, or decided it has
 * nothing to show. Later one-shot overlays (the seasonal welcome) wait for
 * this, so none of them ever competes with those prompts for the screen.
 *
 * True outside AppShell, where none of those overlays exist.
 */
export const OneShotOverlaysSettledContext = createContext(true);

export function useOneShotOverlaysSettled(): boolean {
  return useContext(OneShotOverlaysSettledContext);
}
