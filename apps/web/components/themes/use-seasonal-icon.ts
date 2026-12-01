"use client";

import { useEffect, useState } from "react";
import { isSeasonalIcon, nativeAppIconAvailable, readNativeAppIcon } from "../native-app-icon";

/**
 * Whether this device currently shows a recognised seasonal Home Screen icon
 * (Seasonal Themes Phase 6, restoration Option A). Used by More to keep the
 * App Themes row reachable for Classic restoration while App Themes is off.
 *
 * - One native read when the caller mounts with `enabled`; never per render,
 *   never polled, no server request. Concurrent reads share one bridge call.
 * - The web, Android and an iOS build without the AppIcon plugin make no
 *   bridge call and get `false` straight away.
 * - `null` only while that single read is in flight on a capable iOS build.
 * - An unreadable or unrecognised icon counts as not seasonal.
 */
export function useSeasonalIconOnDevice(enabled: boolean): boolean | null {
  const [seasonal, setSeasonal] = useState<boolean | null>(() =>
    enabled && nativeAppIconAvailable() ? null : false,
  );

  useEffect(() => {
    if (!enabled || !nativeAppIconAvailable()) return;
    let live = true;
    void readNativeAppIcon().then((state) => {
      if (live) setSeasonal(isSeasonalIcon(state));
    });
    return () => {
      live = false;
    };
  }, [enabled]);

  return seasonal;
}
