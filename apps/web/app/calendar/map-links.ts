// Location Services Release A (docs/architecture/location-services.md,
// LOC-010/LOC-011): map search links for an event's existing, user-entered
// location text. No provider, API key, lookup or request is involved here —
// the links are plain HTTPS URLs that only leave MyKhaya when the person taps
// one (see EventDetails in page.tsx, which opens them via openExternalUrl).
//
// The destinations are fixed and approved; the location text only ever
// becomes an encoded query value, never part of the host or path. Nothing
// else about the event (title, people, ids, tokens) is ever included.

export type MapProvider = "apple" | "google";

export type MapSearchLink = {
  provider: MapProvider;
  label: string;
  url: string;
};

// Same ceiling as CalendarEvent.location_text (String(200)).
export const MAP_QUERY_MAX_LENGTH = 200;

// Documented search URLs:
// - Apple Maps: https://developer.apple.com/library/archive/featuredarticles/iPhoneURLScheme_Reference/MapLinks/MapLinks.html
// - Google Maps: https://developers.google.com/maps/documentation/urls/get-started (Search action, api=1)
const APPLE_MAPS_SEARCH = "https://maps.apple.com/?q=";
const GOOGLE_MAPS_SEARCH = "https://www.google.com/maps/search/?api=1&query=";

/** Collapses whitespace (including newlines and tabs) and strips control
 *  characters, so the query is exactly the text the person sees. */
export function normaliseMapQuery(text: string | null | undefined): string {
  if (!text) return "";
  const printable = Array.from(text, (character) => {
    const code = character.charCodeAt(0);
    return code < 0x20 || code === 0x7f ? " " : character;
  }).join("");
  return printable
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, MAP_QUERY_MAX_LENGTH);
}

/** Apple Maps and Google Maps search links for a location label, or an
 *  empty list when there is nothing to search for. */
export function mapSearchLinks(text: string | null | undefined): MapSearchLink[] {
  const query = normaliseMapQuery(text);
  if (!query) return [];
  const encoded = encodeURIComponent(query);
  return [
    { provider: "apple", label: "Apple Maps", url: `${APPLE_MAPS_SEARCH}${encoded}` },
    { provider: "google", label: "Google Maps", url: `${GOOGLE_MAPS_SEARCH}${encoded}` },
  ];
}
