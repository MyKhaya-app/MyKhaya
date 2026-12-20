// Browser entry for scripts/form-layout-harness.mjs: renders real form and
// sheet components, chosen by location.hash, so the harness can measure their
// rendered geometry in Chromium with the real design tokens and styles.css.
// Never imported by the app.

import { createRoot } from "react-dom/client";
import type { EventOccurrence } from "@mykhaya/shared-types";
import { CopyEventSheet } from "../app/calendar/copy-event-sheet";
import { EventMapLinks } from "../app/calendar/event-map-links";
import { LocationField, type SelectedPlace } from "../app/calendar/location-field";
import { useState } from "react";
import { BottomSheet } from "../components/bottom-sheet";
import { CountryPicker } from "../components/country-picker";
import { FormField, FormLayout, FormRow, FormSection, FormSheet } from "../components/form-layout";

const timedEvent = {
  event_id: "fixture-event",
  title: "Swimming lesson with a deliberately long title that wraps",
  start_at: "2030-11-04T15:00:00Z",
  end_at: "2030-11-04T16:30:00Z",
  timezone: "Europe/London",
  is_all_day: false,
} as unknown as EventOccurrence;

function noop() {}

function PrimitivesFixture() {
  return (
    <FormSheet size="standard" title="Form layout primitives" onDismiss={noop} primaryAction={<button type="button">Save</button>}>
      <FormLayout>
        <FormSection title="Two columns with long labels">
          <FormRow>
            <FormField label="A deliberately long label that has to wrap onto several lines" hint="Help text that is also long enough to wrap across the column.">
              {(control) => <input {...control} type="text" defaultValue="A value" />}
            </FormField>
            <FormField label="Amount" error="Enter an amount greater than zero, using numbers only.">
              {(control) => <input {...control} type="number" defaultValue="0" />}
            </FormField>
          </FormRow>
        </FormSection>
        <FormSection title="Three columns" framed>
          <FormRow columns={3}>
            <FormField label="Date">{(control) => <input {...control} type="date" defaultValue="2030-11-05" />}</FormField>
            <FormField label="Start">{(control) => <input {...control} type="time" defaultValue="09:00" />}</FormField>
            <FormField label="End">{(control) => <input {...control} type="time" defaultValue="17:30" />}</FormField>
          </FormRow>
        </FormSection>
        <FormSection title="Single column" divider>
          <FormField label="Category">
            {(control) => (
              <select {...control} defaultValue="long">
                <option value="long">An option whose label is much wider than any phone column</option>
              </select>
            )}
          </FormField>
          <FormField label="Notes">{(control) => <textarea {...control} defaultValue="Notes" />}</FormField>
        </FormSection>
      </FormLayout>
    </FormSheet>
  );
}

// Location Services Release A: the read-only event view's Location section,
// with the map links under a long but realistic location label (the field's
// 200-character maximum, with spaces, as people actually type them).
const LONG_LOCATION =
  "St Mary's Church Hall, Upper Ground Floor (side entrance by the car park), 125 Long Meadow Lane, Little Hadham, Hertfordshire SG11 2AB — ask at reception";

function EventMapLinksFixture() {
  return (
    <BottomSheet size="standard" title="Football" onDismiss={noop}>
      <div className="event-view">
        <div className="event-view-when">
          <strong>Tuesday 4 November</strong>
          <span>15:00 – 16:30</span>
        </div>
        <div className="event-view-section">
          <span className="eyebrow">Location</span>
          <div className="event-view-value">{LONG_LOCATION.slice(0, 200)}</div>
          <EventMapLinks locationText={LONG_LOCATION.slice(0, 200)} />
        </div>
      </div>
    </BottomSheet>
  );
}

// Location Services Release B: the Calendar location field with a chosen
// place (long address), and the event view of a chosen place.
const OSM = [{ text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" }];
const CHOSEN_PLACE: SelectedPlace = {
  name: "Riverside Community Leisure and Wellbeing Centre",
  address:
    "Unit 4, Riverside Business Park, Upper Ground Floor, 125 Long Meadow Lane, Little Hadham, Hertfordshire, SG11 2AB, United Kingdom",
  latitude: 51.88,
  longitude: 0.05,
  reference: null,
  attribution: OSM,
};

function LocationFieldFixture() {
  const [value, setValue] = useState(CHOSEN_PLACE.name);
  const [place, setPlace] = useState<SelectedPlace | null>(CHOSEN_PLACE);
  return (
    <FormSheet size="wide" title="Edit event" onDismiss={noop} fullHeight primaryAction={<button type="button">Save changes</button>}>
      <FormLayout>
        <FormField label="Location">
          {(control) => (
            <LocationField
              control={control}
              homeId="fixture-home"
              value={value}
              onValueChange={setValue}
              place={place}
              onPlaceChange={setPlace}
              searchEnabled
              onUseSeriesLocation={noop}
            />
          )}
        </FormField>
      </FormLayout>
    </FormSheet>
  );
}

// Location Services B.1 (§21.7): the open suggestion list (previously used
// locations, suggested places, attribution, Show more, the search-country line
// and manual-only), with this fixture's API calls answered in the page.
function stubLocationApi() {
  const json = (body: unknown) =>
    Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }));
  const realFetch = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input instanceof Request ? input.url : input);
    if (url.includes("/calendar/locations/search")) window.locationSearches = (window.locationSearches ?? 0) + 1;
    if (url.includes("/calendar/locations/availability")) {
      return json({
        available: true,
        min_query_length: 3,
        debounce_ms: 50,
        max_results: 5,
        max_results_expanded: 15,
        preferred_country: { code: "SH", name: "Saint Helena, Ascension and Tristan da Cunha" },
        previous_locations: true,
        coverage: "worldwide",
        attribution: OSM,
      });
    }
    if (url.includes("/calendar/locations/previous")) {
      return json({
        items: [
          { kind: "manual", label: "Grandma's house at the end of the very long lane by the river", name: null, address: null, source_event_id: "e1", source_exception_id: null },
          { kind: "place", label: "Swimming", name: "Riverside Leisure Centre and Community Swimming Pool", address: "1 River Road, Riverside, Leeds LS1 1AA, United Kingdom", source_event_id: "e2", source_exception_id: null },
        ],
      });
    }
    if (url.includes("/calendar/locations/search")) {
      return json({
        state: "ok",
        results: [1, 2, 3, 4, 5].map((index) => ({
          reference: `ref-${index}`,
          name: `Riverside Place ${index} with a deliberately long venue name`,
          address: `${index} Long Street Name, Riverside District, Leeds LS${index} 1AA, United Kingdom`,
          country: "United Kingdom",
          precision: index === 2 ? "approximate" : "exact",
          latitude: 53.8,
          longitude: -1.55,
        })),
        attribution: OSM,
        retry_after: null,
        more_available: true,
        country: null,
      });
    }
    return realFetch(input, init);
  };
}

function LocationSuggestionsFixture() {
  const [value, setValue] = useState("");
  const [place, setPlace] = useState<SelectedPlace | null>(null);
  return (
    <FormSheet size="wide" title="Add event" onDismiss={noop} fullHeight primaryAction={<button type="button">Save event</button>}>
      <FormLayout>
        <FormField label="Location">
          {(control) => (
            <LocationField
              control={control}
              homeId="fixture-home"
              value={value}
              onValueChange={setValue}
              place={place}
              onPlaceChange={setPlace}
              searchEnabled
            />
          )}
        </FormField>
      </FormLayout>
    </FormSheet>
  );
}

// The Location field where people actually use it: part-way down the event
// editor, with the editor's own fields before and after it (§21.18). The
// suggestion panel floats over those fields instead of pushing them down.
function EventEditorLocationFixture() {
  const [value, setValue] = useState("");
  const [place, setPlace] = useState<SelectedPlace | null>(null);
  return (
    <FormSheet title="Add event" onDismiss={noop} fullHeight size="wide" primaryAction={<button type="button">Save event</button>}>
      <FormLayout className="calendar-event-form">
        <FormField label="Title">{(control) => <input {...control} type="text" defaultValue="Swimming lesson" />}</FormField>
        <FormSection title="When">
          <label className="calendar-event-all-day">
            All day
            <input className="switch" type="checkbox" role="switch" />
          </label>
          <FormRow whenRoomy minColumnWidth="17rem">
            <FormField label="Date">{(control) => <input {...control} type="date" defaultValue="2030-11-05" />}</FormField>
            <FormRow>
              <FormField label="Start time">{(control) => <input {...control} type="time" defaultValue="09:00" />}</FormField>
              <FormField label="End time">{(control) => <input {...control} type="time" defaultValue="10:00" />}</FormField>
            </FormRow>
          </FormRow>
          <button type="button" className="secondary calendar-event-multi-day">Ends on another day</button>
        </FormSection>
        <FormRow whenRoomy minColumnWidth="14rem">
          <FormField label="Calendar">
            {(control) => <select {...control}><option>Home calendar</option></select>}
          </FormField>
          <FormField label="Calendar Tag">
            {(control) => <select {...control}><option>No tag</option></select>}
          </FormField>
        </FormRow>
        <FormField label="Location">
          {(control) => (
            <LocationField
              control={control}
              homeId="fixture-home"
              value={value}
              onValueChange={setValue}
              place={place}
              onPlaceChange={setPlace}
              searchEnabled
            />
          )}
        </FormField>
        <details className="event-advanced">
          <summary>Reminder, repeat and notes</summary>
          <FormLayout>
            <FormField label="Notes">{(control) => <textarea {...control} />}</FormField>
          </FormLayout>
        </details>
      </FormLayout>
    </FormSheet>
  );
}

// Personal Country or region (§21.15): the longest name in the dataset, in
// a sheet, as on Profile and registration.
function CountryPickerFixture() {
  const [value, setValue] = useState<string | null>("SH");
  return (
    <FormSheet size="standard" title="Country or region" onDismiss={noop} primaryAction={<button type="button">Save</button>}>
      <FormLayout>
        <CountryPicker
          label="Country or region"
          hint="Used to show places in this country first when you search for a location. Only you can see it, and you can still search anywhere."
          value={value}
          onChange={setValue}
          noneLabel="Not set"
        />
      </FormLayout>
    </FormSheet>
  );
}

function EventMapPlaceFixture() {
  return (
    <BottomSheet size="standard" title="Football" onDismiss={noop}>
      <div className="event-view">
        <div className="event-view-section">
          <span className="eyebrow">Location</span>
          <div className="event-view-value">{CHOSEN_PLACE.name}</div>
          <EventMapLinks
            locationText={CHOSEN_PLACE.name}
            place={{
              name: CHOSEN_PLACE.name,
              address: CHOSEN_PLACE.address,
              latitude: CHOSEN_PLACE.latitude,
              longitude: CHOSEN_PLACE.longitude,
              precision: "exact",
              provider: "photon",
              attribution: OSM,
            }}
          />
        </div>
      </div>
    </BottomSheet>
  );
}

function LegacySheetFixture() {
  return (
    <BottomSheet size="standard" title="A sheet without a footer" onDismiss={noop}>
      <p>Sheets that predate FormSheet keep the header close button only.</p>
      <label>Name<input type="text" defaultValue="Emma" /></label>
      <button type="button">Save</button>
    </BottomSheet>
  );
}

// The two smaller sheet sizes (docs/design/responsive-forms.md).
function SheetSizeFixture({ size }: { size: "compact" | "standard" }) {
  return (
    <FormSheet title={size === "compact" ? "Delete this event?" : "Edit reminder"} onDismiss={noop} size={size} primaryAction={<button type="button">{size === "compact" ? "Delete" : "Save"}</button>}>
      <FormLayout>
        {size === "compact" ? (
          <p>This removes it for everyone in your Home.</p>
        ) : (
          <>
            <FormField label="Title">{(control) => <input {...control} type="text" defaultValue="Put the bins out" />}</FormField>
            <FormRow whenRoomy minColumnWidth="14rem">
              <FormField label="Due date">{(control) => <input {...control} type="date" defaultValue="2030-11-05" />}</FormField>
              <FormField label="Who">{(control) => <select {...control}><option>Personal — only reminds you</option></select>}</FormField>
            </FormRow>
          </>
        )}
      </FormLayout>
    </FormSheet>
  );
}

const fixtures: Record<string, () => React.ReactNode> = {
  "copy-event": () => <CopyEventSheet event={timedEvent} timeZone="Europe/London" busy={false} error="" onCopy={noop} onCancel={noop} />,
  "copy-event-all-day": () => <CopyEventSheet event={{ ...timedEvent, is_all_day: true, start_at: "2030-11-04T00:00:00Z", end_at: "2030-11-05T00:00:00Z" } as EventOccurrence} timeZone="Europe/London" busy={false} error="" onCopy={noop} onCancel={noop} />,
  "copy-event-error": () => <CopyEventSheet event={timedEvent} timeZone="Europe/London" busy={false} error="We couldn't copy this event to one of the dates. Check your connection and try again." onCopy={noop} onCancel={noop} />,
  primitives: () => <PrimitivesFixture />,
  "sheet-compact": () => <SheetSizeFixture size="compact" />,
  "sheet-standard": () => <SheetSizeFixture size="standard" />,
  "legacy-sheet": () => <LegacySheetFixture />,
  "event-map-links": () => <EventMapLinksFixture />,
  "location-field": () => <LocationFieldFixture />,
  "event-map-place": () => <EventMapPlaceFixture />,
  "country-picker": () => <CountryPickerFixture />,
  "location-suggestions": () => {
    stubLocationApi();
    return <LocationSuggestionsFixture />;
  },
  "event-editor-location": () => {
    stubLocationApi();
    return <EventEditorLocationFixture />;
  },
};

declare global {
  interface Window {
    simulateKeyboard: (keyboardHeight: number) => void;
    /** Place searches sent by the page, for proving that moving the panel sends none. */
    locationSearches?: number;
  }
}

// Reports the visual viewport an on-screen keyboard of the given height
// leaves (0 closes it) and tells the page, so the real BottomSheet and
// location panel listeners respond as they do on a device.
window.simulateKeyboard = (keyboardHeight) => {
  const viewport = window.visualViewport;
  if (!viewport) return;
  Object.defineProperty(viewport, "height", { configurable: true, get: () => window.innerHeight - keyboardHeight });
  viewport.dispatchEvent(new Event("resize"));
};

const render = fixtures[location.hash.slice(1)];
const container = document.getElementById("root")!;
createRoot(container).render(render ? render() : <p>Unknown fixture</p>);
