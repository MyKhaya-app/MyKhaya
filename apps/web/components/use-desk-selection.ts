"use client";

import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useWideDesktopShellActive, wideDesktopShellViewport } from "./use-desktop-shell";

// The item a master-detail index shows beside itself in the browser's desktop
// layer (1280px and wider): Lists (`/lists?list=`) and Wishlists
// (`/wish-lists?wishlist=`). The selection lives in the URL, so a link opens
// it and Back returns to the previous one.
//
// - At 1280px and wider, a row links to `index?param=id` (a history entry).
// - Below 1280px and in the native app, rows link to the item's own page as
//   released (`detail/id`), and arriving at `index?param=id` goes there, so a
//   link shared from a desktop still opens the item.
// - Its own page (`detail/id`) keeps working everywhere: old links still work.
// - With nothing chosen, the desktop layer shows the index's first item
//   (`fallbackId`) without writing it into the URL, so arriving never
//   navigates again after the page has loaded.
// - Crossing 1280px with an item open keeps it mounted (its sheets and drafts
//   are not lost); it simply stops being laid out beside the index.

/** Ids are server-issued UUIDs; anything else in the URL is ignored. */
const SELECTION_ID = /^[A-Za-z0-9-]{1,64}$/;

export function selectionFrom(raw: string | null): string | null {
  return raw && SELECTION_ID.test(raw) ? raw : null;
}

export function useDeskSelection(param: string, indexPath: string, detailPath: string, fallbackId: string | null = null) {
  const desktopLayer = useWideDesktopShellActive();
  const router = useRouter();
  const searchParams = useSearchParams();
  const raw = searchParams.get(param);
  const selectedId = selectionFrom(raw);
  // The item last shown beside the index in the desktop layer, kept while
  // the window is narrower so an open sheet or draft in it survives.
  const [kept, setKept] = useState<string | null>(null);
  const shownId = selectedId ?? (desktopLayer ? fallbackId : null);

  useEffect(() => {
    if (desktopLayer && shownId) setKept(shownId);
  }, [desktopLayer, shownId]);

  // Arriving below the desktop layer (or in the app) with a selection: open
  // the item's own page instead, without an extra history entry.
  useEffect(() => {
    if (!selectedId || kept || wideDesktopShellViewport()) return;
    router.replace(`${detailPath}/${encodeURIComponent(selectedId)}`);
  }, [selectedId]);

  return {
    desktopLayer,
    selectedId,
    /** The item in the pane: the chosen one, else (desktop layer) the first, else the one kept across 1280px. */
    openId: desktopLayer ? shownId : selectedId === null || selectedId === kept ? kept : null,
    /** Where a row links: beside the index in the desktop layer, else its own page. */
    hrefFor: (id: string) =>
      desktopLayer ? `${indexPath}?${param}=${encodeURIComponent(id)}` : `${detailPath}/${encodeURIComponent(id)}`,
    /** Shows this item, or none, without a history entry (after a removal). */
    replaceWith: (id: string | null) =>
      router.replace(id ? `${indexPath}?${param}=${encodeURIComponent(id)}` : indexPath, { scroll: false }),
  };
}
