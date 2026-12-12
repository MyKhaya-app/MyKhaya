import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import type { LocationSearchResponse } from "@mykhaya/shared-types";
import { LocationField, type SelectedPlace } from "./location-field";

const { searchLocations, locationAvailability } = vi.hoisted(() => ({
  searchLocations: vi.fn(),
  locationAvailability: vi.fn(),
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return { ...actual, api: { ...actual.api, searchLocations, locationAvailability } };
});

const ATTRIBUTION = [
  { text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" },
];

function response(names: string[]): LocationSearchResponse {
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
  };
}

function Harness({ initialPlace = null }: { initialPlace?: SelectedPlace | null }) {
  const [value, setValue] = useState("");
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
        searchEnabled
      />
      <span data-testid="place">{place ? `${place.name}|${place.reference ?? ""}` : "none"}</span>
      <span data-testid="submits">{submit.mock.calls.length}</span>
    </form>
  );
}

async function flush(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("LocationField", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    searchLocations.mockReset();
    locationAvailability.mockReset();
    locationAvailability.mockResolvedValue({
      available: true,
      min_query_length: 3,
      debounce_ms: 450,
      max_results: 5,
      coverage: "worldwide",
      attribution: ATTRIBUTION,
    });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("never contacts search while the location is typed manually", async () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("Location"), { target: { value: "Grandma's house" } });
    await flush(2000);
    expect(searchLocations).not.toHaveBeenCalled();
    expect(locationAvailability).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Location")).not.toHaveAttribute("role", "combobox");
  });

  it("searches only after the explicit action, debounce and minimum length, and shows the privacy note", async () => {
    searchLocations.mockResolvedValue(response(["Riverside Leisure Centre", "Riverside"]));
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: /Search for a place/ }));
    await flush(0);
    const input = screen.getByRole("combobox", { name: "Location" });
    expect(screen.getByText(/Only what you type here is sent/)).toBeInTheDocument();
    fireEvent.change(input, { target: { value: "ri" } });
    await flush(1000);
    expect(searchLocations).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Type at least 3 characters");
    fireEvent.change(input, { target: { value: "riverside" } });
    await flush(449);
    expect(searchLocations).not.toHaveBeenCalled();
    await flush(1);
    expect(searchLocations).toHaveBeenCalledTimes(1);
    expect(searchLocations.mock.calls[0]?.[1]).toBe("riverside");
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(2);
    expect(screen.getByText("Approximate area")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "© OpenStreetMap contributors" })).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-expanded", "true");
  });

  it("cancels superseded searches and ignores late answers", async () => {
    let resolveFirst: (value: LocationSearchResponse) => void = () => {};
    searchLocations
      .mockImplementationOnce(
        () => new Promise<LocationSearchResponse>((resolve) => (resolveFirst = resolve)),
      )
      .mockResolvedValueOnce(response(["Town Hall"]));
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: /Search for a place/ }));
    await flush(0);
    const input = screen.getByRole("combobox", { name: "Location" });
    fireEvent.change(input, { target: { value: "river" } });
    await flush(450);
    const firstCall = searchLocations.mock.calls[0] as [string, string, { signal: AbortSignal }];
    const firstSignal = firstCall[2].signal;
    fireEvent.change(input, { target: { value: "town hall" } });
    await flush(450);
    expect(firstSignal.aborted).toBe(true);
    await act(async () => resolveFirst(response(["Stale result"])));
    expect(screen.queryByText("Stale result")).toBeNull();
    expect(screen.getByText("Town Hall")).toBeInTheDocument();
  });

  it("chooses with the keyboard without submitting the form, and keeps the reference", async () => {
    searchLocations.mockResolvedValue(response(["Riverside Leisure Centre", "Riverside"]));
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: /Search for a place/ }));
    await flush(0);
    const input = screen.getByRole("combobox", { name: "Location" });
    fireEvent.change(input, { target: { value: "riverside" } });
    await flush(450);
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(input).toHaveAttribute("aria-activedescendant", expect.stringContaining("option-0"));
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("submits")).toHaveTextContent("0");
    expect(screen.getByTestId("place")).toHaveTextContent("Riverside Leisure Centre|ref-0-");
    expect(screen.getByLabelText("Location")).toHaveValue("Riverside Leisure Centre");
    expect(screen.getByText("Place: Riverside Leisure Centre")).toBeInTheDocument();
  });

  it("Escape leaves search mode and Remove place keeps the text as manual", async () => {
    render(
      <Harness
        initialPlace={{
          name: "Pool",
          address: "1 Lane",
          latitude: 1,
          longitude: 1,
          reference: null,
          attribution: ATTRIBUTION,
        }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Remove place Pool/ }));
    expect(screen.getByTestId("place")).toHaveTextContent("none");
    fireEvent.click(screen.getByRole("button", { name: /Search for a place/ }));
    await flush(0);
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Location" }), { key: "Escape" });
    expect(screen.getByLabelText("Location")).not.toHaveAttribute("role", "combobox");
  });

  it.each([
    [429, /Too many searches/],
    [503, /Place search isn't available right now/],
  ])("explains a %s without blocking manual entry", async (status, message) => {
    const { ApiError } = await import("@mykhaya/api-client");
    searchLocations.mockRejectedValue(new ApiError(status, "x"));
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: /Search for a place/ }));
    await flush(0);
    fireEvent.change(screen.getByRole("combobox", { name: "Location" }), {
      target: { value: "riverside" },
    });
    await flush(450);
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(screen.getByLabelText("Location")).toHaveValue("riverside");
  });

  it("states no matches truthfully and offers manual entry", async () => {
    searchLocations.mockResolvedValue(response([]));
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: /Search for a place/ }));
    await flush(0);
    fireEvent.change(screen.getByRole("combobox", { name: "Location" }), {
      target: { value: "nowhere" },
    });
    await flush(450);
    expect(screen.getByRole("status")).toHaveTextContent(
      "No matching places found. You can type the location yourself.",
    );
  });
});
