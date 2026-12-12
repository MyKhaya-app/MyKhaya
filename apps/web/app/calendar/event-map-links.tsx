"use client";

import { useId } from "react";
import { ExternalLink } from "lucide-react";
import type { LocationSnapshot } from "@mykhaya/shared-types";
import { openExternalUrl } from "@/components/open-external-url";
import { mapPlaceLinks } from "./map-links";

/**
 * Location Services (docs/architecture/location-services.md, LOC-010/011):
 * explicit "open in maps" actions for an event's location. Nothing is
 * requested until the person taps a link. Same external-link pattern as the
 * wishlist product link: a real anchor (target="_blank") for ordinary
 * browsers, routed through openExternalUrl so the native shell opens it in
 * the in-app browser and never navigates the authenticated WebView away.
 *
 * Release A: a manually typed label is searched as text, with a hint that it
 * isn't a verified address. Release B: a place chosen from location search
 * opens at its coordinates, with its address and the required data credit.
 */
export function EventMapLinks({
  locationText,
  place = null,
}: {
  locationText: string;
  place?: LocationSnapshot | null;
}) {
  const hintId = useId();
  const links = mapPlaceLinks(locationText, place);
  if (links.length === 0) return null;
  return (
    <div className="event-view-map">
      {place?.address && <p className="event-view-map-address">{place.address}</p>}
      <div className="event-view-map-links">
        {links.map((link) => (
          <a
            key={link.provider}
            className="event-view-map-link"
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`${place ? "Open" : "Search"} ${link.label} for ${locationText} (opens outside MyKhaya)`}
            aria-describedby={hintId}
            data-map-provider={link.provider}
            onClick={(clickEvent) => {
              clickEvent.preventDefault();
              void openExternalUrl(link.url);
            }}
          >
            <ExternalLink size={14} aria-hidden="true" />
            {link.label}
          </a>
        ))}
      </div>
      <p className="event-view-map-hint" id={hintId}>
        {place
          ? "Opens your maps service at the place chosen from search. Maps services may show it slightly differently."
          : "Opens your maps service with this text. It isn't a verified address, so check the result."}
      </p>
      {place && place.attribution.length > 0 && (
        <p className="event-view-map-attribution">
          {place.attribution.map((source) => (
            <a
              key={source.url}
              href={source.url}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(clickEvent) => {
                clickEvent.preventDefault();
                void openExternalUrl(source.url);
              }}
            >
              {source.text}
            </a>
          ))}
        </p>
      )}
    </div>
  );
}
