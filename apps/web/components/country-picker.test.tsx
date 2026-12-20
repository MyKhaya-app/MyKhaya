import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { COUNTRIES, countryByCode } from "@mykhaya/shared-types/countries";
import { CountryPicker, filterCountries } from "./country-picker";

function Harness({
  initial = null,
  onChange,
  noneLabel,
}: {
  initial?: string | null;
  onChange?: (code: string | null) => void;
  noneLabel?: string;
}) {
  const [value, setValue] = useState<string | null>(initial);
  return (
    <form onSubmit={(event) => { event.preventDefault(); throw new Error("form submitted"); }}>
      <CountryPicker
        label="Country or region"
        hint="Only you can see it."
        value={value}
        noneLabel={noneLabel}
        name="country_code"
        onChange={(code) => {
          setValue(code);
          onChange?.(code);
        }}
      />
    </form>
  );
}

describe("country dataset (one authoritative source)", () => {
  it("holds every officially assigned ISO 3166-1 alpha-2 code once", () => {
    expect(COUNTRIES).toHaveLength(249);
    const codes = COUNTRIES.map((country) => country.code);
    expect(new Set(codes).size).toBe(249);
    expect(codes.every((code) => /^[A-Z]{2}$/.test(code))).toBe(true);
    expect(countryByCode("gb")?.name).toBe("United Kingdom");
    expect(countryByCode("ZZ")).toBeUndefined();
    expect(countryByCode(null)).toBeUndefined();
  });

  it("every code is one the browser also recognises as a region", () => {
    const names = new Intl.DisplayNames(["en"], { type: "region", fallback: "none" });
    expect(COUNTRIES.filter((country) => !names.of(country.code))).toEqual([]);
  });
});

describe("filterCountries", () => {
  it.each([
    ["uk", "GB"],
    ["United K", "GB"],
    ["usa", "US"],
    ["ire", "IE"],
    ["cote", "CI"],
    ["ivory", "CI"],
    ["turkey", "TR"],
    ["fr", "FR"],
  ])("finds %s first as %s", (query, code) => {
    expect(filterCountries(query)[0]?.code).toBe(code);
  });

  it("lists every country alphabetically for an empty query and nothing for nonsense", () => {
    const all = filterCountries("");
    expect(all).toHaveLength(249);
    expect(all[0]?.name).toBe("Afghanistan");
    expect(filterCountries("zzzz")).toEqual([]);
  });
});

describe("CountryPicker", () => {
  it("is a labelled combobox with its hint and no preselected value", () => {
    render(<Harness />);
    const input = screen.getByRole("combobox", { name: "Country or region" });
    expect(input).toHaveValue("");
    expect(input).toHaveAccessibleDescription(expect.stringContaining("Only you can see it."));
    expect(document.querySelector('input[type="hidden"][name="country_code"]')).toHaveValue("");
  });

  it("chooses by typing and clicking, and shows the chosen name", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<Harness onChange={onChange} />);
    const input = screen.getByRole("combobox", { name: "Country or region" });
    await user.type(input, "new zea");
    await user.click(screen.getByRole("option", { name: "New Zealand" }));
    expect(onChange).toHaveBeenLastCalledWith("NZ");
    expect(input).toHaveValue("New Zealand");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(document.querySelector('input[type="hidden"][name="country_code"]')).toHaveValue("NZ");
  });

  it("supports the keyboard, and Enter chooses without submitting the form", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<Harness onChange={onChange} />);
    const input = screen.getByRole("combobox", { name: "Country or region" });
    await user.type(input, "germ");
    await user.keyboard("{ArrowDown}");
    expect(input).toHaveAttribute("aria-activedescendant");
    await user.keyboard("{Enter}");
    expect(onChange).toHaveBeenLastCalledWith("DE");
    expect(input).toHaveValue("Germany");
  });

  it("Escape closes the list and keeps the existing choice", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<Harness initial="FR" onChange={onChange} />);
    const input = screen.getByRole("combobox", { name: "Country or region" });
    expect(input).toHaveValue("France");
    await user.clear(input);
    await user.type(input, "spa");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(input).toHaveValue("France");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("keeps only the Escape that closes its list; other keys and a later Escape reach the page", async () => {
    // Sheets and dialogs listen on document. Next mounts React there too, which
    // only a real page shows (e2e/location-suggestions-panel.spec.ts).
    const onPage = vi.fn();
    const listen = (event: KeyboardEvent) => void onPage(event.key);
    const user = userEvent.setup();
    render(<Harness initial="FR" />);
    await user.click(screen.getByRole("combobox", { name: "Country or region" }));
    document.addEventListener("keydown", listen);
    await user.keyboard("{ArrowDown}{Escape}");
    expect(onPage.mock.calls).toEqual([["ArrowDown"]]);
    await user.keyboard("{Escape}{Tab}");
    document.removeEventListener("keydown", listen);
    expect(onPage.mock.calls).toEqual([["ArrowDown"], ["Escape"], ["Tab"]]);
  });

  it("offers an explicit 'no country' choice that clears the value", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<Harness initial="GB" noneLabel="Not now" onChange={onChange} />);
    const input = screen.getByRole("combobox", { name: "Country or region" });
    await user.click(input);
    const list = screen.getByRole("listbox", { name: "Country or region" });
    const options = within(list).getAllByRole("option");
    expect(options[0]).toHaveTextContent("Not now");
    expect(within(list).getByRole("option", { name: "United Kingdom" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await user.click(options[0]!);
    expect(onChange).toHaveBeenLastCalledWith(null);
    expect(input).toHaveValue("");
  });

  it("never accepts free text: leaving the field restores the current choice", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <>
        <Harness initial="IE" onChange={onChange} />
        <button type="button">Elsewhere</button>
      </>,
    );
    const input = screen.getByRole("combobox", { name: "Country or region" });
    await user.clear(input);
    await user.type(input, "Atlantis");
    expect(screen.getByRole("status")).toHaveTextContent("No country or region matches");
    await user.click(screen.getByRole("button", { name: "Elsewhere" }));
    expect(input).toHaveValue("Ireland");
    expect(onChange).not.toHaveBeenCalled();
  });
});
