// MyKhaya's one authoritative country dataset (ISO 3166-1 alpha-2,
// officially assigned codes) is iso-3166-1.json beside this file. The API
// carries a checked copy (apps/api/mykhaya/countries.py, verified by
// apps/api/tests/test_country_dataset_consistency.py). Edit the JSON first.
// See docs/architecture/location-services.md §21.15.
import dataset from "./iso-3166-1.json";

export interface Country {
  /** ISO 3166-1 alpha-2 code, upper case. */
  code: string;
  /** English short name shown to people. */
  name: string;
  /** Other names people search by (for example "UK", "USA"). */
  aliases: readonly string[];
}

export const COUNTRIES: readonly Country[] = dataset.countries;

const BY_CODE = new Map(COUNTRIES.map((country) => [country.code, country]));

/** The country for a code, or undefined for an unknown or empty code. */
export function countryByCode(
  code: string | null | undefined,
): Country | undefined {
  return code ? BY_CODE.get(code.toUpperCase()) : undefined;
}
