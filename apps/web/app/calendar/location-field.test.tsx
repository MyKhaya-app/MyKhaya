import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import type { LocationAvailability, LocationSearchResponse, PreviousLocation } from "@mykhaya/shared-types";
import { LocationField, type SelectedPlace } from "./location-field";

// Location Services Release B.1 (docs/architecture/location-services.md §21):
// automatic suggestions after a deliberate edit, previously used locations,
// the search country, "Show more places" and manual entry.

const { searchLocations, locationAvailability, previousLocations, selectPreviousLocation } = vi.hoisted(() => ({
  searchLocations: vi.fn(),
  locationAvailability: vi.fn(),
  previousLocations: vi.fn(),
  selectPreviousLocation: vi.fn(),
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    api: { ...actual.api, searchLocations, locationAvailability, previousLocations, selectPreviousLocation },
  };
});

const ATTRIBUTION = [{ text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" }];

const AVAILABLE: LocationAvailability = {
  available: true,
  min_query_length: 3,
  debounce_ms: 450,
  max_results: 5,
  max_results_expanded: 15,
  preferred_country: { code: "GB", name: "United Kingdom" },
  previous_locations: true,
  coverage: "worldwide",
  attribution: ATTRIBUTION,
};

function response(names: string[], more = false): LocationSearchResponse {
  return {
    state: names.length ? "ok" : "no_results",
    results: names.map((name, index) => ({
      reference: `ref-${index}-${name}`,
      name,
      address: `${name} Road, Leeds`,
      country: "United Kingdom",
      precision: index === 1 ? "approximate" : "exact",
      latitude: 53.8,
      longitude: -1.55,
    })),
    attribution: ATTRIBUTION,
    retry_after: null,
    more_available: more,
    country: { code: "GB", name: "United Kingdom" },
  };
}

const PREVIOUS: PreviousLocation[] = [
  { kind: "manual", label: "Grandma's house", name: null, address: null, source_event_id: "e1", source_exception_id: null },
  {
    kind: "place",
    label: "Swimming",
    name: "Riverside Leisure Centre",
    address: "1 River Road, Leeds",
    source_event_id: "e2",
    source_exception_id: null,
  },
];

function Harness({
  initialValue = "",
  initialPlace = null,
  searchEnabled = true,
}: {
  initialValue?: string;
  initialPlace?: SelectedPlace | null;
  searchEnabled?: boolean;
}) {
  const [value, setValue] = useState(initialValue);
  const [place, setPlace] = useState<SelectedPlace | null>(initialPlace);
  const submit = vi.fn((event: React.FormEvent) => event.preventDefault());
  return (
    <form onSubmit={submit} data-testid="form">
      <label htmlFor="location">Location</label>
      <LocationField
        control={{ id: "location" }}
        homeId="home-1"
        value={value}
        onValueChange={setValue}
        place={place}
        onPlaceChange={setPlace}
        searchEnabled={searchEnabled}
      />
      <span data-testid="value">{value}</span>
      <span data-testid="place">{place ? `${place.name}|${place.reference ?? ""}|${place.latitude}` : "none"}</span>
      <span data-testid="submits">{submit.mock.calls.length}</span>
    </form>
  );
}

async function flush(ms = 500) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function input() {
  return screen.getByLabelText<HTMLInputElement>("Location");
}

async function focusField() {
  fireEvent.focus(input());
  // Availability loads, then the recent-locations request is scheduled.
  await flush(0);
  await flush(0);
}

async function type(text: string) {
  await focusField();
  fireEvent.change(input(), { target: { value: text } });
}

describe("LocationField (Release B.1)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    searchLocations.mockReset();
    locationAvailability.mockReset();
    previousLocations.mockReset();
    selectPreviousLocation.mockReset();
    locationAvailability.mockResolvedValue(AVAILABLE);
    previousLocations.mockResolvedValue({ items: [] });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("suggests places automatically after typing, in the person's country, with the privacy note first", async () => {
    searchLocations.mockResolvedValue(response(["Leeds Arena", "Leeds"]));
    render(<Harness />);
    await focusField();
    expect(screen.getByText(/searched in MyKhaya's private place search/)).toBeInTheDocument();
    expect(searchLocations).not.toHaveBeenCalled();
    fireEvent.change(input(), { target: { value: "le" } });
    await flush();
    expect(searchLocations).not.toHaveBeenCalled(); // below the minimum
    expect(screen.getByRole("status")).toHaveTextContent("Type at least 3 characters");
    fireEvent.change(input(), { target: { value: "leeds" } });
    await flush(400);
    expect(searchLocations).not.toHaveBeenCalled(); // still debouncing
    await flush(100);
    expect(searchLocations).toHaveBeenCalledTimes(1);
    expect(searchLocations.mock.calls[0]![1]).toBe("leeds");
    expect(searchLocations.mock.calls[0]![2]).toMatchObject({ scope: "preferred", countryCode: "GB", expanded: false });
    expect(screen.getByText("Searching in United Kingdom")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Leeds Arena/ })).toBeInTheDocument();
    expect(screen.getByText("Approximate area")).toBeInTheDocument();
  });

  it("never searches because a saved, copied or reused location is shown", async () => {
    render(<Harness initialValue="Riverside Leisure Centre" />);
    fireEvent.focus(input());
    await flush(2000);
    expect(searchLocations).not.toHaveBeenCalled();
    expect(previousLocations).not.toHaveBeenCalled();
  });

  it("cancels superseded searches and ignores late answers", async () => {
    let resolveFirst: (value: LocationSearchResponse) => void = () => undefined;
    const signals: AbortSignal[] = [];
    searchLocations.mockImplementation((_home: string, query: string, init: { signal: AbortSignal }) => {
      signals.push(init.signal);
      if (query === "leed") return new Promise((resolve) => (resolveFirst = resolve));
      return Promise.resolve(response(["Leeds Arena"]));
    });
    render(<Harness />);
    await type("leed");
    await flush();
    fireEvent.change(input(), { target: { value: "leeds" } });
    await flush();
    expect(signals[0]!.aborted).toBe(true);
    await act(async () => resolveFirst(response(["Stale result"])));
    expect(screen.queryByText("Stale result")).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Leeds Arena/ })).toBeInTheDocument();
  });

  it("chooses with the keyboard without submitting the form, keeping the server reference", async () => {
    searchLocations.mockResolvedValue(response(["Leeds Arena"]));
    render(<Harness />);
    await type("leeds");
    await flush();
    expect(input()).toHaveAttribute("role", "combobox");
    expect(input()).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(input(), { key: "ArrowDown" });
    expect(input()).toHaveAttribute("aria-activedescendant", expect.stringContaining("-0"));
    fireEvent.keyDown(input(), { key: "Enter" });
    await flush(0);
    expect(screen.getByTestId("submits")).toHaveTextContent("0");
    expect(screen.getByTestId("place")).toHaveTextContent("Leeds Arena|ref-0-Leeds Arena");
    expect(screen.getByText("Place: Leeds Arena")).toBeInTheDocument();
  });

  it("offers recent previous locations on focus and matching ones while typing, first", async () => {
    previousLocations.mockResolvedValue({ items: PREVIOUS });
    searchLocations.mockResolvedValue(response(["Swimming Pool Hill"]));
    render(<Harness />);
    await focusField();
    expect(previousLocations).toHaveBeenCalledWith("home-1", "", expect.anything());
    expect(screen.getByRole("group", { name: "Previously used" })).toBeInTheDocument();
    fireEvent.change(input(), { target: { value: "swim" } });
    await flush();
    expect(previousLocations).toHaveBeenLastCalledWith("home-1", "swim", expect.anything());
    const options = screen.getAllByRole("option");
    expect(options[0]).toHaveTextContent("Grandma's house");
    expect(options[1]).toHaveTextContent("Swimming");
    expect(options[2]).toHaveTextContent("Swimming Pool Hill");
  });

  it("tells previous locations from new places, in labelled groups and on each row, with full details", async () => {
    previousLocations.mockResolvedValue({ items: PREVIOUS });
    const found = response(["Swimming Pool Hill"]);
    const address = "14 Long Meadow Lane, Little Hadham, Hertfordshire SG11 2AB, United Kingdom";
    searchLocations.mockResolvedValue({ ...found, results: [{ ...found.results[0]!, address, precision: "approximate" }] });
    render(<Harness />);
    await focusField();
    fireEvent.change(input(), { target: { value: "swim" } });
    await flush();
    const used = within(screen.getByRole("group", { name: "Previously used" })).getAllByRole("option");
    const fresh = within(screen.getByRole("group", { name: "Suggested places" })).getAllByRole("option");
    expect(used).toHaveLength(PREVIOUS.length);
    for (const option of used) expect(option).toHaveTextContent(/Previously used/);
    expect(used[0]).toHaveTextContent("Previously used · Typed location");
    expect(fresh).toHaveLength(1);
    expect(fresh[0]).toHaveTextContent(`Swimming Pool Hill${address}Approximate area`);
    expect(fresh[0]).not.toHaveTextContent(/Previously used/);
    // The arrow keys still run through both groups in order.
    for (let step = 0; step <= used.length; step += 1) fireEvent.keyDown(input(), { key: "ArrowDown" });
    expect(input()).toHaveAttribute("aria-activedescendant", fresh[0]!.id);
  });

  it("reuses a manual previous location as text, never as a place", async () => {
    previousLocations.mockResolvedValue({ items: PREVIOUS });
    render(<Harness />);
    await focusField();
    fireEvent.click(screen.getByRole("option", { name: /Grandma's house/ }));
    await flush(0);
    expect(screen.getByTestId("value")).toHaveTextContent("Grandma's house");
    expect(screen.getByTestId("place")).toHaveTextContent("none");
    expect(selectPreviousLocation).not.toHaveBeenCalled();
    expect(searchLocations).not.toHaveBeenCalled();
  });

  it("reuses a previous place through a fresh server reference, with no provider search", async () => {
    previousLocations.mockResolvedValue({ items: PREVIOUS });
    selectPreviousLocation.mockResolvedValue({
      reference: "server-ref",
      place: {
        name: "Riverside Leisure Centre",
        address: "1 River Road, Leeds",
        latitude: 53.79,
        longitude: -1.54,
        precision: "exact",
        provider: "photon",
        attribution: ATTRIBUTION,
      },
    });
    render(<Harness />);
    await focusField();
    fireEvent.click(screen.getByRole("option", { name: /Swimming/ }));
    await flush(0);
    expect(selectPreviousLocation).toHaveBeenCalledWith("home-1", { source_event_id: "e2", source_exception_id: null });
    expect(screen.getByTestId("value")).toHaveTextContent("Swimming");
    expect(screen.getByTestId("place")).toHaveTextContent("Riverside Leisure Centre|server-ref|53.79");
    expect(searchLocations).not.toHaveBeenCalled();
  });

  it("shows more places only on request, with one expanded search", async () => {
    searchLocations.mockResolvedValueOnce(response(["A1", "A2", "A3", "A4", "A5"], true));
    searchLocations.mockResolvedValueOnce(response(["A1", "A2", "A3", "A4", "A5", "A6", "A7"]));
    render(<Harness />);
    await type("abcd");
    await flush();
    expect(searchLocations).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Show more places" }));
    await flush();
    expect(searchLocations).toHaveBeenCalledTimes(2);
    expect(searchLocations.mock.calls[1]![2]).toMatchObject({ expanded: true });
    expect(screen.getAllByRole("option")).toHaveLength(7);
    expect(screen.queryByRole("button", { name: "Show more places" })).not.toBeInTheDocument();
  });

  it("changes the search country for this event only, including worldwide", async () => {
    searchLocations.mockResolvedValue(response([]));
    render(<Harness />);
    await type("paris");
    await flush();
    expect(screen.getByRole("button", { name: "Search worldwide" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Search worldwide" }));
    await flush();
    expect(searchLocations.mock.calls.at(-1)![2]).toMatchObject({ scope: "worldwide" });
    expect(screen.getByText("Searching worldwide")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Choose a country" }));
    const picker = screen.getByRole("combobox", { name: "Search country for this event" });
    fireEvent.change(picker, { target: { value: "franc" } });
    fireEvent.click(screen.getByRole("option", { name: "France" }));
    await flush();
    expect(searchLocations.mock.calls.at(-1)![2]).toMatchObject({ scope: "country", countryCode: "FR" });
    expect(screen.getByText("Searching in France")).toBeInTheDocument();
    expect(input()).toHaveFocus(); // typing continues in the field
  });

  it("stops suggestions on request and keeps the typed text", async () => {
    searchLocations.mockResolvedValue(response(["Leeds Arena"]));
    render(<Harness />);
    await type("lee");
    fireEvent.click(screen.getByRole("button", { name: "Type without suggestions" }));
    fireEvent.change(input(), { target: { value: "leeds town hall" } });
    await flush(2000);
    expect(searchLocations).not.toHaveBeenCalled();
    expect(screen.getByTestId("value")).toHaveTextContent("leeds town hall");
    expect(screen.getByText(/suggestions are off for this event/)).toBeInTheDocument();
  });

  it.each([
    [429, /Too many searches/],
    [503, /isn't available right now/],
  ])("explains a %s and keeps the typed text", async (status, message) => {
    const { ApiError } = await import("@mykhaya/api-client");
    searchLocations.mockRejectedValue(new ApiError(status, "nope"));
    render(<Harness />);
    await type("leeds");
    await flush();
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(screen.getByTestId("value")).toHaveTextContent("leeds");
  });

  it("states no matches truthfully and offers worldwide search", async () => {
    searchLocations.mockResolvedValue(response([]));
    render(<Harness />);
    await type("nowhere");
    await flush();
    expect(screen.getByRole("status")).toHaveTextContent(/No places found in United Kingdom/);
  });

  it("keeps a chosen place until a replacement is chosen; Escape cancels the change", async () => {
    const chosen: SelectedPlace = {
      name: "Old Place",
      address: null,
      latitude: 1,
      longitude: 2,
      reference: null,
      attribution: ATTRIBUTION,
    };
    render(<Harness initialValue="Old Place" initialPlace={chosen} />);
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    await flush(0);
    fireEvent.keyDown(input(), { key: "Escape" });
    expect(screen.getByText("Place: Old Place")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Remove place/ }));
    expect(screen.getByTestId("place")).toHaveTextContent("none");
    expect(screen.getByTestId("value")).toHaveTextContent("Old Place");
  });

  it("is a plain text field when location search is not enabled", async () => {
    render(<Harness searchEnabled={false} />);
    await type("anything at all");
    await flush(2000);
    expect(locationAvailability).not.toHaveBeenCalled();
    expect(searchLocations).not.toHaveBeenCalled();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("against an older API sends only the query and offers no country controls", async () => {
    const { preferred_country: _p, previous_locations: _r, max_results_expanded: _m, ...older } = AVAILABLE;
    void _p;
    void _r;
    void _m;
    locationAvailability.mockResolvedValue(older);
    searchLocations.mockResolvedValue({ ...response(["Leeds"]), more_available: undefined, country: undefined });
    render(<Harness />);
    await type("leeds");
    await flush();
    expect(searchLocations.mock.calls[0]![2]).not.toHaveProperty("scope");
    expect(screen.queryByText(/Searching in/)).not.toBeInTheDocument();
    expect(previousLocations).not.toHaveBeenCalled();
  });
});

// The floating panel (§21.18). jsdom has no layout, so the sheet, input and
// keyboard geometry is supplied; the rendered result is covered by the layout
// harness (scripts/form-layout-harness.mjs).
describe("LocationField suggestion panel position", () => {
  let inputTop = 0;
  let bodyBottom = 0;
  let keyboard: EventTarget & { height: number; offsetTop: number };

  const rect = (top: number, bottom: number) =>
    ({ top, bottom, left: 0, right: 300, width: 300, height: bottom - top, x: 0, y: top }) as DOMRect;

  beforeEach(() => {
    vi.useFakeTimers();
    for (const mock of [searchLocations, locationAvailability, previousLocations]) mock.mockReset();
    locationAvailability.mockResolvedValue(AVAILABLE);
    previousLocations.mockResolvedValue({ items: PREVIOUS });
    searchLocations.mockResolvedValue(response(["Leeds Arena", "Leeds"]));
    keyboard = Object.assign(new EventTarget(), { height: 800, offsetTop: 0 });
    vi.stubGlobal("visualViewport", keyboard);
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      if (this.matches("input")) return rect(inputTop, inputTop + 48);
      if (this.matches(".sheet-content")) return rect(80, bodyBottom);
      return rect(0, 0);
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  function renderInSheet() {
    return render(
      <div className="bottom-sheet">
        <div className="sheet-content" data-testid="body">
          <Harness />
        </div>
      </div>,
    );
  }
  const panel = () => document.querySelector<HTMLElement>(".location-field-search");

  it("opens below the input when there is room", async () => {
    inputTop = 120;
    bodyBottom = 700;
    renderInSheet();
    await type("leeds");
    await flush();
    expect(panel()).toHaveAttribute("data-placement", "below");
    expect(panel()!.style.maxHeight).toBe("360px");
  });

  it("opens above when the keyboard leaves too little room below, and back again, without another search", async () => {
    inputTop = 380;
    bodyBottom = 700;
    renderInSheet();
    await type("leeds");
    await flush();
    expect(panel()).toHaveAttribute("data-placement", "below");
    const searches = searchLocations.mock.calls.length;
    const recents = previousLocations.mock.calls.length;

    keyboard.height = 470; // the keyboard opens
    act(() => void keyboard.dispatchEvent(new Event("resize")));
    expect(panel()).toHaveAttribute("data-placement", "above");
    expect(panel()!.style.maxHeight).toBe("288px"); // 380 - 80 - both gaps

    keyboard.height = 800; // and closes
    act(() => void keyboard.dispatchEvent(new Event("resize")));
    expect(panel()).toHaveAttribute("data-placement", "below");

    inputTop = 600; // the person scrolls the sheet
    fireEvent.scroll(screen.getByTestId("body"));
    expect(panel()).toHaveAttribute("data-placement", "above");

    await flush(2000);
    expect(searchLocations).toHaveBeenCalledTimes(searches);
    expect(previousLocations).toHaveBeenCalledTimes(recents);
  });

  it("keeps focus in the field when the panel is pressed or scrolled, choosing only on a tap", async () => {
    inputTop = 120;
    bodyBottom = 700;
    renderInSheet();
    await type("leeds");
    await flush();
    const option = screen.getByRole("option", { name: /Leeds Arena/ });
    expect(fireEvent.mouseDown(option)).toBe(false); // default prevented
    expect(fireEvent.mouseDown(panel()!)).toBe(false);
    fireEvent.touchStart(option);
    fireEvent.touchMove(option);
    fireEvent.scroll(panel()!);
    fireEvent.touchEnd(option);
    expect(screen.getByTestId("value")).toHaveTextContent("leeds");
    expect(screen.getByTestId("place")).toHaveTextContent("none");
    expect(panel()).toBeInTheDocument();
    fireEvent.click(option);
    await flush(0);
    expect(screen.getByTestId("place")).toHaveTextContent("Leeds Arena");
    expect(panel()).not.toBeInTheDocument();
  });

  it("closes the panel, not the sheet, on Escape from one of its buttons", async () => {
    inputTop = 120;
    bodyBottom = 700;
    const sheetKeydown = vi.fn();
    document.addEventListener("keydown", sheetKeydown);
    renderInSheet();
    await type("leeds");
    await flush();
    fireEvent.keyDown(screen.getByRole("button", { name: "Type without suggestions" }), { key: "Escape" });
    document.removeEventListener("keydown", sheetKeydown);
    expect(sheetKeydown).not.toHaveBeenCalled();
    expect(panel()).not.toBeInTheDocument();
    expect(input()).toHaveFocus();
    expect(screen.getByTestId("value")).toHaveTextContent("leeds");
  });

  it("hides the suggestions by touch, keeping the typed text and choosing nothing", async () => {
    inputTop = 120;
    bodyBottom = 700;
    renderInSheet();
    await type("leeds");
    await flush();
    const hide = screen.getByRole("button", { name: "Hide suggestions" });
    expect(hide).toHaveTextContent("Hide");
    fireEvent.click(hide);
    expect(panel()).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide suggestions" })).not.toBeInTheDocument();
    expect(screen.getByTestId("value")).toHaveTextContent("leeds");
    expect(screen.getByTestId("place")).toHaveTextContent("none");
  });

  it("does not take a pinch-zoom for a keyboard", async () => {
    inputTop = 380;
    bodyBottom = 700;
    renderInSheet();
    await type("leeds");
    await flush();
    Object.assign(keyboard, { height: 270, scale: 3 });
    act(() => void keyboard.dispatchEvent(new Event("resize")));
    expect(panel()).toHaveAttribute("data-placement", "below");
    expect(document.querySelector(".bottom-sheet")).not.toHaveAttribute("data-location-panel");
  });

  it("puts the privacy note first until something is searched, then the results", async () => {
    inputTop = 120;
    bodyBottom = 700;
    renderInSheet();
    await focusField();
    const note = () => screen.getByText(/private place search/);
    const follows = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(note(), screen.getByRole("listbox"))).toBe(true);
    fireEvent.change(input(), { target: { value: "leeds" } });
    await flush();
    expect(follows(screen.getByRole("listbox"), note())).toBe(true);
    expect(input().getAttribute("aria-describedby")).toContain(note().id);
  });
});

describe("LocationField when place search is off", () => {
  it("says so and still allows typing and previous locations", async () => {
    vi.useFakeTimers();
    locationAvailability.mockReset();
    previousLocations.mockReset();
    searchLocations.mockReset();
    locationAvailability.mockResolvedValue({ ...AVAILABLE, available: false });
    previousLocations.mockResolvedValue({ items: PREVIOUS });
    render(<Harness />);
    await focusField();
    expect(screen.getByRole("status")).toHaveTextContent(/isn't available right now/);
    expect(screen.getByRole("group", { name: "Previously used" })).toBeInTheDocument();
    fireEvent.change(input(), { target: { value: "anything" } });
    await flush(2000);
    expect(searchLocations).not.toHaveBeenCalled();
    vi.useRealTimers();
  });
});
