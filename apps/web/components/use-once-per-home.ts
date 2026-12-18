"use client";

import { useEffect, useRef, useState } from "react";

// A request made once per Home and visit, only while it is wanted: Home's
// desktop sections and Meal plans' Family favourites (browser, 1280px and
// wider). Crossing 1280px again reuses the answer rather than asking again.

export type Loadable<T> = { state: "idle" | "loading" } | { state: "ready"; value: T } | { state: "error" };

/**
 * Loads `load(homeId)` the first time `enabled` is true for a Home and keeps
 * the result while `enabled` goes false and true again (a window crossing
 * 1280px, an iPad Pro rotating). A new Home loads afresh.
 */
export function useOncePerHome<T>(homeId: string | null | undefined, enabled: boolean, load: (homeId: string) => Promise<T>): Loadable<T> {
  const [result, setResult] = useState<{ homeId: string; value: Loadable<T> } | null>(null);
  const loader = useRef(load);
  loader.current = load;
  // The Home last requested. Leaving the layer mid-request does not cancel
  // it (its answer is kept for next time); an answer for a Home that is no
  // longer the requested one is dropped.
  const requested = useRef<string | null>(null);

  useEffect(() => {
    if (!enabled || !homeId || requested.current === homeId) return;
    requested.current = homeId;
    setResult({ homeId, value: { state: "loading" } });
    const settle = (value: Loadable<T>) => {
      if (requested.current === homeId) setResult({ homeId, value });
    };
    loader
      .current(homeId)
      .then((value) => settle({ state: "ready", value }))
      .catch(() => settle({ state: "error" }));
  }, [enabled, homeId]);

  return result && result.homeId === homeId ? result.value : { state: "idle" };
}
