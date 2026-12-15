"use client";

import { useEffect, useLayoutEffect, type RefObject } from "react";
import { startKeyboardReadings } from "@/components/keyboard-readings";
import { isNativeShell } from "@/components/native-runtime";
import { KEYBOARD_THRESHOLD } from "@/components/use-native-keyboard";

/**
 * Places the Calendar location suggestions next to their input
 * (docs/architecture/location-services.md §21.18 to §21.20).
 *
 * The panel is an absolutely positioned child of the input's own wrapper, so
 * CSS keeps it attached and as wide as the input, it scrolls with the sheet,
 * and it stays inside the dialog's focus order. This only decides which side
 * it opens on and how tall it may be, from the room actually left in the
 * sheet's scrolling body: below the header, above the footer and, because the
 * sheet follows the visual viewport, above the on-screen keyboard. Keeping it
 * inside that body is also what stops the sheet's overflow clipping it.
 *
 * On a mobile layout the panel opens upwards whenever a suggestion fits there.
 * That never depends on detecting a keyboard: a WebView may report it late,
 * wrongly or not at all, and then everything measured below the input can
 * really be behind it. What is above a field being typed in is not.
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
/** On a mobile layout, above is used whenever it has at least this much: the
 *  first group's heading and one suggestion. */
export const MIN_ABOVE = 96;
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

/** Upwards first: above whenever a suggestion fits there. Otherwise (desktop)
 *  below when there is enough room. Failing that, the side with more. */
export function choosePlacement(region: Span, input: Span, upwardsFirst = false): { placement: Placement; maxHeight: number } {
  const { above, below } = roomAround(region, input);
  const preferred = upwardsFirst ? above >= MIN_ABOVE : below < COMFORTABLE_HEIGHT && above > below;
  const placement = preferred || (upwardsFirst && above >= below) ? "above" : "below";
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
 * The same, upwards first: scrolls so there is as much room above the input as
 * the panel can use. `region` ends where the keyboard is, or might be, and the
 * input is not moved down past that, except as far as one suggestion needs.
 * `bodyBottom` is where the sheet's body ends: an input between the two is
 * where the device itself put it, so it is left there.
 */
export function scrollForRoomAbove(
  region: Span,
  input: Span,
  scrollTop: number,
  maxScrollTop: number,
  bodyBottom = region.bottom,
): number {
  const first = region.top + EDGE_GAP;
  const last = region.bottom - EDGE_GAP;
  const most = Math.max(0, bodyBottom - EDGE_GAP - first - (input.bottom - input.top) - PANEL_GAP);
  const least = Math.min(MIN_ABOVE, most);
  const { above } = roomAround(region, input);
  const wanted =
    input.bottom > bodyBottom - EDGE_GAP
      ? Math.min(input.bottom - last, above - least)
      : Math.min(0, Math.max(above - Math.min(MAX_PANEL_HEIGHT, most), Math.min(above - least, input.bottom - last)));
  const delta = Math.min(maxScrollTop - scrollTop, Math.max(-scrollTop, wanted));
  // Near the top of a form there may be nothing above to float over.
  return above - delta >= least ? delta : scrollForRoom(region, input, scrollTop, maxScrollTop);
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

/** The page has been told about an on-screen keyboard. Used only to measure
 *  more exactly, never to decide that a mobile layout opens upwards. */
function keyboardReported(): boolean {
  const viewport = window.visualViewport;
  return Boolean(
    viewport && Math.abs(viewport.scale - 1) < 0.01 && window.innerHeight - viewport.height > KEYBOARD_THRESHOLD,
  );
}

/** A mobile layout. Any one of these is enough, so no single wrong answer from
 *  a WebView can turn it off: the native app, a phone-width page (the same
 *  width as the shared phone form rules) or a touch screen. */
export function isMobileLayout(): boolean {
  const matches = (query: string) => Boolean(window.matchMedia?.(query).matches);
  return isNativeShell() || window.innerWidth <= 800 || matches("(pointer: coarse)");
}

/**
 * On a mobile layout, corrects what can be seen for what a WebView can get
 * wrong.
 * - An unreported keyboard might cover the lower half of the screen, so
 *   nothing below that counts as usable.
 * - The input is being typed in, so it can be seen. A page offset that leaves
 *   it no room is wrong, and the sheet's own top is used.
 */
export function trustedRegion(seen: Span, body: Span, input: Span, reported: boolean, screenHeight: number): Span {
  return {
    top: roomAround(seen, input).above >= MIN_ABOVE ? seen.top : Math.min(seen.top, body.top),
    bottom: reported ? seen.bottom : Math.min(seen.bottom, Math.max(body.top, screenHeight / 2)),
  };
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
      const reported = keyboardReported();
      if (isMobileLayout()) {
        const sheetBody = body?.getBoundingClientRect() ?? seen;
        Object.assign(seen, trustedRegion(seen, sheetBody, input.getBoundingClientRect(), reported, window.innerHeight));
      }
      // With the footer hidden, nothing else keeps clear of the keyboard's bar.
      // Leave it room only once the input and one suggestion have theirs.
      if (sheet?.dataset.locationPanel !== "cramped" || !reported) return seen;
      const spare = seen.bottom - seen.top - input.offsetHeight - MIN_ABOVE - PANEL_GAP - 2 * EDGE_GAP;
      return { top: seen.top, bottom: seen.bottom - Math.max(0, Math.min(ACCESSORY_BAR, spare)) };
    };
    const place = () => {
      const reported = keyboardReported();
      const { placement, maxHeight } = choosePlacement(region(), input.getBoundingClientRect(), isMobileLayout() || reported);
      panel.dataset.placement = placement;
      // iOS can also move the page to show the field. Unreported, that takes the
      // top of a tall panel off the screen. The half of the screen that a
      // keyboard leaves must hold the input and the panel.
      const half = window.innerHeight / 2 - input.offsetHeight - PANEL_GAP - 2 * EDGE_GAP;
      const limit = isMobileLayout() && !reported ? Math.max(MIN_ABOVE, Math.floor(half)) : MAX_PANEL_HEIGHT;
      panel.style.maxHeight = `${Math.min(maxHeight, limit)}px`;
      readings?.update();
    };
    // On opening, when the space itself changes (keyboard, rotation) and, on a
    // mobile layout, on typing. Never while the person is scrolling the sheet
    // themselves.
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
        const reported = keyboardReported();
        const bodyBottom = reported ? undefined : body.getBoundingClientRect().bottom;
        const delta = isMobileLayout() || reported
          ? scrollForRoomAbove(region(), box, body.scrollTop, maxScrollTop, bodyBottom)
          : scrollForRoom(region(), box, body.scrollTop, maxScrollTop);
        if (Math.abs(delta) >= 1) body.scrollTop += delta;
      }
      place();
    };

    // Focusing a field or opening a keyboard, the device also scrolls the sheet
    // by itself, after the panel has opened. If that leaves no room above, make
    // it again. A person's own scroll is left alone until they type.
    let scrolledByPerson = false;
    const onPersonScroll = () => {
      scrolledByPerson = true;
    };
    const onBodyScroll = () => {
      const noRoomAbove = roomAround(region(), input.getBoundingClientRect()).above < MIN_ABOVE;
      if (!scrolledByPerson && noRoomAbove && isMobileLayout()) makeRoom();
      else place();
    };
    const onTyping = () => {
      scrolledByPerson = false;
      if (isMobileLayout()) makeRoom();
    };

    makeRoom();
    const viewport = window.visualViewport;
    viewport?.addEventListener("resize", makeRoom);
    viewport?.addEventListener("scroll", place);
    window.addEventListener("resize", makeRoom);
    body?.addEventListener("scroll", onBodyScroll, { passive: true });
    body?.addEventListener("touchmove", onPersonScroll, { passive: true });
    body?.addEventListener("wheel", onPersonScroll, { passive: true });
    input.addEventListener("input", onTyping);
    return () => {
      viewport?.removeEventListener("resize", makeRoom);
      viewport?.removeEventListener("scroll", place);
      window.removeEventListener("resize", makeRoom);
      body?.removeEventListener("scroll", onBodyScroll);
      body?.removeEventListener("touchmove", onPersonScroll);
      body?.removeEventListener("wheel", onPersonScroll);
      input.removeEventListener("input", onTyping);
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
