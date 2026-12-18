// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return { ...actual, api: { ...actual.api, listEvents: vi.fn(), notificationPreferences: vi.fn() } };
});
const { api } = await import("@mykhaya/api-client");
const { glanceTiles, homeClock, householdItemsToGet, loadWeek, nowLineIndex, useOncePerHome, weekDayHref } = await import("./home-desktop");
const { linkedCalendarView } = await import("../calendar/calendar-utils");

beforeEach(() => vi.clearAllMocks());

describe("useOncePerHome", () => {
  it("loads once when enabled and keeps the result across 1280px crossings", async () => {
    const load = vi.fn().mockResolvedValue("data");
    const { result, rerender } = renderHook(({ home, on }) => useOncePerHome(home, on, load), {
      initialProps: { home: "home-1", on: false },
    });
    expect(result.current.state).toBe("idle");
    expect(load).not.toHaveBeenCalled();
    rerender({ home: "home-1", on: true });
    await waitFor(() => expect(result.current).toEqual({ state: "ready", value: "data" }));
    rerender({ home: "home-1", on: false });
    rerender({ home: "home-1", on: true });
    expect(result.current).toEqual({ state: "ready", value: "data" });
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("loads afresh for another Home, and reports a failure", async () => {
    const load = vi.fn().mockResolvedValueOnce("one").mockRejectedValueOnce(new Error("down"));
    const { result, rerender } = renderHook(({ home }) => useOncePerHome(home, true, load), { initialProps: { home: "home-1" } });
    await waitFor(() => expect(result.current.state).toBe("ready"));
    rerender({ home: "home-2" });
    await waitFor(() => expect(result.current.state).toBe("error"));
    expect(load).toHaveBeenLastCalledWith("home-2");
  });
});

describe("This week", () => {
  it("covers the Home's week from its own midnight, starting on the person's first day", async () => {
    (api.notificationPreferences as ReturnType<typeof vi.fn>).mockResolvedValue({ week_starts_on: "sunday" });
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
    // Thursday 17 December 2026, 23:30 in New York is already Friday in UTC.
    const week = await loadWeek("home-1", "America/New_York", new Date("2026-12-18T04:30:00Z"));
    expect(week.days).toEqual(["2026-12-13", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19"]);
    expect(api.listEvents).toHaveBeenCalledWith("home-1", {
      start_at: "2026-12-13T05:00:00.000Z",
      end_at: "2026-12-20T05:00:00.000Z",
    });
  });

  it("starts on Monday when the preference cannot be read", async () => {
    (api.notificationPreferences as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("down"));
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
    const week = await loadWeek("home-1", "Europe/London", new Date("2026-12-17T12:00:00Z"));
    expect(week.days[0]).toBe("2026-12-14");
  });

  it("links a day to Calendar's Week view on it, which Calendar reads back", () => {
    expect(weekDayHref("2026-12-17")).toBe("/calendar?view=week&date=2026-12-17");
    const linked = linkedCalendarView("week", "2026-12-17");
    expect(linked.view).toBe("week");
    expect(linked.date?.toISOString()).toBe("2026-12-17T00:00:00.000Z");
  });

  it("Calendar ignores a view or day it does not have", () => {
    expect(linkedCalendarView("year", "2026-02-30")).toEqual({ view: null, date: null });
    expect(linkedCalendarView(null, "17/12/2026")).toEqual({ view: null, date: null });
    expect(linkedCalendarView("day", null)).toEqual({ view: "day", date: null });
  });
});

describe("Now line", () => {
  it("reads the clock in the Home's timezone", () => {
    const now = new Date("2026-12-17T18:37:00Z");
    expect(homeClock("Europe/London", now)).toBe("18:37");
    expect(homeClock("America/New_York", now)).toBe("13:37");
    expect(homeClock("Asia/Kolkata", now)).toBe("00:07");
  });

  it("goes after all-day events and before the first event yet to start", () => {
    const now = new Date("2026-12-17T12:00:00Z");
    const events = [
      { is_all_day: true, start_at: "2026-12-17T00:00:00Z" },
      { is_all_day: false, start_at: "2026-12-17T09:00:00Z" },
      { is_all_day: false, start_at: "2026-12-17T15:00:00Z" },
    ];
    expect(nowLineIndex(events, now)).toBe(2);
    expect(nowLineIndex(events.slice(0, 2), now)).toBe(2);
    expect(nowLineIndex([], now)).toBe(0);
  });
});

describe("glance tiles", () => {
  it("leaves out a tile whose data is not available, never showing a 0 that might be wrong", () => {
    expect(glanceTiles({ eventsToday: 3, nudgesDue: null, itemsToGet: 0 }).map((tile) => tile.id)).toEqual(["events", "lists"]);
    expect(glanceTiles({ eventsToday: null, nudgesDue: null, itemsToGet: null })).toEqual([]);
    expect(glanceTiles({ eventsToday: 1, nudgesDue: 1, itemsToGet: 1 }).map((tile) => tile.label)).toEqual([
      "event today", "nudge due", "item on household lists",
    ]);
  });

  it("counts unticked items across household lists", () => {
    expect(householdItemsToGet([{ remaining_count: 4 }, { remaining_count: 0 }, { remaining_count: 2 }] as never)).toBe(6);
  });
});
