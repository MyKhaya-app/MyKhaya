"use client";

import { useId } from "react";
import { ExternalLink } from "lucide-react";
import { openExternalUrl } from "@/components/open-external-url";
import { mapSearchLinks } from "./map-links";

/**
 * Location Services Release A (docs/architecture/location-services.md,
 * LOC-010/LOC-011): explicit "search in maps" actions for an event's
 * existing, user-entered location text. Nothing is requested until the
 * person taps a link; the text is not a verified place, and the hint says
 * so. Same external-link pattern as the wishlist product link: a real anchor
 * (target="_blank") for ordinary browsers, routed through openExternalUrl so
 * the native shell opens it in the in-app browser and never navigates the
 * authenticated WebView away.
 */
export function EventMapLinks({ locationText }: { locationText: string }) {
  const hintId = useId();
  const links = mapSearchLinks(locationText);
  if (links.length === 0) return null;
  return (
    <div className="event-view-map">
      <div className="event-view-map-links">
        {links.map((link) => (
          <a
            key={link.provider}
            className="event-view-map-link"
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Search ${link.label} for ${locationText} (opens outside MyKhaya)`}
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
        Opens your maps service with this text. It isn&apos;t a verified address, so check the result.
      </p>
    </div>
  );
}
