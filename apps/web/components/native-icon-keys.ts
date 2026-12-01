/** Seasonal themes that have an approved native iOS Home Screen icon in this
 * release (Phase 6). Kept free of Capacitor so PCC can import it without the
 * native runtime; the bridge (native-app-icon.ts) and the native allowlist
 * (AppIconPlugin.swift) use the same keys. */
export type NativeIconKey = "classic" | "christmas";
export const NATIVE_ICON_KEYS: readonly NativeIconKey[] = ["classic", "christmas"];
