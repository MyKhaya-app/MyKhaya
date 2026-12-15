"use client";

import { useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import {
  COUNTRIES,
  countryByCode,
  type Country,
} from "@mykhaya/shared-types/countries";

/**
 * A searchable Country or region selector (docs/architecture/location-services.md
 * §21.15). Type a name, a code or a common alternative name ("UK", "USA"),
 * then choose from the list. Only countries from MyKhaya's one ISO dataset
 * can be chosen; there is no free text.
 *
 * Accessible combobox: the arrow keys move through the list, Enter chooses
 * (and never submits the surrounding form), Escape closes and restores the
 * current choice. The list is inline below the input, not a floating popover,
 * so it scrolls with forms and sheets and stays clear of the on-screen
 * keyboard. Optional `noneLabel` offers an explicit "no country" choice.
 */

type Props = {
  value: string | null;
  onChange: (code: string | null) => void;
  label: string;
  hint?: string;
  error?: string;
  /** An extra first option meaning "no country", e.g. "Not now". */
  noneLabel?: string;
  /** Name for a hidden input carrying the code, for FormData forms. */
  name?: string;
  disabled?: boolean;
  id?: string;
};

type Option = { code: string | null; name: string };

function fold(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[’']/g, "'")
    .toLowerCase()
    .trim();
}

function rank(country: Country, query: string): number | null {
  const name = fold(country.name);
  const aliases = country.aliases.map(fold);
  // An exact code, name or common alternative ("uk", "usa") always wins.
  if (country.code.toLowerCase() === query || name === query || aliases.includes(query)) return 0;
  if (name.startsWith(query)) return 1;
  if (aliases.some((alias) => alias.startsWith(query))) return 2;
  if (name.split(/[\s(,-]+/).some((word) => word.startsWith(query))) return 3;
  if (name.includes(query)) return 4;
  return null;
}

const BY_NAME = [...COUNTRIES].sort((a, b) =>
  a.name.localeCompare(b.name, "en"),
);

export function filterCountries(query: string): Country[] {
  const folded = fold(query);
  if (!folded) return BY_NAME;
  return BY_NAME.map((country) => ({ country, score: rank(country, folded) }))
    .filter(
      (entry): entry is { country: Country; score: number } =>
        entry.score !== null,
    )
    .sort(
      (a, b) =>
        a.score - b.score || a.country.name.localeCompare(b.country.name, "en"),
    )
    .map((entry) => entry.country);
}

export function CountryPicker({
  value,
  onChange,
  label,
  hint,
  error,
  noneLabel,
  name,
  disabled = false,
  id,
}: Props) {
  const generatedId = useId();
  const inputId = id ?? `${generatedId}-input`;
  const listboxId = `${generatedId}-listbox`;
  const hintId = `${generatedId}-hint`;
  const errorId = `${generatedId}-error`;
  const statusId = `${generatedId}-status`;
  const selected = countryByCode(value);
  const [query, setQuery] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);

  const options = useMemo<Option[]>(() => {
    const countries = filterCountries(query ?? "").map((country) => ({
      code: country.code,
      name: country.name,
    }));
    return noneLabel && !(query ?? "").trim()
      ? [{ code: null, name: noneLabel }, ...countries]
      : countries;
  }, [noneLabel, query]);

  const shown = query ?? selected?.name ?? "";

  function close() {
    setOpen(false);
    setQuery(null);
    setActiveIndex(-1);
  }

  function choose(option: Option) {
    onChange(option.code);
    close();
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((index) =>
        options.length ? (index + 1) % options.length : -1,
      );
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((index) => (index <= 0 ? options.length - 1 : index - 1));
    } else if (event.key === "Enter") {
      // Never submit the surrounding form from inside the picker.
      if (open) event.preventDefault();
      const option =
        options[activeIndex] ??
        (query && options.length === 1 ? options[0] : undefined);
      if (open && option) choose(option);
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      // A surrounding sheet listens on `document`, where Next mounts React too.
      event.nativeEvent.stopImmediatePropagation();
      close();
    }
  }

  const describedBy = [hint ? hintId : null, error ? errorId : null, statusId]
    .filter(Boolean)
    .join(" ");
  const status = !open
    ? ""
    : options.length
      ? `${options.length} option${options.length === 1 ? "" : "s"}. Use the arrow keys to choose.`
      : "No country or region matches. Check the spelling.";

  return (
    <div className="form-field country-picker">
      <label className="form-field-label" htmlFor={inputId}>
        {label}
      </label>
      <input
        ref={inputRef}
        id={inputId}
        type="text"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={listboxId}
        aria-activedescendant={
          open && activeIndex >= 0 ? `${listboxId}-${activeIndex}` : undefined
        }
        aria-describedby={describedBy}
        aria-invalid={error ? true : undefined}
        autoComplete="off"
        spellCheck={false}
        placeholder={
          noneLabel && !selected ? "Search for a country or region" : undefined
        }
        value={shown}
        disabled={disabled}
        onFocus={() => setOpen(true)}
        onChange={(event) => {
          setQuery(event.target.value);
          setOpen(true);
          setActiveIndex(-1);
        }}
        onKeyDown={onKeyDown}
        onBlur={(event) => {
          // A click on an option arrives after blur; keep the list until then.
          const next = event.relatedTarget as Node | null;
          if (next && event.currentTarget.parentElement?.contains(next)) return;
          close();
        }}
      />
      {hint && (
        <p className="form-field-hint" id={hintId}>
          {hint}
        </p>
      )}
      {error && (
        <p className="field-error form-field-error" id={errorId}>
          {error}
        </p>
      )}
      <p
        className="visually-hidden"
        id={statusId}
        role="status"
        aria-live="polite"
      >
        {status}
      </p>
      {open && (
        <ul
          className="country-picker-options"
          id={listboxId}
          role="listbox"
          aria-label={label}
        >
          {options.map((option, index) => (
            <li
              key={option.code ?? "none"}
              id={`${listboxId}-${index}`}
              role="option"
              aria-selected={option.code === (value ?? null)}
              className={`country-picker-option${index === activeIndex ? " active" : ""}${
                option.code === null ? " none" : ""
              }`}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                choose(option);
                inputRef.current?.focus();
              }}
            >
              {option.name}
            </li>
          ))}
          {!options.length && (
            <li className="country-picker-empty" aria-hidden="true">
              No matches
            </li>
          )}
        </ul>
      )}
      {name && <input type="hidden" name={name} value={value ?? ""} />}
    </div>
  );
}
