// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

let native = false;
let width = 1440;
let search = new URLSearchParams();
const replace = vi.fn();
const listeners = new Set<() => void>();

vi.mock("./native-runtime", () => ({ isNativeShell: () => native }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  useSearchParams: () => search,
}));

const { selectionFrom, useDeskSelection } = await import("./use-desk-selection");

function setWidth(next: number) {
  width = next;
  act(() => listeners.forEach((listener) => listener()));
}

beforeEach(() => {
  native = false;
  width = 1440;
  search = new URLSearchParams();
  replace.mockReset();
  listeners.clear();
  window.matchMedia = vi.fn((query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1]);
    return {
      get matches() {
        return width >= min;
      },
      media: query,
      addEventListener: (_: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
    } as unknown as MediaQueryList;
  });
});

const lists = (fallback: string | null = null) => useDeskSelection("list", "/lists", "/lists", fallback);

describe("selectionFrom", () => {
  it("accepts server ids and ignores anything else", () => {
    expect(selectionFrom("3f2a9c1e-0b1d-4c55-9a77-0e5d6b2c1a10")).toBe("3f2a9c1e-0b1d-4c55-9a77-0e5d6b2c1a10");
    for (const bad of [null, "", "../x", "a/b", "x?y", "<script>", "a".repeat(65)]) expect(selectionFrom(bad), String(bad)).toBeNull();
  });
});

describe("useDeskSelection", () => {
  it("at 1280px and wider, rows link beside the index and the chosen item is open", () => {
    search = new URLSearchParams("list=l2");
    const { result } = renderHook(() => lists());
    expect(result.current.desktopLayer).toBe(true);
    expect(result.current.hrefFor("l1")).toBe("/lists?list=l1");
    expect(result.current.selectedId).toBe("l2");
    expect(result.current.openId).toBe("l2");
    expect(replace).not.toHaveBeenCalled();
  });

  it("below 1280px, rows link to the item's own page and a ?list= arrival goes there", () => {
    width = 1279;
    search = new URLSearchParams("list=l2");
    const { result } = renderHook(() => lists());
    expect(result.current.hrefFor("l1")).toBe("/lists/l1");
    expect(result.current.openId).toBeNull();
    expect(replace).toHaveBeenCalledWith("/lists/l2");
  });

  it("in the native app at any width, behaves as below 1280px", () => {
    native = true;
    width = 1920;
    search = new URLSearchParams("list=l2");
    const { result } = renderHook(() => lists());
    expect(result.current.desktopLayer).toBe(false);
    expect(result.current.hrefFor("l1")).toBe("/lists/l1");
    expect(result.current.openId).toBeNull();
    expect(replace).toHaveBeenCalledWith("/lists/l2");
  });

  it("keeps an open item mounted when the window narrows below 1280px, without navigating", () => {
    search = new URLSearchParams("list=l2");
    const { result } = renderHook(() => lists());
    expect(result.current.openId).toBe("l2");
    setWidth(1024);
    expect(result.current.desktopLayer).toBe(false);
    expect(result.current.openId).toBe("l2");
    expect(replace).not.toHaveBeenCalled();
  });

  it("ignores a malformed choice", () => {
    search = new URLSearchParams("list=../x");
    const { result } = renderHook(() => lists());
    expect(result.current.selectedId).toBeNull();
    expect(result.current.openId).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });

  it("with nothing chosen, shows the first item at 1280px and wider without touching the URL", () => {
    const { result } = renderHook(() => lists("l1"));
    expect(result.current.selectedId).toBeNull();
    expect(result.current.openId).toBe("l1");
    expect(replace).not.toHaveBeenCalled();
  });

  it("with nothing chosen, shows nothing below 1280px or in the app", () => {
    width = 1279;
    expect(renderHook(() => lists("l1")).result.current.openId).toBeNull();
    width = 1920;
    native = true;
    expect(renderHook(() => lists("l1")).result.current.openId).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });

  it("keeps the first item mounted when the window narrows below 1280px", () => {
    const { result } = renderHook(() => lists("l1"));
    expect(result.current.openId).toBe("l1");
    setWidth(1024);
    expect(result.current.openId).toBe("l1");
  });

  it("replaces, never pushes, when it chooses for the person", () => {
    const { result } = renderHook(() => lists());
    result.current.replaceWith("l1");
    expect(replace).toHaveBeenCalledWith("/lists?list=l1", { scroll: false });
    result.current.replaceWith(null);
    expect(replace).toHaveBeenLastCalledWith("/lists", { scroll: false });
  });
});
