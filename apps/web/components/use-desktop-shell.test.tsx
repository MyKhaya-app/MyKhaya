// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { renderToString } from "react-dom/server";

let native = false;
vi.mock("./native-runtime", () => ({ isNativeShell: () => native }));

const { useDesktopShellActive, useWideDesktopShellActive, wideDesktopShellViewport, useFinePointer, FINE_POINTER_QUERY, WIDE_DESKTOP_SHELL_MIN_WIDTH } = await import("./use-desktop-shell");

let width = 1440;
let mouse = true;
const listeners = new Set<() => void>();
function setWidth(next: number) {
  width = next;
  act(() => listeners.forEach((listener) => listener()));
}

beforeEach(() => {
  native = false;
  width = 1440;
  mouse = true;
  listeners.clear();
  window.matchMedia = vi.fn((query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1]);
    return {
      get matches() {
        return query === FINE_POINTER_QUERY ? mouse : width >= min;
      },
      media: query,
      addEventListener: (_: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
    } as unknown as MediaQueryList;
  });
});
afterEach(() => vi.restoreAllMocks());

describe("useWideDesktopShellActive", () => {
  it("uses 1280px", () => {
    expect(WIDE_DESKTOP_SHELL_MIN_WIDTH).toBe(1280);
  });

  it("is true at and above 1280px in the browser", () => {
    width = 1280;
    expect(renderHook(() => useWideDesktopShellActive()).result.current).toBe(true);
    width = 1920;
    expect(renderHook(() => useWideDesktopShellActive()).result.current).toBe(true);
  });

  it("is false below 1280px in the browser", () => {
    for (const below of [320, 760, 1024, 1279]) {
      width = below;
      expect(renderHook(() => useWideDesktopShellActive()).result.current, `${below}px`).toBe(false);
    }
  });

  it("is false inside the native shell at any width", () => {
    native = true;
    for (const any of [393, 1024, 1366, 1920]) {
      width = any;
      expect(renderHook(() => useWideDesktopShellActive()).result.current, `${any}px`).toBe(false);
    }
  });

  it("is false on the server and before mount", () => {
    function Probe() {
      return <span>{String(useWideDesktopShellActive())}</span>;
    }
    expect(renderToString(<Probe />)).toContain("false");
  });

  it("follows the window across 1279/1280px", () => {
    width = 1279;
    const { result } = renderHook(() => useWideDesktopShellActive());
    expect(result.current).toBe(false);
    setWidth(1280);
    expect(result.current).toBe(true);
    setWidth(1279);
    expect(result.current).toBe(false);
  });

  it("leaves useDesktopShellActive on its 760px breakpoint", () => {
    width = 760;
    expect(renderHook(() => useDesktopShellActive()).result.current).toBe(true);
    width = 759;
    expect(renderHook(() => useDesktopShellActive()).result.current).toBe(false);
  });
});

describe("useFinePointer", () => {
  it("matches the stylesheet's mouse-only dialog rule", () => {
    expect(FINE_POINTER_QUERY).toBe("(hover: hover) and (pointer: fine)");
  });

  it("is true with a mouse or trackpad and false on a touch screen", () => {
    expect(renderHook(() => useFinePointer()).result.current).toBe(true);
    mouse = false;
    expect(renderHook(() => useFinePointer()).result.current).toBe(false);
  });

  it("follows a change of pointer", () => {
    mouse = false;
    const { result } = renderHook(() => useFinePointer());
    expect(result.current).toBe(false);
    mouse = true;
    act(() => listeners.forEach((listener) => listener()));
    expect(result.current).toBe(true);
  });

  it("is false inside the native shell and on the server", () => {
    native = true;
    expect(renderHook(() => useFinePointer()).result.current).toBe(false);
    native = false;
    function Probe() {
      return <span>{String(useFinePointer())}</span>;
    }
    expect(renderToString(<Probe />)).toContain("false");
  });
});

describe("wideDesktopShellViewport", () => {
  it("reads 1280px at once in the browser, and is false in the native shell", () => {
    width = 1280;
    expect(wideDesktopShellViewport()).toBe(true);
    width = 1279;
    expect(wideDesktopShellViewport()).toBe(false);
    native = true;
    width = 1920;
    expect(wideDesktopShellViewport()).toBe(false);
  });
});
