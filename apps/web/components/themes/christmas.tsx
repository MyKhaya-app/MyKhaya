/**
 * Christmas presentation: the Owner-approved artwork (Seasonal Themes Phase
 * 5, approved 2026-12-01). Decorative only, drawn through the existing
 * branding slots; see docs/architecture/app-themes.md ("Christmas
 * presentation").
 *
 * - The logo is an opaque derivative of the supplied Christmas-Light artwork,
 *   laid on Classic's exact cream with Classic's roof width, so it fills the
 *   existing logo containers exactly as the Classic mark does. The supplied
 *   source artwork stays separate (public/images/theme/) and is not used.
 * - The decorations are static, hand-authored inline SVG (no scripts, links,
 *   external references, styles or filters), like HeaderBotanical and
 *   HeroFlower: they render offline in the native shells and need no request.
 *   Each reuses its slot's existing class, so the slot's size, position,
 *   clipping, stacking and opacity apply unchanged.
 */

import christmasLogo from "./assets/christmas-logo.png";

/**
 * The derived logo (from the supplied Christmas-Light artwork, which is not
 * served). A static import, so Next.js serves it content-hashed from
 * /_next/static/media on every host, including the PCC admin host (whose
 * middleware serves no /images/ path), with no middleware or CSP change.
 * Under Vitest the import is a plain URL string.
 */
export const CHRISTMAS_LOGO_SRC: string =
  typeof christmasLogo === "string" ? christmasLogo : christmasLogo.src;

/**
 * Replaces HeaderBotanical's drawing inside .app-header: a fir bough from the
 * same bottom-right corner and three small snowflakes. currentColor only, so
 * the slot's cream colour and 10% opacity apply. All artwork sits below
 * y = 40, the part of the 88 px box the compact header shows.
 */
export function ChristmasHeaderEvergreen() {
  return (
    <svg className="app-header-botanical" viewBox="0 0 160 120" aria-hidden="true" focusable="false">
      <g fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
        <path
          strokeWidth="2.5"
          d="M158 118 C 140 104, 124 86, 118 60 M151.6 112.8 l-11.2 1.8 M151.6 112.8 l0.2 -11.4 M144.5 106.2 l-10.6 0.9 M144.5 106.2 l0.9 -10.6 M137.9 99 l-9.8 0 M137.9 99 l1.7 -9.7 M131.8 91.2 l-9 -0.8 M131.8 91.2 l2.4 -8.8 M126.6 82.6 l-8.2 -1.7 M126.6 82.6 l3 -7.8 M122.2 73.3 l-7.2 -2.4 M122.2 73.3 l3.6 -6.7 M118.8 63.1 l-6.2 -2.9 M118.8 63.1 l3.9 -5.6"
        />
        <path
          strokeWidth="2.2"
          d="M138 98 C 126 96, 112 90, 104 78 M130.6 96.3 l-6.8 4.5 M130.6 96.3 l-3.3 -7.5 M123.5 93.7 l-6.7 3.3 M123.5 93.7 l-2.1 -7.1 M116.7 90.1 l-6.3 2 M116.7 90.1 l-0.9 -6.6 M110.4 85.4 l-5.8 0.8 M110.4 85.4 l0.2 -5.9 M105 79.4 l-5.1 -0.3 M105 79.4 l1.2 -5"
        />
        <path
          strokeWidth="2.2"
          d="M152 112 C 148 100, 150 90, 156 80 M150 101.7 l-5.5 -4.2 M150 101.7 l5.1 -4.7 M151.1 91.2 l-3.3 -4.7 M151.1 91.2 l5.2 -2.4 M155.3 81.2 l-1.6 -4.3 M155.3 81.2 l4.5 -0.8"
        />
        <path
          strokeWidth="1.6"
          d="M84 58 L84 51.5 M84 54 l-1.3 1.6 M84 54 l1.3 1.6 M84 58 L78.4 54.8 M80.5 56 l0.7 2 M80.5 56 l2 -0.4 M84 58 L78.4 61.2 M80.5 60 l2 0.4 M80.5 60 l0.7 -2 M84 58 L84 64.5 M84 62 l1.3 -1.6 M84 62 l-1.3 -1.6 M84 58 L89.6 61.2 M87.5 60 l-0.7 -2 M87.5 60 l-2 0.4 M84 58 L89.6 54.8 M87.5 56 l-2 -0.4 M87.5 56 l-0.7 2 M140 48 L140 43.5 M140 45.2 l-0.9 1.1 M140 45.2 l0.9 1.1 M140 48 L136.1 45.8 M137.6 46.6 l0.5 1.4 M137.6 46.6 l1.4 -0.3 M140 48 L136.1 50.2 M137.6 49.4 l1.4 0.3 M137.6 49.4 l0.5 -1.4 M140 48 L140 52.5 M140 50.8 l0.9 -1.1 M140 50.8 l-0.9 -1.1 M140 48 L143.9 50.2 M142.4 49.4 l-0.5 -1.4 M142.4 49.4 l-1.4 0.3 M140 48 L143.9 45.8 M142.4 46.6 l-1.4 -0.3 M142.4 46.6 l-0.5 1.4 M70 90 L70 86.6 M70 90 L67.1 88.3 M70 90 L67.1 91.7 M70 90 L70 93.4 M70 90 L72.9 91.7 M70 90 L72.9 88.3"
        />
      </g>
    </svg>
  );
}

/** The tree, star, baubles, present and snow, in HeroFlower's palette plus
 * the brand terracotta. Shared by the More and Home decorations. */
function TreeArt() {
  return (
    <>
      <rect x="94" y="94" width="8" height="12" rx="2" fill="#a9c2a2" opacity="0.6" />
      <path
        d="M98 26 Q100 27.5 112 52 Q115 54 111 54 L85 54 Q81 54 84 52 Q96 27.5 98 26 Z M98 40 Q100 41.5 120 72 Q123 74 119 74 L77 74 Q73 74 76 72 Q96 41.5 98 40 Z M98 56 Q100 57.5 128 94 Q131 96 127 96 L69 96 Q65 96 68 94 Q96 57.5 98 56 Z"
        fill="#a9c2a2"
        opacity="0.85"
      />
      <path
        d="M98 13 L100.1 18.1 L105.6 18.5 L101.4 22.1 L102.7 27.5 L98 24.6 L93.3 27.5 L94.6 22.1 L90.4 18.5 L95.9 18.1 Z"
        fill="#e9b44c"
      />
      <g fill="#faf7f1" opacity="0.94">
        <circle cx="92" cy="48" r="2.4" />
        <circle cx="107" cy="64" r="2.4" />
        <circle cx="84" cy="84" r="2.4" />
        <circle cx="116" cy="88" r="2.4" />
      </g>
      <g fill="#e9b44c">
        <circle cx="104" cy="38" r="2.1" />
        <circle cx="88" cy="68" r="2.1" />
        <circle cx="101" cy="82" r="2.1" />
      </g>
      <rect x="50" y="88" width="24" height="20" rx="3" fill="#e07a5f" opacity="0.92" />
      <g fill="#faf7f1" opacity="0.94">
        <rect x="60" y="88" width="4" height="20" />
        <rect x="50" y="95" width="24" height="4" />
        <ellipse cx="57.5" cy="85.5" rx="5" ry="3" transform="rotate(-20 57.5 85.5)" />
        <ellipse cx="66.5" cy="85.5" rx="5" ry="3" transform="rotate(20 66.5 85.5)" />
      </g>
      <g fill="#faf7f1" opacity="0.7">
        <circle cx="40" cy="44" r="1.8" />
        <circle cx="128" cy="30" r="1.6" />
        <circle cx="134" cy="66" r="1.8" />
      </g>
    </>
  );
}

/** Replaces HeroFlower in the More hero: same class, viewBox and footprint.
 * pointer-events="none" (a presentation attribute) keeps it from ever
 * intercepting a tap. */
export function ChristmasHeroTree() {
  return (
    <svg className="hero-flower" viewBox="0 0 140 120" aria-hidden="true" focusable="false" pointerEvents="none">
      <TreeArt />
    </svg>
  );
}

/**
 * The Home hero tree (Owner-approved new decorative slot). Rendered inside
 * .home-family-strip; .home-hero-decoration in styles.css places it out of
 * flow beside the avatars and hides it where the family row needs the room.
 * Same drawing as the More tree, with the viewBox trimmed to the artwork.
 */
export function ChristmasHomeTree() {
  return (
    <svg
      className="home-hero-decoration"
      viewBox="36 10 104 104"
      aria-hidden="true"
      focusable="false"
      pointerEvents="none"
    >
      <TreeArt />
    </svg>
  );
}

/* ------------------------------------------------------------------------
 * "First Snow": the visual enhancements that are part of the Christmas theme
 * (not a separate theme). Supplied to the shared screens through the theme
 * registry's optional slots (registry.tsx), never by Christmas-specific
 * checks in those screens:
 *
 * - snow and drift on the green fields: CSS background layers on the
 *   existing header, Home hero and More hero (FIRST_SNOW_FIELD_CLASS, the
 *   static SVGs in ./assets and "First Snow" in app/styles.css). No element
 *   is added and nothing is repositioned, so every platform (including the
 *   native header and its bough) keeps its existing layout;
 * - the mistletoe in place of the greeting's leaf;
 * - the "sleeps till Christmas" countdown under the Home date;
 * - the Christmas Day tree, tint and label in Month view.
 *
 * Static inline SVG, no animation, aria-hidden and never tappable.
 * --------------------------------------------------------------------- */

/** The class the registry gives the green fields for the snow background. */
export const FIRST_SNOW_FIELD_CLASS = "theme-first-snow";

/** Replaces the Home greeting's leaf (🌿), in the same place. */
export function MistletoeIcon() {
  return (
    <svg className="christmas-mistletoe" viewBox="0 0 24 24" aria-hidden="true" focusable="false" pointerEvents="none">
      <path d="M12 4v9M12 9l-5 5M12 9l5 5" stroke="#9DBA7E" strokeWidth="1.4" strokeLinecap="round" fill="none" />
      <path d="M12 10c-3 0-7 2-8 6 4 0 7-2 8-6Z" fill="#B7CF92" />
      <path d="M12 10c3 0 7 2 8 6-4 0-7-2-8-6Z" fill="#A3C27F" />
      <path d="M12 12c-2 2-3 6-2 9 2-2 3-5 2-9Z" fill="#8DB07A" />
      <path d="M12 12c2 2 3 6 2 9-2-2-3-5-2-9Z" fill="#9DBA7E" />
      <circle cx="12" cy="13" r="2" fill="#FBFAF4" />
      <circle cx="9.6" cy="14.6" r="1.6" fill="#F1EFE4" />
      <circle cx="14.4" cy="14.6" r="1.6" fill="#FBFAF4" />
      <path d="M12 4c-2-2.6-4.6-2-4.6-.4S10 5 12 4Zm0 0c2-2.6 4.6-2 4.6-.4S14 5 12 4Z" fill="#D9534A" />
      <circle cx="12" cy="4" r="1.1" fill="#B23A31" />
    </svg>
  );
}

function GiftIcon() {
  return (
    <svg className="christmas-countdown-gift" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <rect x="2" y="7" width="12" height="8" rx="1.2" fill="#E58B76" />
      <rect x="1" y="4.5" width="14" height="3.2" rx="1" fill="#F0A08C" />
      <rect x="7" y="4.5" width="2" height="10.5" fill="#F7E6DC" />
      <path d="M8 4.5C6.6 2.2 4.4 2 4.4 3.3S6.4 4.6 8 4.5Zm0 0c1.4-2.3 3.6-2.5 3.6-1.2S9.6 4.6 8 4.5Z" fill="#F7E6DC" />
    </svg>
  );
}

/** "{n} sleeps till Christmas" under the Home greeting's date. */
export function ChristmasCountdownPill({ count }: { count: number }) {
  return (
    <div className="christmas-countdown">
      <GiftIcon />
      <span>
        {count} {count === 1 ? "sleep" : "sleeps"} till Christmas
      </span>
    </div>
  );
}

/** The Christmas Day cell's tree (replaces the 🎅 above the date). */
export function ChristmasTreeMini() {
  return (
    <svg className="christmas-tree-mini" viewBox="0 0 14 14" aria-hidden="true" focusable="false" pointerEvents="none">
      <path d="M7 2.2 11.4 8.4H2.6Z" fill="#5C8F58" />
      <path d="M7 5 12.6 12.4H1.4Z" fill="#4E7A4F" />
      <circle cx="7" cy="1.6" r="1.3" fill="#E9C46A" />
      <circle cx="5" cy="10.2" r="0.95" fill="#D9534A" />
      <circle cx="9.2" cy="8.9" r="0.85" fill="#F7F4EC" />
    </svg>
  );
}
