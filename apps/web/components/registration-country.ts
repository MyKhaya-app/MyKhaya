// The Country or region field on every self-registration screen
// (docs/architecture/location-services.md §21.15, §21.17). One place for its
// wording and for how it follows the API's advertised capability, so the
// register page and the provider account-choice screen cannot drift apart.

export const REGISTRATION_COUNTRY_HINT =
  "Helps MyKhaya personalise local information, services and features. You can change this in your profile at any time.";
export const REGISTRATION_COUNTRY_MISSING = "Choose your country or region.";

export type RegistrationCountryMode = "hidden" | "optional" | "required";

/**
 * hidden: an older API that does not accept the field (never sent).
 * optional: an API that accepts but does not require it (Batch 1A).
 * required: the current API, which refuses registration without it.
 */
export function registrationCountryMode(
  state: { country_preference_supported?: boolean; country_preference_required?: boolean } | null | undefined,
): RegistrationCountryMode {
  if (state?.country_preference_supported !== true) return "hidden";
  return state.country_preference_required === true ? "required" : "optional";
}
