"use client";

import { useEffect, useId, useRef, useState, type FocusEvent, type InputHTMLAttributes, type KeyboardEvent } from "react";
import { Globe, History, MapPin, X } from "lucide-react";
import { ApiError, api } from "@mykhaya/api-client";
import type {
  LocationAttribution,
  LocationAvailability,
  LocationCountry,
  LocationSearchResult,
  LocationSearchScope,
  PreviousLocation,
} from "@mykhaya/shared-types";
import { countryByCode } from "@mykhaya/shared-types/countries";
import { CountryPicker } from "@/components/country-picker";
import { openExternalUrl } from "@/components/open-external-url";
import { useLocationPanelPosition, useSheetSurvivesOutsidePress } from "./location-panel-position";

/**
 * The Calendar location field (docs/architecture/location-services.md §3,
 * §21.3–§21.7).
 *
 * One text field. When location search is enabled for this Home and event:
 * - Previously used locations (from Calendar events the person can see) are
 *   offered on focus and while typing. They never contact a provider.
 * - After a deliberate edit, MyKhaya's private place search (Photon) suggests
 *   places as the person types: minimum length, debounce, one request at a
 *   time, superseded requests cancelled and late answers ignored. Opening,
 *   copying or reusing an event never searches. A privacy note is shown
 *   before any automatic search, and "Type without suggestions" stops them.
 * - The search country defaults to the person's own Country or region
 *   (Worldwide when unset) and can be changed for this form only.
 * - "Show more places" makes one explicit, bounded request.
 * - Suggestions float in a panel attached to the input, above or below it
 *   (location-panel-position.ts, §21.18), so they never push the form about
 *   or sit behind the keyboard or the sheet's footer.
 * Typed text is always saveable as it is, and kept through any failure.
 * Choosing never saves the event; the form's own Save does.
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

type PlacesStatus = "idle" | "short" | "loading" | "results" | "none" | "unavailable" | "busy";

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

type Option =
  | { type: "previous"; item: PreviousLocation }
  | { type: "place"; item: LocationSearchResult };

const OSM_ATTRIBUTION: LocationAttribution[] = [
  { text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" },
];
const PREVIOUS_MIN_LENGTH = 2;

/** Escape here closes the suggestions, never the sheet and its unsaved event.
 *  The sheet listens on `document`, where Next also mounts React, so stopping
 *  React's propagation alone does not reach it. */
function keepFromSheet(event: KeyboardEvent) {
  event.stopPropagation();
  event.nativeEvent.stopImmediatePropagation();
}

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
  const noteId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const pickerRef = useRef<HTMLDivElement>(null);
  const countryChosen = useRef(false);

  const [availability, setAvailability] = useState<LocationAvailability | null>(null);
  const [open, setOpen] = useState(false);
  // Only a deliberate edit (typing) starts searches; prefilled values never do.
  const [edited, setEdited] = useState(false);
  const [manualOnly, setManualOnly] = useState(false);
  // "Change" on a chosen place: search for a replacement while keeping the
  // current place until another is chosen or the change is cancelled.
  const [changing, setChanging] = useState(false);
  const [scope, setScope] = useState<{ scope: LocationSearchScope; country: LocationCountry | null } | null>(null);
  const [pickingCountry, setPickingCountry] = useState(false);
  const [previous, setPrevious] = useState<PreviousLocation[]>([]);
  const [places, setPlaces] = useState<LocationSearchResult[]>([]);
  const [placesStatus, setPlacesStatus] = useState<PlacesStatus>("idle");
  const [moreAvailable, setMoreAvailable] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [problem, setProblem] = useState("");

  const placeSequence = useRef(0);
  const previousSequence = useRef(0);
  const placeRequest = useRef<AbortController | null>(null);
  const previousRequest = useRef<AbortController | null>(null);

  const placesAvailable = searchEnabled && availability?.available === true && !manualOnly;
  const previousAvailable = searchEnabled && availability?.previous_locations === true;
  // Search-country controls only on an API that reports a default country
  // (older APIs would refuse the extra request fields).
  const countryControls = availability !== null && "preferred_country" in availability;
  const effectiveScope = scope ?? {
    scope: "preferred" as LocationSearchScope,
    country: availability?.preferred_country ?? null,
  };
  const minLength = availability?.min_query_length ?? 3;
  const searching = !place || changing;

  // Cancel anything in flight when the field goes away.
  useEffect(
    () => () => {
      placeRequest.current?.abort();
      previousRequest.current?.abort();
    },
    [],
  );

  async function loadAvailability() {
    if (!homeId || !searchEnabled || availability) return;
    try {
      setAvailability(await api.locationAvailability(homeId));
    } catch {
      setAvailability({
        available: false,
        min_query_length: 3,
        debounce_ms: 450,
        max_results: 5,
        coverage: "worldwide",
        attribution: OSM_ATTRIBUTION,
      });
    }
  }

  // Previously used locations: recent on an empty field, matches while typing.
  useEffect(() => {
    if (!open || !homeId || !previousAvailable || !searching) return;
    const query = value.trim();
    if (!edited && query) return; // a prefilled value is not a search
    if (query && query.length < PREVIOUS_MIN_LENGTH) {
      setPrevious([]);
      return;
    }
    const timer = window.setTimeout(
      () => {
        previousRequest.current?.abort();
        const controller = new AbortController();
        previousRequest.current = controller;
        const requestId = ++previousSequence.current;
        api
          .previousLocations(homeId, query, { signal: controller.signal })
          .then((response) => {
            if (requestId === previousSequence.current) setPrevious(response.items);
          })
          .catch(() => {
            if (requestId === previousSequence.current && !controller.signal.aborted) setPrevious([]);
          });
      },
      query ? (availability?.debounce_ms ?? 450) : 0,
    );
    return () => window.clearTimeout(timer);
  }, [availability, edited, homeId, open, previousAvailable, searching, value]);

  // Places from the private search: only after a deliberate edit.
  useEffect(() => {
    if (!homeId || !placesAvailable || !edited || !searching) return;
    const query = value.trim();
    if (query.length < minLength) {
      placeRequest.current?.abort();
      placeSequence.current += 1;
      setPlaces([]);
      setMoreAvailable(false);
      setActiveIndex(-1);
      setPlacesStatus(query ? "short" : "idle");
      return;
    }
    const timer = window.setTimeout(() => {
      placeRequest.current?.abort();
      const controller = new AbortController();
      placeRequest.current = controller;
      const requestId = ++placeSequence.current;
      setPlacesStatus("loading");
      api
        .searchLocations(homeId, query, {
          signal: controller.signal,
          ...(countryControls
            ? { scope: effectiveScope.scope, countryCode: effectiveScope.country?.code ?? null }
            : {}),
          expanded,
        })
        .then((response) => {
          if (requestId !== placeSequence.current) return;
          setPlaces(response.results);
          setMoreAvailable(Boolean(response.more_available));
          setActiveIndex(-1);
          setPlacesStatus(response.results.length ? "results" : "none");
        })
        .catch((error: unknown) => {
          if (requestId !== placeSequence.current || controller.signal.aborted) return;
          setPlaces([]);
          setMoreAvailable(false);
          setActiveIndex(-1);
          setPlacesStatus(error instanceof ApiError && error.status === 429 ? "busy" : "unavailable");
        });
    }, availability?.debounce_ms ?? 450);
    return () => window.clearTimeout(timer);
    // effectiveScope is derived from scope and availability, both listed.
  }, [availability, countryControls, edited, expanded, homeId, minLength, placesAvailable, scope, searching, value]);

  const options: Option[] = [
    ...previous.map((item) => ({ type: "previous" as const, item })),
    ...(placesStatus === "results" ? places.map((item) => ({ type: "place" as const, item })) : []),
  ];
  const listOpen = open && searching && !usingSeriesLocation && options.length > 0;

  function closeList() {
    setOpen(false);
    setActiveIndex(-1);
    setPickingCountry(false);
  }

  /** Puts the suggestions away: nothing is chosen, and the text and any place
   *  already chosen stay as they are. */
  function dismissSuggestions() {
    setChanging(false);
    closeList();
  }

  function finishChoice() {
    placeRequest.current?.abort();
    placeSequence.current += 1;
    setEdited(false);
    setChanging(false);
    setPlaces([]);
    setPrevious([]);
    setPlacesStatus("idle");
    setMoreAvailable(false);
    setExpanded(false);
    closeList();
  }

  async function choose(option: Option) {
    setProblem("");
    if (option.type === "place") {
      const result = option.item;
      onValueChange(result.name);
      onPlaceChange({
        name: result.name,
        address: result.address,
        latitude: result.latitude,
        longitude: result.longitude,
        reference: result.reference,
        attribution: availability?.attribution ?? OSM_ATTRIBUTION,
      });
      finishChoice();
      return;
    }
    const item = option.item;
    if (item.kind === "manual" || !homeId) {
      // Manual text stays manual: no coordinates, never marked as a place.
      onValueChange(item.label);
      onPlaceChange(null);
      finishChoice();
      return;
    }
    try {
      const chosen = await api.selectPreviousLocation(homeId, {
        source_event_id: item.source_event_id,
        source_exception_id: item.source_exception_id,
      });
      onValueChange(item.label);
      onPlaceChange({
        name: chosen.place.name,
        address: chosen.place.address,
        latitude: chosen.place.latitude,
        longitude: chosen.place.longitude,
        reference: chosen.reference,
        attribution: chosen.place.attribution,
      });
      finishChoice();
    } catch {
      setProblem("That place is no longer available. Type the location, or choose another.");
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && options.length) {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((index) => (index + 1) % options.length);
    } else if (event.key === "ArrowUp" && options.length) {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((index) => (index <= 0 ? options.length - 1 : index - 1));
    } else if (event.key === "Enter") {
      if (listOpen && activeIndex >= 0) {
        // Never submit the event while choosing a location.
        event.preventDefault();
        const option = options[activeIndex];
        if (option) void choose(option);
      } else if (listOpen) {
        // Keep what was typed; just close the list.
        event.preventDefault();
        closeList();
      }
    } else if (event.key === "Escape" && (open || changing)) {
      event.preventDefault();
      keepFromSheet(event);
      dismissSuggestions();
    }
  }

  function onBlur(event: FocusEvent<HTMLDivElement>) {
    const next = event.relatedTarget as Node | null;
    if (next && containerRef.current?.contains(next)) return;
    closeList();
  }

  const countryLabel = effectiveScope.country
    ? `Searching in ${effectiveScope.country.name}`
    : "Searching worldwide";
  const placesMessage: Record<PlacesStatus, string> = {
    idle: "",
    short: `Type at least ${minLength} characters to see suggested places.`,
    loading: "Searching…",
    results: `${places.length} suggested place${places.length === 1 ? "" : "s"}. Use the arrow keys or tap to choose.`,
    none: effectiveScope.country
      ? `No places found in ${effectiveScope.country.name}. Try searching worldwide, or keep what you typed.`
      : "No matching places found. Your text will be saved as you typed it.",
    unavailable: "Place search isn't available right now. Previously used locations still work, and your text is kept.",
    busy: "Too many searches at once. Wait a moment, or keep what you typed.",
  };
  const showPanel = open && searching && !usingSeriesLocation && (searchEnabled || previous.length > 0);
  const statusText =
    problem ||
    (searchEnabled && availability && !availability.available && !manualOnly
      ? placesMessage.unavailable
      : placesMessage[placesStatus]);
  const manualNotice = searchEnabled && manualOnly;
  // Until there is something to see (availability still loading), only the
  // live region exists, so there is no empty box under the field.
  const panelVisible = showPanel && (placesAvailable || listOpen || manualNotice || Boolean(statusText));
  // Beside visible results the count adds nothing for sighted people, so it
  // is announced only. Problems always show.
  const statusHidden = !statusText || (placesStatus === "results" && !problem);
  // The privacy note leads until something has been searched, so it is always
  // read before any automatic search. After that the results come first.
  const noteLeads = placesStatus === "idle" || placesStatus === "short";
  const privacyNote = placesAvailable && (
    <p className="location-field-note" id={noteId}>
      Suggestions appear as you type. What you type here is searched in MyKhaya&apos;s private place
      search, never your event or family details.
    </p>
  );
  useLocationPanelPosition(inputRef, panelRef, panelVisible, pickingCountry);
  useSheetSurvivesOutsidePress(inputRef, panelVisible);

  // New text means new results: show them from the top, however far the last
  // ones were scrolled.
  useEffect(() => {
    if (panelRef.current) panelRef.current.scrollTop = 0;
  }, [value]);

  // Keep the keyboard's current option in view. Moves the panel only, never
  // the sheet, which scrollIntoView would also do.
  useEffect(() => {
    const panel = panelRef.current;
    const option = activeIndex < 0 ? null : document.getElementById(`${listboxId}-${activeIndex}`);
    if (!panel || !option) return;
    const view = panel.getBoundingClientRect();
    const box = option.getBoundingClientRect();
    if (box.top < view.top) panel.scrollTop -= view.top - box.top;
    else if (box.bottom > view.bottom) panel.scrollTop += box.bottom - view.bottom;
  }, [activeIndex, listboxId]);

  // The country picker opens inside the panel, below the results: bring it up.
  // Once a country is chosen, typing continues in the field. That waits until
  // the picker has gone, because the picker takes focus back as it chooses.
  useEffect(() => {
    if (!pickingCountry && countryChosen.current) {
      countryChosen.current = false;
      inputRef.current?.focus();
    }
    const panel = panelRef.current;
    if (!pickingCountry || !panel || !pickerRef.current) return;
    panel.scrollTop += pickerRef.current.getBoundingClientRect().top - panel.getBoundingClientRect().top;
  }, [pickingCountry]);

  let optionIndex = -1;

  return (
    <div
      className="location-field"
      ref={containerRef}
      onBlur={onBlur}
      onKeyDown={(event) => {
        // From a button, Escape closes the suggestions, not the sheet. The
        // input and the country picker handle their own.
        if (event.key !== "Escape" || !panelVisible) return;
        event.preventDefault();
        keepFromSheet(event);
        inputRef.current?.focus();
        dismissSuggestions();
      }}
    >
      <div className="location-field-input">
        <MapPin size={16} aria-hidden="true" className="location-field-icon" />
        <input
          {...control}
          ref={inputRef}
          name="location"
          placeholder="Add a location"
          maxLength={200}
          autoComplete="off"
          value={value}
          disabled={usingSeriesLocation}
          onFocus={() => {
            setOpen(true);
            void loadAvailability();
          }}
          onChange={(event) => {
            setEdited(true);
            setOpen(true);
            setExpanded(false);
            setProblem("");
            onValueChange(event.target.value);
          }}
          onKeyDown={onKeyDown}
          {...(searchEnabled
            ? {
                role: "combobox",
                "aria-autocomplete": "list" as const,
                "aria-expanded": listOpen,
                "aria-controls": listboxId,
                "aria-activedescendant": listOpen && activeIndex >= 0 ? `${listboxId}-${activeIndex}` : undefined,
                "aria-describedby": [control["aria-describedby"], placesAvailable ? noteId : null, statusId]
                  .filter(Boolean)
                  .join(" "),
              }
            : {})}
        />

        {/* Always in view beside the text, so the suggestions can be put away
            by touch in every layout without choosing one. */}
        {panelVisible && (
          <button
            type="button"
            className="tertiary location-field-hide"
            data-input-adornment="hide-suggestions"
            aria-controls={control.id}
            aria-label="Hide suggestions"
            onMouseDown={(event) => event.preventDefault()}
            onClick={dismissSuggestions}
          >
            Hide
          </button>
        )}
        {showPanel && (
          <div
            ref={panelRef}
            className={panelVisible ? "location-field-search" : "visually-hidden"}
            data-anchored-panel
            // WebKit (iOS Safari, the native shells) does not focus a tapped
            // button, so the field would blur with nowhere to go and close the
            // panel before the tap lands. Pressing anything in the panel, or
            // dragging to scroll it, keeps focus where it is; only the country
            // search input takes it.
            onMouseDown={(event) => {
              if (!(event.target as Element).closest("input")) event.preventDefault();
            }}
          >
            {noteLeads && privacyNote}
            <p
              className={statusHidden ? "visually-hidden" : "location-field-status"}
              id={statusId}
              role="status"
              aria-live="polite"
            >
              {statusText}
            </p>
            {listOpen && (
              <ul className="location-field-results" id={listboxId} role="listbox" aria-label="Locations">
                {previous.length > 0 && (
                  <li role="group" aria-label="Previously used">
                    <ul role="presentation">
                      {previous.map((item) => {
                        optionIndex += 1;
                        const index = optionIndex;
                        const detail = item.kind === "manual" ? "Typed location" : item.address;
                        return (
                          <li
                            key={`p-${item.source_event_id}-${item.source_exception_id ?? ""}`}
                            id={`${listboxId}-${index}`}
                            role="option"
                            aria-selected={index === activeIndex}
                            className={`location-field-result${index === activeIndex ? " active" : ""}`}
                            onClick={() => void choose({ type: "previous", item })}
                          >
                            <History size={16} aria-hidden="true" />
                            <div>
                              <strong>{item.label}</strong>
                              {item.kind === "place" && item.name && item.name !== item.label && <span>{item.name}</span>}
                              <span>Previously used{detail && ` · ${detail}`}</span>
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </li>
                )}
                {placesStatus === "results" && places.length > 0 && (
                  <li role="group" aria-label="Suggested places">
                    <ul role="presentation">
                      {places.map((item) => {
                        optionIndex += 1;
                        const index = optionIndex;
                        return (
                          <li
                            key={item.reference}
                            id={`${listboxId}-${index}`}
                            role="option"
                            aria-selected={index === activeIndex}
                            className={`location-field-result${index === activeIndex ? " active" : ""}`}
                            onClick={() => void choose({ type: "place", item })}
                          >
                            <MapPin size={16} aria-hidden="true" />
                            <div>
                              <strong>{item.name}</strong>
                              {item.address && <span>{item.address}</span>}
                              {item.precision === "approximate" && (
                                <span className="location-field-approximate">Approximate area</span>
                              )}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </li>
                )}
              </ul>
            )}
            {placesStatus === "results" && <AttributionLinks attribution={availability?.attribution ?? OSM_ATTRIBUTION} />}
            {placesAvailable && moreAvailable && !expanded && placesStatus === "results" && (
              <button type="button" className="tertiary location-field-action" onClick={() => setExpanded(true)}>
                Show more places
              </button>
            )}
            {placesAvailable && countryControls && (
              <div className="location-field-country">
                <span>
                  <Globe size={14} aria-hidden="true" /> {countryLabel}
                </span>
                {!pickingCountry && (
                  <button type="button" className="tertiary location-field-action" onClick={() => setPickingCountry(true)}>
                    {effectiveScope.country ? "Change" : "Choose a country"}
                  </button>
                )}
                {effectiveScope.country && placesStatus === "none" && (
                  <button
                    type="button"
                    className="tertiary location-field-action"
                    onClick={() => {
                      setScope({ scope: "worldwide", country: null });
                      setExpanded(false);
                    }}
                  >
                    Search worldwide
                  </button>
                )}
              </div>
            )}
            {pickingCountry && (
              <div ref={pickerRef}>
                <CountryPicker
                  label="Search country for this event"
                  hint="Only for this search. Your saved country stays the same."
                  value={effectiveScope.country?.code ?? null}
                  noneLabel="Worldwide"
                  onChange={(code) => {
                    const country = countryByCode(code);
                    setScope(
                      country
                        ? { scope: "country", country: { code: country.code, name: country.name } }
                        : { scope: "worldwide", country: null },
                    );
                    setExpanded(false);
                    setPickingCountry(false);
                    countryChosen.current = true;
                  }}
                />
              </div>
            )}
            {!noteLeads && privacyNote}
            {placesAvailable && (
              <button
                type="button"
                className="tertiary location-field-action"
                onClick={() => {
                  setManualOnly(true);
                  placeRequest.current?.abort();
                  placeSequence.current += 1;
                  setPlaces([]);
                  setPlacesStatus("idle");
                  inputRef.current?.focus();
                }}
              >
                Type without suggestions
              </button>
            )}
            {manualNotice && (
              <p className="location-field-status">Place suggestions are off for this event. Your text is saved as typed.</p>
            )}
          </div>
        )}
      </div>

      {!searching && place && !usingSeriesLocation && (
        <div className="location-field-place">
          <div className="location-field-place-text">
            <strong>Place: {place.name}</strong>
            {place.address && <span>{place.address}</span>}
          </div>
          <div className="location-field-place-actions">
            {searchEnabled && (
              <button
                type="button"
                className="tertiary location-field-action"
                onClick={() => {
                  setChanging(true);
                  setEdited(true);
                  setOpen(true);
                  void loadAvailability();
                  inputRef.current?.focus();
                }}
              >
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

      {onUseSeriesLocation && (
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
