import { describe, expect, it } from "vitest";
import {
  MAP_QUERY_MAX_LENGTH,
  mapSearchLinks,
  normaliseMapQuery,
  type MapProvider,
} from "./map-links";

function urlFor(text: string, provider: MapProvider): URL {
  const link = mapSearchLinks(text).find((item) => item.provider === provider);
  if (!link) throw new Error(`no ${provider} link for ${JSON.stringify(text)}`);
  return new URL(link.url);
}

describe("mapSearchLinks", () => {
  it("returns nothing for a missing or blank location", () => {
    expect(mapSearchLinks(null)).toEqual([]);
    expect(mapSearchLinks(undefined)).toEqual([]);
    expect(mapSearchLinks("")).toEqual([]);
    expect(mapSearchLinks("   \n\t ")).toEqual([]);
  });

  it("builds Apple Maps and Google Maps search links on the fixed approved HTTPS hosts", () => {
    const links = mapSearchLinks("Leisure centre");
    expect(links.map((link) => link.label)).toEqual(["Apple Maps", "Google Maps"]);
    const apple = urlFor("Leisure centre", "apple");
    const google = urlFor("Leisure centre", "google");

    expect(apple.protocol).toBe("https:");
    expect(apple.host).toBe("maps.apple.com");
    expect(apple.pathname).toBe("/");
    expect([...apple.searchParams.keys()]).toEqual(["q"]);
    expect(apple.searchParams.get("q")).toBe("Leisure centre");

    expect(google.protocol).toBe("https:");
    expect(google.host).toBe("www.google.com");
    expect(google.pathname).toBe("/maps/search/");
    expect([...google.searchParams.keys()]).toEqual(["api", "query"]);
    expect(google.searchParams.get("api")).toBe("1");
    expect(google.searchParams.get("query")).toBe("Leisure centre");
  });

  it("encodes special characters so they stay inside the query value", () => {
    const text = "Grandma's house & garden #2 / 50% off? <b>\"x\"</b> café 東京 😀";
    for (const link of mapSearchLinks(text)) {
      const url = new URL(link.url);
      // The text can never change the host, path or add parameters.
      expect(["maps.apple.com", "www.google.com"]).toContain(url.host);
      expect(url.hash).toBe("");
      expect(url.searchParams.get(link.provider === "apple" ? "q" : "query")).toBe(text);
      expect(link.url).not.toMatch(/[ <>"#]/);
      // The only "&" is the fixed separator in Google's own query string.
      expect(link.url.split("&")).toHaveLength(link.provider === "google" ? 2 : 1);
    }
  });

  it("cannot be steered to another host or scheme by the location text", () => {
    for (const text of [
      "https://evil.example/phish",
      "javascript:alert(1)",
      "//evil.example",
      "@evil.example",
    ]) {
      for (const link of mapSearchLinks(text)) {
        const url = new URL(link.url);
        expect(url.protocol).toBe("https:");
        expect(["maps.apple.com", "www.google.com"]).toContain(url.host);
        expect(url.username).toBe("");
      }
    }
  });

  it("collapses whitespace and strips control characters before searching", () => {
    expect(normaliseMapQuery("  12 High\nStreet\t\u0000Leeds  ")).toBe("12 High Street Leeds");
    expect(urlFor("A\u0007B", "apple").searchParams.get("q")).toBe("A B");
  });

  it("never exceeds the existing 200-character location limit", () => {
    expect(urlFor("x".repeat(500), "apple").searchParams.get("q")).toHaveLength(MAP_QUERY_MAX_LENGTH);
  });
});
