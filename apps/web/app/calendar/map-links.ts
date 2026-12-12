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

// Location Services Release B: a selected place (EventOccurrence
// .location_snapshot) links to its coordinates rather than a text search, so
// the map opens at the chosen place. Same fixed hosts; coordinates are
// validated finite and in range, otherwise the text search is used.
export type MapPlace = { latitude: number; longitude: number };

function coordinatePair(place: MapPlace): string | null {
  const { latitude, longitude } = place;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
  if (Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
  return `${latitude.toFixed(6)},${longitude.toFixed(6)}`;
}

export function mapPlaceLinks(
  label: string | null | undefined,
  place: MapPlace | null | undefined,
): MapSearchLink[] {
  const pair = place ? coordinatePair(place) : null;
  if (!pair) return mapSearchLinks(label);
  const name = normaliseMapQuery(label);
  const apple = `https://maps.apple.com/?ll=${encodeURIComponent(pair)}${
    name ? `&q=${encodeURIComponent(name)}` : ""
  }`;
  const google = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(pair)}`;
  return [
    { provider: "apple", label: "Apple Maps", url: apple },
    { provider: "google", label: "Google Maps", url: google },
  ];
}
