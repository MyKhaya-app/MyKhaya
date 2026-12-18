// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderHook } from "@testing-library/react";

const replace = vi.fn();
const push = vi.fn();
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push }),
  usePathname: () => "/settings/routines-reminders",
  useSearchParams: () => new URLSearchParams(search),
}));

const { CREATE_INTENTS, parseCreateDetails, parseCreateIntent, useCreateIntent, withoutCreateParam } = await import("./use-create-intent");

beforeEach(() => {
  vi.clearAllMocks();
  search = "";
});

describe("?create= intents", () => {
  it("accepts exactly event, reminder, routine, todo and meal", () => {
    expect([...CREATE_INTENTS]).toEqual(["event", "reminder", "routine", "todo", "meal"]);
    for (const intent of CREATE_INTENTS) expect(parseCreateIntent(intent)).toBe(intent);
    for (const other of ["", "EVENT", "list", "invite", "javascript:alert(1)", "event ", null, undefined]) {
      expect(parseCreateIntent(other), String(other)).toBeNull();
    }
  });

  it("removes only the create parameter from the URL", () => {
    expect(withoutCreateParam("/calendar", "create=event")).toBe("/calendar");
    expect(withoutCreateParam("/settings/routines-reminders", "type=todos&create=todo")).toBe(
      "/settings/routines-reminders?type=todos",
    );
  });

  it("opens once when ready, then clears itself with replace (no history entry)", () => {
    search = "type=reminders&create=reminder";
    const onIntent = vi.fn();
    const { rerender } = renderHook(({ ready }) => useCreateIntent(["routine", "reminder", "todo"], ready, onIntent), {
      initialProps: { ready: false },
    });
    expect(onIntent).not.toHaveBeenCalled();
    rerender({ ready: true });
    rerender({ ready: true });
    expect(onIntent).toHaveBeenCalledTimes(1);
    expect(onIntent).toHaveBeenCalledWith("reminder", { slot: null, date: null });
    expect(replace).toHaveBeenCalledTimes(1);
    expect(replace).toHaveBeenCalledWith("/settings/routines-reminders?type=reminders", { scroll: false });
    expect(push).not.toHaveBeenCalled();
  });

  it("ignores values that are not create intents, and leaves the URL alone", () => {
    for (const value of ["bogus", "invite", "", "%3Cscript%3E"]) {
      search = `create=${value}`;
      const onIntent = vi.fn();
      renderHook(() => useCreateIntent(["routine", "reminder", "todo"], true, onIntent));
      expect(onIntent, value).not.toHaveBeenCalled();
    }
    expect(replace).not.toHaveBeenCalled();
  });

  it("ignores an intent this page does not handle", () => {
    search = "create=meal";
    const onIntent = vi.fn();
    renderHook(() => useCreateIntent(["routine", "reminder", "todo"], true, onIntent));
    expect(onIntent).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it("reads a meal's slot and date strictly, ignoring anything invalid", () => {
    const read = (search: string) => parseCreateDetails(new URLSearchParams(search));
    expect(read("create=meal&slot=lunch&date=2026-12-18")).toEqual({ slot: "lunch", date: "2026-12-18" });
    for (const [search, expected] of [
      ["slot=supper&date=2026-02-30", { slot: null, date: null }],
      ["slot=Lunch&date=18/12/2026", { slot: null, date: null }],
      ["slot=dinner&date=2026-12-18T10:00", { slot: "dinner", date: null }],
      ["date=2026-12-18&slot=%3Cb%3E", { slot: null, date: "2026-12-18" }],
      ["", { slot: null, date: null }],
    ] as const) expect(read(search), search).toEqual(expected);
  });

  it("passes the details and clears slot and date only for a meal", () => {
    search = "create=meal&slot=breakfast&date=2026-12-18&week=2";
    const onIntent = vi.fn();
    renderHook(() => useCreateIntent(["meal"], true, onIntent));
    expect(onIntent).toHaveBeenCalledWith("meal", { slot: "breakfast", date: "2026-12-18" });
    expect(replace).toHaveBeenCalledWith("/settings/routines-reminders?week=2", { scroll: false });
    // Calendar's own ?date= deep link is never removed by an event intent.
    expect(withoutCreateParam("/calendar", "create=event&view=week&date=2026-12-18", "event")).toBe("/calendar?view=week&date=2026-12-18");
  });

  it("does nothing without the parameter", () => {
    const onIntent = vi.fn();
    renderHook(() => useCreateIntent(["event"], true, onIntent));
    expect(onIntent).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });
});
