import { describe, expect, it } from "vitest";
import type { EventOccurrence } from "@mykhaya/shared-types";
import { isAllDayRow, layoutAllDay, layoutDay, zonedMinutes } from "./time-grid";

const event = (id: string, start: string, end: string, extra: Partial<EventOccurrence> = {}) =>
  ({ occurrence_id: id, event_id: id, title: id, start_at: start, end_at: end, is_all_day: false, timezone: "UTC", member_ids: [], ...extra }) as EventOccurrence;
const at = (time: string) => `2026-12-17T${time}:00.000Z`;

describe("time grid", () => {
  it("reads times in the calendar's timezone", () => {
    expect(zonedMinutes(at("18:37"), "UTC")).toBe(18 * 60 + 37);
    expect(zonedMinutes(at("18:37"), "America/New_York")).toBe(13 * 60 + 37);
  });

  it("puts all-day events and events crossing midnight in the all-day row", () => {
    expect(isAllDayRow(event("a", at("09:00"), at("10:00")), "UTC")).toBe(false);
    expect(isAllDayRow(event("b", at("22:00"), "2026-12-18T02:00:00.000Z"), "UTC")).toBe(true);
    expect(isAllDayRow(event("c", "2026-12-17T00:00:00.000Z", "2026-12-18T00:00:00.000Z", { is_all_day: true }), "UTC")).toBe(true);
  });

  it("puts overlapping events side by side and leaves the rest full width", () => {
    const blocks = layoutDay(
      [
        event("swim", at("09:00"), at("10:00")),
        event("call", at("09:30"), at("10:30")),
        event("walk", at("10:15"), at("11:00")),
        event("lunch", at("12:00"), at("13:00")),
      ],
      "UTC",
    );
    const by = Object.fromEntries(blocks.map((block) => [block.event.title, block]));
    // swim, call and walk chain into one cluster: two lanes, walk reuses swim's.
    expect([by.swim!.lane, by.call!.lane, by.walk!.lane]).toEqual([0, 1, 0]);
    expect([by.swim!.lanes, by.call!.lanes, by.walk!.lanes]).toEqual([2, 2, 2]);
    expect([by.lunch!.lane, by.lunch!.lanes]).toEqual([0, 1]);
  });

  it("three at once take three lanes", () => {
    const blocks = layoutDay([event("a", at("09:00"), at("10:00")), event("b", at("09:00"), at("10:00")), event("c", at("09:15"), at("09:45"))], "UTC");
    expect(blocks.map((block) => block.lane).sort()).toEqual([0, 1, 2]);
    expect(new Set(blocks.map((block) => block.lanes))).toEqual(new Set([3]));
  });

  it("draws a multi-day event as one bar across its days, clipped to the week, stacking when they meet", () => {
    const days = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20"];
    const allDay = (id: string, from: string, to: string) =>
      event(id, `${from}T00:00:00.000Z`, `${to}T00:00:00.000Z`, { is_all_day: true });
    const bars = layoutAllDay(
      [allDay("trip", "2026-12-12", "2026-12-16"), allDay("oncall", "2026-12-15", "2026-12-22"), allDay("later", "2026-12-25", "2026-12-26")],
      days,
      "UTC",
    );
    const by = Object.fromEntries(bars.map((bar) => [bar.event.title, bar]));
    expect(by.trip).toMatchObject({ first: 0, last: 1, row: 0 });
    expect(by.oncall).toMatchObject({ first: 1, last: 6, row: 1 });
    expect(by.later).toBeUndefined();
  });
});
