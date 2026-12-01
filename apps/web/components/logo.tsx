/** The Classic MyKhaya mark — the permanent default for every surface. */
export const CLASSIC_LOGO_SRC = "/images/mykhaya-logo.png";

/**
 * `src` exists only so the authenticated consumer shell's branding slots can
 * pass a registered theme's mark (components/themes). Every other surface —
 * PCC, marketing, auth, legal, onboarding — renders the Classic mark.
 */
export function Logo({ compact = false, src = CLASSIC_LOGO_SRC }: { compact?: boolean; src?: string }) {
  return (
    <span className="brand" aria-label="MyKhaya">
      <img className="brand-mark" src={src} alt="" aria-hidden="true" />
      {!compact && <span>MyKhaya</span>}
    </span>
  );
}
