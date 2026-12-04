import { describe, expect, it } from "vitest";
import { legalPublicPath } from "./legal-logic";

describe("stable legal public routes", () => {
  it.each([
    ["terms", "/legal/terms"],
    ["privacy", "/legal/privacy"],
    ["children_privacy", "/legal/children"],
    ["cookies", "/legal/cookies"],
    ["founding_beta_terms", "/legal/founding-beta-terms"],
  ] as const)("resolves %s independently of the assigned document key", (purpose, path) => {
    expect(legalPublicPath(purpose)).toBe(path);
  });
});
