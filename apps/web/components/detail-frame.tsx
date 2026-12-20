"use client";

import type { ReactNode } from "react";
import { AppShellContent } from "./app-shell";

/**
 * Where a list's or wishlist's detail is shown:
 * - "page": its own route (`/lists/[id]`, `/wish-lists/[id]`), exactly as
 *   released, on every screen and in the native app;
 * - "pane": beside its index in the browser's desktop layer (1280px and
 *   wider), as a card labelled by its heading. Only the frame differs; the
 *   content, its requests and its sheets are the same component.
 */
export type DetailVariant = "page" | "pane";

export function DetailFrame({
  variant,
  pageClassName,
  paneClassName,
  labelledBy,
  children,
}: {
  variant: DetailVariant;
  pageClassName: string;
  paneClassName: string;
  /** The id of the pane's heading, when it has one yet. */
  labelledBy?: string;
  children: ReactNode;
}) {
  if (variant === "pane") {
    return (
      <section className={`card desk-detail-pane ${paneClassName}`} aria-labelledby={labelledBy}>
        {children}
      </section>
    );
  }
  return (
    <AppShellContent>
      <main className={pageClassName}>{children}</main>
    </AppShellContent>
  );
}
