"use client";

import { useEffect, useState } from "react";
import { isNativeShell } from "./native-runtime";

// Mirrors the canonical browser desktop/tablet shell breakpoint — the same
// `@media (min-width: 760px)` block in app/styles.css that reveals the left
// navigation rail and the persistent Around the House dock (see
// AroundHouseDock, mounted by AppShell only when `!isNativeShell()`). There
// is no shared CSS/JS breakpoint constant to import from in this codebase,
// so this literal and that media query must be kept in sync by hand if the
// breakpoint ever changes — same as the rail's own 224px width already
// being duplicated between CSS rules for the same reason.
const DESKTOP_SHELL_MIN_WIDTH = 760;

/**
 * Synchronous read of the same condition useDesktopShellActive tracks, for a
 * one-off decision made before first paint (e.g. Calendar's initial view).
 * False on the server and inside the native shell.
 */
export function desktopShellViewport(): boolean {
  if (typeof window === "undefined" || isNativeShell()) return false;
  return window.matchMedia(`(min-width: ${DESKTOP_SHELL_MIN_WIDTH}px)`).matches;
}

/**
 * True exactly when the browser desktop/tablet shell — left rail, persistent
 * Around the House dock, wide-screen composition — is the active
 * presentation. Always false inside the native shell (matching
 * AroundHouseDock's own gate) and false on the server/before mount, so a
 * component using this to decide between two mutually-exclusive surfaces
 * (e.g. Home's Around the House card vs. the desktop dock) defaults to the
 * mobile/native presentation until the real viewport is known.
 */
export function useDesktopShellActive(): boolean {
  const [active, setActive] = useState(false);

  useEffect(() => {
    if (isNativeShell()) {
      setActive(false);
      return;
    }
    const query = window.matchMedia(`(min-width: ${DESKTOP_SHELL_MIN_WIDTH}px)`);
    const update = () => setActive(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  return active;
}

// The browser desktop layer (left rail with Around the house, header Add
// menu, wide page compositions). Mirrors the "Desktop web (>=1280px, browser
// only)" section of app/styles.css; keep the two in sync by hand, as above.
export const WIDE_DESKTOP_SHELL_MIN_WIDTH = 1280;

/**
 * Synchronous read of the same condition useWideDesktopShellActive tracks,
 * for a one-off decision made before the hook has settled (a default view,
 * or where a link should land). False on the server and inside the native
 * shell.
 */
export function wideDesktopShellViewport(): boolean {
  if (typeof window === "undefined" || isNativeShell()) return false;
  return window.matchMedia(`(min-width: ${WIDE_DESKTOP_SHELL_MIN_WIDTH}px)`).matches;
}

/**
 * True exactly when the browser desktop layer (1280px and wider) is active.
 * Like useDesktopShellActive: always false inside the native shell, and false
 * on the server and before mount, so anything it gates defaults to the
 * released presentation until the real viewport is known.
 *
 * Crossing 1279/1280px only re-renders what reads this value. Use it to show
 * or hide presentation, never to mount or unmount something that holds
 * state (an open sheet, a draft, a fetch).
 */
export function useWideDesktopShellActive(): boolean {
  const [active, setActive] = useState(false);

  useEffect(() => {
    if (isNativeShell()) {
      setActive(false);
      return;
    }
    const query = window.matchMedia(`(min-width: ${WIDE_DESKTOP_SHELL_MIN_WIDTH}px)`);
    const update = () => setActive(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  return active;
}

// A mouse or trackpad as the primary pointer: the same query as the rule in
// app/styles.css that turns a sized sheet into a centred dialog. Touch
// screens (an iPad Pro or Android tablet at 1280px and wider) keep the
// released sheets even in the desktop layer.
export const FINE_POINTER_QUERY = "(hover: hover) and (pointer: fine)";

/**
 * True when the primary pointer is a mouse or trackpad. False on the server,
 * before mount and inside the native shell, so anything it gates defaults to
 * the released touch presentation. Follows a change of pointer (a keyboard
 * and trackpad attached to a tablet).
 */
export function useFinePointer(): boolean {
  const [fine, setFine] = useState(false);

  useEffect(() => {
    if (isNativeShell()) {
      setFine(false);
      return;
    }
    const query = window.matchMedia(FINE_POINTER_QUERY);
    const update = () => setFine(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  return fine;
}
