"use client";

import { useEffect, useLayoutEffect, type RefObject } from "react";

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

/** Below when there is enough room there, otherwise the side with more. */
export function choosePlacement(region: Span, input: Span): { placement: Placement; maxHeight: number } {
  const { above, below } = roomAround(region, input);
  const placement = below >= COMFORTABLE_HEIGHT || below >= above ? "below" : "above";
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

    const place = () => {
      const { placement, maxHeight } = choosePlacement(visibleRegion(body), input.getBoundingClientRect());
      panel.dataset.placement = placement;
      panel.style.maxHeight = `${maxHeight}px`;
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
        const delta = scrollForRoom(
          visibleRegion(body),
          input.getBoundingClientRect(),
          body.scrollTop,
          Math.max(0, body.scrollHeight - body.clientHeight),
        );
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
