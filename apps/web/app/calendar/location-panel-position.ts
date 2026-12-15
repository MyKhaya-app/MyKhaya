"use client";

import { useEffect, useLayoutEffect, type RefObject } from "react";
import { startKeyboardReadings } from "@/components/keyboard-readings";
import { KEYBOARD_THRESHOLD } from "@/components/use-native-keyboard";

/**
 * Places the Calendar location suggestions next to their input
 * (docs/architecture/location-services.md §21.18).
 *
 * The panel is an absolutely positioned child of the input's own wrapper, so
 * CSS keeps it attached and as wide as the input, it scrolls with the sheet,
 * and it stays inside the dialog's focus order. This only decides which side
 * it opens on and how tall it may be, from the room actually left in the
 * sheet's scrolling body: below the header, above the footer and, because the
 * sheet follows the visual viewport, above the on-screen keyboard. Keeping it
 * inside that body is also what stops the sheet's overflow clipping it.
 *
 * With an on-screen keyboard the panel opens upwards. A WebView may report the
 * keyboard late, or not at all, and then everything measured below the input
 * can really be behind it. What is above a field being typed in is not.
 *
 * It writes to the DOM directly and never sets React state, so moving the
 * panel cannot re-run a search.
 */

/** Space between the input and the panel (matches --location-panel-gap). */
export const PANEL_GAP = 6;
/** Space kept between the edge of the visible sheet body and the panel, and
 *  the input, whose focus ring would otherwise be cut off. */
const EDGE_GAP = 6;
/** Room that is plenty: below is used whenever it has at least this much. */
export const COMFORTABLE_HEIGHT = 240;
export const MAX_PANEL_HEIGHT = 360;
/** With a keyboard open, above is used whenever it has at least this much: the
 *  first group's heading and one suggestion. */
export const MIN_ABOVE_KEYBOARD = 96;
/** Room for iOS's bar above the keyboard (previous, next, Done), in case the
 *  visual viewport leaves it out. Beside the sheet's footer it is not needed:
 *  the footer is taller. */
const ACCESSORY_BAR = 56;
/** Owner-approved exception, landscape only: less screen than this beside the sheet's header and footer cannot show the
 *  input and a suggestion. */
const CRAMPED_HEIGHT = 140;

export type Placement = "below" | "above";
export type Span = { top: number; bottom: number };

export function roomAround(region: Span, input: Span) {
  return {
    above: input.top - region.top - PANEL_GAP - EDGE_GAP,
    below: region.bottom - input.bottom - PANEL_GAP - EDGE_GAP,
  };
}

/** With a keyboard, above whenever a suggestion fits there. Without one, below
 *  when there is enough room. Otherwise the side with more. */
export function choosePlacement(region: Span, input: Span, keyboard = false): { placement: Placement; maxHeight: number } {
  const { above, below } = roomAround(region, input);
  const preferred = keyboard ? above >= MIN_ABOVE_KEYBOARD : below < COMFORTABLE_HEIGHT && above > below;
  const placement = preferred || (keyboard && above >= below) ? "above" : "below";
  const room = placement === "below" ? below : above;
  return { placement, maxHeight: Math.max(0, Math.min(MAX_PANEL_HEIGHT, Math.floor(room))) };
}

/**
 * How far to scroll the sheet body so the whole input is visible with a
 * usable side. 0 when it already is; otherwise the shortest scroll that gets
 * there, or the one that comes closest. Positive scrolls down.
 */
export function scrollForRoom(region: Span, input: Span, scrollTop: number, maxScrollTop: number): number {
  const first = region.top + EDGE_GAP;
  const last = region.bottom - EDGE_GAP;
  const target = Math.max(0, Math.min(COMFORTABLE_HEIGHT, last - first - (input.bottom - input.top) - PANEL_GAP));
  const { above, below } = roomAround(region, input);
  const inputVisible = input.top >= first && input.bottom <= last;
  if (inputVisible && Math.max(above, below) >= target) return 0;

  const clamp = (delta: number) => Math.min(maxScrollTop - scrollTop, Math.max(-scrollTop, delta));
  const openBelow = clamp(input.top < first ? input.top - first : Math.max(0, target - below));
  const openAbove = clamp(input.bottom > last ? input.bottom - last : Math.min(0, above - target));
  const belowRoom = Math.min(target, below + openBelow);
  const aboveRoom = Math.min(target, above - openAbove);
  if (Math.abs(belowRoom - aboveRoom) < 1) return Math.abs(openBelow) <= Math.abs(openAbove) ? openBelow : openAbove;
  return belowRoom > aboveRoom ? openBelow : openAbove;
}

/**
 * The same with a keyboard open: scrolls so there is room above the input.
 * `reported` says whether the keyboard is in the measurements. If it is not,
 * how far down the input can go is unknown, so it is moved only as far as one
 * suggestion needs.
 */
export function scrollForRoomAbove(
  region: Span,
  input: Span,
  scrollTop: number,
  maxScrollTop: number,
  reported: boolean,
): number {
  const first = region.top + EDGE_GAP;
  const last = region.bottom - EDGE_GAP;
  const most = Math.max(0, last - first - (input.bottom - input.top) - PANEL_GAP);
  const target = Math.min(reported ? COMFORTABLE_HEIGHT : MIN_ABOVE_KEYBOARD, most);
  const { above } = roomAround(region, input);
  const wanted = input.bottom > last ? input.bottom - last : Math.min(0, above - target);
  const delta = Math.min(maxScrollTop - scrollTop, Math.max(-scrollTop, wanted));
  // Near the top of a form there may be nothing above to float over.
  return above - delta >= Math.min(MIN_ABOVE_KEYBOARD, most)
    ? delta
    : scrollForRoom(region, input, scrollTop, maxScrollTop);
}

/**
 * Whether the sheet's header and footer may give way to the suggestions: only
 * on a landscape screen, and only when what they leave (normally because the
 * keyboard is open) cannot show the input and a suggestion.
 */
export function isCramped(
  screen: { width: number; height: number; visibleHeight: number },
  headerAndFooter: number,
): boolean {
  return screen.width > screen.height && screen.visibleHeight - headerAndFooter < CRAMPED_HEIGHT;
}

/** An on-screen keyboard: one the visual viewport reports, or, on a touch
 *  screen, assumed. The panel is only open while its field has focus. */
function keyboardState() {
  const viewport = window.visualViewport;
  const reported = Boolean(
    viewport && Math.abs(viewport.scale - 1) < 0.01 && window.innerHeight - viewport.height > KEYBOARD_THRESHOLD,
  );
  return { reported, open: reported || Boolean(window.matchMedia?.("(pointer: coarse)").matches) };
}

/** The part of the sheet body (or page) that can be seen right now. */
function visibleRegion(body: HTMLElement | null): Span {
  // Pinch-zooming also shrinks the visual viewport. That is not a keyboard,
  // and BottomSheet ignores it too: only an unzoomed one counts.
  const viewport = Math.abs((window.visualViewport?.scale ?? 1) - 1) < 0.01 ? window.visualViewport : null;
  const top = viewport?.offsetTop ?? 0;
  const bottom = top + (viewport?.height ?? window.innerHeight);
  if (!body) return { top, bottom };
  const rect = body.getBoundingClientRect();
  return { top: Math.max(top, rect.top), bottom: Math.min(bottom, rect.bottom) };
}

export function useLocationPanelPosition(
  inputRef: RefObject<HTMLElement | null>,
  panelRef: RefObject<HTMLElement | null>,
  open: boolean,
  /** The country picker is showing. Focusing it can scroll the sheet, so room
   *  is made again whenever it opens or closes. */
  pickingCountry: boolean,
) {
  useLayoutEffect(() => {
    const input = inputRef.current;
    const panel = panelRef.current;
    if (!open || !input || !panel) return;
    const body = input.closest<HTMLElement>(".sheet-content");
    const sheet = input.closest<HTMLElement>(".bottom-sheet");

    const readings = startKeyboardReadings({ input, panel, body, sheet });

    const region = () => {
      const seen = visibleRegion(body);
      // With the footer hidden, nothing else keeps clear of the keyboard's bar.
      // Leave it room only once the input and one suggestion have theirs.
      if (sheet?.dataset.locationPanel !== "cramped" || !keyboardState().reported) return seen;
      const spare = seen.bottom - seen.top - input.offsetHeight - MIN_ABOVE_KEYBOARD - PANEL_GAP - 2 * EDGE_GAP;
      return { top: seen.top, bottom: seen.bottom - Math.max(0, Math.min(ACCESSORY_BAR, spare)) };
    };
    const place = () => {
      const keyboard = keyboardState();
      const { placement, maxHeight } = choosePlacement(region(), input.getBoundingClientRect(), keyboard.open);
      panel.dataset.placement = placement;
      // iOS can also move the page to show the field. Unreported, that takes the
      // top of a tall panel off the screen, so stay close to the input.
      const limit = keyboard.open && !keyboard.reported ? COMFORTABLE_HEIGHT : MAX_PANEL_HEIGHT;
      panel.style.maxHeight = `${Math.min(maxHeight, limit)}px`;
      readings?.update();
    };
    // On opening, and when the space itself changes (keyboard, rotation).
    // Never while the person is scrolling the sheet themselves.
    const makeRoom = () => {
      if (body && sheet) {
        // Measured afresh each time, so they return as soon as there is room
        // (keyboard closed, rotated), and on cleanup whenever the panel closes.
        delete sheet.dataset.locationPanel;
        const screen = visibleRegion(null);
        const headerAndFooter = sheet.offsetHeight - body.offsetHeight;
        const visible = { width: window.innerWidth, height: window.innerHeight, visibleHeight: screen.bottom - screen.top };
        if (isCramped(visible, headerAndFooter)) sheet.dataset.locationPanel = "cramped";
        // The panel must not count towards how far the body can scroll.
        panel.style.maxHeight = "0px";
        const box = input.getBoundingClientRect();
        const maxScrollTop = Math.max(0, body.scrollHeight - body.clientHeight);
        const keyboard = keyboardState();
        const delta = keyboard.open
          ? scrollForRoomAbove(region(), box, body.scrollTop, maxScrollTop, keyboard.reported)
          : scrollForRoom(region(), box, body.scrollTop, maxScrollTop);
        if (Math.abs(delta) >= 1) body.scrollTop += delta;
      }
      place();
    };

    makeRoom();
    const viewport = window.visualViewport;
    viewport?.addEventListener("resize", makeRoom);
    viewport?.addEventListener("scroll", place);
    window.addEventListener("resize", makeRoom);
    body?.addEventListener("scroll", place, { passive: true });
    return () => {
      viewport?.removeEventListener("resize", makeRoom);
      viewport?.removeEventListener("scroll", place);
      window.removeEventListener("resize", makeRoom);
      body?.removeEventListener("scroll", place);
      if (sheet) delete sheet.dataset.locationPanel;
      readings?.stop();
    };
  }, [inputRef, open, panelRef, pickingCountry]);
}

/**
 * A press on the dimmed area outside the sheet while suggestions are open puts
 * the suggestions away. Without this the same press would also close the
 * sheet, and the unsaved event with it. The next press closes the sheet as
 * usual.
 */
export function useSheetSurvivesOutsidePress(inputRef: RefObject<HTMLElement | null>, open: boolean) {
  useEffect(() => {
    const backdrop = inputRef.current?.closest<HTMLElement>(".sheet-backdrop");
    if (!open || !backdrop) return;
    const onPointerDown = (event: PointerEvent) => {
      if (event.target !== backdrop) return;
      // The press itself closes the panel (the field loses focus), so this
      // must outlive the effect: it swallows that one press's click.
      const swallow = (click: Event) => {
        if (click.target === backdrop) click.stopPropagation();
      };
      backdrop.addEventListener("click", swallow, { capture: true, once: true });
      // A press that never becomes a click (a drag) must not swallow a later one.
      window.addEventListener("pointerdown", () => backdrop.removeEventListener("click", swallow, { capture: true }), {
        capture: true,
        once: true,
      });
    };
    backdrop.addEventListener("pointerdown", onPointerDown);
    return () => backdrop.removeEventListener("pointerdown", onPointerDown);
  }, [inputRef, open]);
}
