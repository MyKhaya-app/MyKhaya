"use client";

import { useEffect, useId, useRef, useState, type InputHTMLAttributes, type KeyboardEvent } from "react";
import { MapPin, Search, X } from "lucide-react";
import { ApiError, api } from "@mykhaya/api-client";
import type { LocationAttribution, LocationAvailability, LocationSearchResult } from "@mykhaya/shared-types";
import { openExternalUrl } from "@/components/open-external-url";

/**
 * The Calendar location field (docs/architecture/location-services.md §3).
 *
 * Manual entry is the default and always available: typing a location never
 * contacts anything. Searching for a place is an explicit choice ("Search for a
 * place"), shows a short privacy note, and only then searches as the person
 * types (debounced, minimum length, one request at a time, superseded
 * requests cancelled and late answers ignored). Choosing a result never
 * saves the event; the form's own Save does that. A chosen place can be
 * renamed (the label is the text box), changed or removed.
 */

export type SelectedPlace = {
  name: string;
  address: string | null;
  latitude: number;
  longitude: number;
  // Present only for a place chosen in this editing session: the
  // server-held selection reference the save sends back.
  reference: string | null;
  attribution: LocationAttribution[];
};

type SearchStatus = "idle" | "short" | "loading" | "results" | "none" | "unavailable" | "busy";

type Props = {
  control: InputHTMLAttributes<HTMLInputElement>;
  homeId: string | null;
  value: string;
  onValueChange: (value: string) => void;
  place: SelectedPlace | null;
  onPlaceChange: (place: SelectedPlace | null) => void;
  // Location search is enabled for this Home and this destination (never for
  // events on a calendar shared from another Home).
  searchEnabled: boolean;
  // A recurring occurrence with its own location can go back to the series one.
  onUseSeriesLocation?: () => void;
  usingSeriesLocation?: boolean;
};

const DEFAULT_AVAILABILITY: LocationAvailability = {
  available: true,
  min_query_length: 3,
  debounce_ms: 450,
  max_results: 5,
  coverage: "worldwide",
  attribution: [
    { text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" },
  ],
};

function AttributionLinks({ attribution }: { attribution: LocationAttribution[] }) {
  return (
    <p className="location-field-attribution">
      {attribution.map((source) => (
        <a
          key={source.url}
          href={source.url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={(event) => {
            event.preventDefault();
            void openExternalUrl(source.url);
          }}
        >
          {source.text}
        </a>
      ))}
    </p>
  );
}

export function LocationField({
  control,
  homeId,
  value,
  onValueChange,
  place,
  onPlaceChange,
  searchEnabled,
  onUseSeriesLocation,
  usingSeriesLocation = false,
}: Props) {
  const listboxId = useId();
  const statusId = useId();
  const [searching, setSearching] = useState(false);
  const [availability, setAvailability] = useState<LocationAvailability | null>(null);
  const [status, setStatus] = useState<SearchStatus>("idle");
  const [results, setResults] = useState<LocationSearchResult[]>([]);
  const [activeIndex, setActiveIndex] = useState(-1);
  const sequence = useRef(0);
  const inFlight = useRef<AbortController | null>(null);

  const tunables = availability ?? DEFAULT_AVAILABILITY;

  // Leaving search mode, or the field unmounting, cancels any request.
  useEffect(() => () => inFlight.current?.abort(), []);

  useEffect(() => {
    if (!searching || !homeId || availability?.available === false) return;
    const query = value.trim();
    if (query.length < tunables.min_query_length) {
      inFlight.current?.abort();
      sequence.current += 1;
      setResults([]);
      setActiveIndex(-1);
      setStatus(query ? "short" : "idle");
      return;
    }
    const timer = window.setTimeout(() => {
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      const requestId = ++sequence.current;
      setStatus("loading");
      api
        .searchLocations(homeId, query, { signal: controller.signal })
        .then((response) => {
          if (requestId !== sequence.current) return;
          setResults(response.results);
          setActiveIndex(-1);
          setStatus(response.results.length ? "results" : "none");
        })
        .catch((error: unknown) => {
          if (requestId !== sequence.current || controller.signal.aborted) return;
          setResults([]);
          setActiveIndex(-1);
          setStatus(error instanceof ApiError && error.status === 429 ? "busy" : "unavailable");
        });
    }, tunables.debounce_ms);
    return () => window.clearTimeout(timer);
  }, [availability, homeId, searching, tunables.debounce_ms, tunables.min_query_length, value]);

  async function startSearch() {
    if (!homeId) return;
    setSearching(true);
    setStatus("idle");
    if (!availability) {
      try {
        const loaded = await api.locationAvailability(homeId);
        setAvailability(loaded);
        if (!loaded.available) setStatus("unavailable");
      } catch {
        setAvailability({ ...DEFAULT_AVAILABILITY, available: false });
        setStatus("unavailable");
      }
    }
  }

  function stopSearch() {
    inFlight.current?.abort();
    sequence.current += 1;
    setSearching(false);
    setResults([]);
    setActiveIndex(-1);
    setStatus("idle");
  }

  function choose(result: LocationSearchResult) {
    onValueChange(result.name);
    onPlaceChange({
      name: result.name,
      address: result.address,
      latitude: result.latitude,
      longitude: result.longitude,
      reference: result.reference,
      attribution: tunables.attribution,
    });
    stopSearch();
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (!searching) return;
    if (event.key === "ArrowDown" && results.length) {
      event.preventDefault();
      setActiveIndex((index) => (index + 1) % results.length);
    } else if (event.key === "ArrowUp" && results.length) {
      event.preventDefault();
      setActiveIndex((index) => (index <= 0 ? results.length - 1 : index - 1));
    } else if (event.key === "Enter") {
      // Never submit the event while choosing a place.
      event.preventDefault();
      const chosen = results[activeIndex];
      if (chosen) choose(chosen);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      stopSearch();
    }
  }

  const listOpen = searching && status === "results" && results.length > 0;
  const message: Record<SearchStatus, string> = {
    idle: `Type at least ${tunables.min_query_length} characters to search for a place.`,
    short: `Type at least ${tunables.min_query_length} characters to search for a place.`,
    loading: "Searching…",
    results: `${results.length} place${results.length === 1 ? "" : "s"} found. Use the arrow keys or tap to choose.`,
    none: "No matching places found. You can type the location yourself.",
    unavailable: "Place search isn't available right now. You can type the location yourself.",
    busy: "Too many searches at once. Wait a moment, or type the location yourself.",
  };

  return (
    <div className="location-field">
      <div className="location-field-input">
        {searching ? (
          <Search size={16} aria-hidden="true" className="location-field-icon" />
        ) : (
          <MapPin size={16} aria-hidden="true" className="location-field-icon" />
        )}
        <input
          {...control}
          name="location"
          placeholder={searching ? "Search for a place" : "Add a location"}
          maxLength={200}
          autoComplete="off"
          value={value}
          disabled={usingSeriesLocation}
          onChange={(event) => onValueChange(event.target.value)}
          onKeyDown={onKeyDown}
          {...(searching
            ? {
                role: "combobox",
                "aria-autocomplete": "list" as const,
                "aria-expanded": listOpen,
                "aria-controls": listboxId,
                "aria-activedescendant":
                  activeIndex >= 0 ? `${listboxId}-option-${activeIndex}` : undefined,
                "aria-describedby": [control["aria-describedby"], statusId]
                  .filter(Boolean)
                  .join(" "),
              }
            : {})}
        />
      </div>

      {searching && (
        <div className="location-field-search">
          <p className="location-field-note">
            Searches MyKhaya&apos;s private place search. Only what you type here is sent, never
            your event or family details.
          </p>
          <p className="location-field-status" id={statusId} role="status" aria-live="polite">
            {message[status]}
          </p>
          {listOpen && (
            <ul className="location-field-results" id={listboxId} role="listbox" aria-label="Places">
              {results.map((result, index) => (
                <li
                  key={result.reference}
                  id={`${listboxId}-option-${index}`}
                  role="option"
                  aria-selected={index === activeIndex}
                  className={`location-field-result${index === activeIndex ? " active" : ""}`}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => choose(result)}
                >
                  <strong>{result.name}</strong>
                  {result.address && <span>{result.address}</span>}
                  {result.precision === "approximate" && (
                    <span className="location-field-approximate">Approximate area</span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {(listOpen || status === "none") && <AttributionLinks attribution={tunables.attribution} />}
          <button type="button" className="tertiary location-field-action" onClick={stopSearch}>
            Type it myself instead
          </button>
        </div>
      )}

      {!searching && place && !usingSeriesLocation && (
        <div className="location-field-place">
          <div className="location-field-place-text">
            <strong>Place: {place.name}</strong>
            {place.address && <span>{place.address}</span>}
          </div>
          <div className="location-field-place-actions">
            {searchEnabled && (
              <button type="button" className="tertiary location-field-action" onClick={() => void startSearch()}>
                Change
              </button>
            )}
            <button
              type="button"
              className="tertiary location-field-action"
              onClick={() => onPlaceChange(null)}
              aria-label={`Remove place ${place.name}, keep the location text`}
            >
              <X size={14} aria-hidden="true" />
              Remove place
            </button>
          </div>
          <AttributionLinks attribution={place.attribution} />
        </div>
      )}

      {!searching && !place && searchEnabled && !usingSeriesLocation && (
        <button type="button" className="tertiary location-field-action" onClick={() => void startSearch()}>
          <Search size={14} aria-hidden="true" />
          Search for a place
        </button>
      )}

      {onUseSeriesLocation && !searching && (
        <button
          type="button"
          className="tertiary location-field-action"
          onClick={onUseSeriesLocation}
          aria-pressed={usingSeriesLocation}
        >
          {usingSeriesLocation ? "Using the series location" : "Use the series location"}
        </button>
      )}
    </div>
  );
}
