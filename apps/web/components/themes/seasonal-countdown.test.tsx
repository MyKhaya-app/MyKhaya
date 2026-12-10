import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HomeHeroDate } from "@/app/home/home-hero-date";
import { daysUntil, useDaysUntil, type CountdownTarget } from "./seasonal-countdown";

const native = vi.hoisted(() => ({
  enabled: false,
  listener: undefined as ((state: { isActive: boolean }) => void) | undefined,
}));
vi.mock("@/components/native-runtime", () => ({ isNativeShell: () => native.enabled }));
vi.mock("../native-runtime", () => ({ isNativeShell: () => native.enabled }));
vi.mock("@capacitor/app", () => ({
  App: {
    addListener: vi.fn((_event: string, listener: (state: { isActive: boolean }) => void) => {
      native.listener = listener;
      return Promise.resolve({ remove: vi.fn() });
    }),
  },
}));

const CHRISTMAS: CountdownTarget = { month: 12, day: 25 };

function Countdown({ target = CHRISTMAS, timeZone }: { target?: CountdownTarget; timeZone: string }) {
  const days = useDaysUntil(target, timeZone);
  return <span>{days === null ? "none" : String(days)}</span>;
}

function NoTarget() {
  const days = useDaysUntil(undefined, "Europe/London");
  return <span>{days === null ? "none" : String(days)}</span>;
}

beforeEach(() => {
  vi.useFakeTimers();
  native.enabled = false;
  native.listener = undefined;
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("daysUntil", () => {
  it.each([
    ["2026-12-01", 24],
    ["2026-12-07", 18],
    ["2026-12-23", 2],
    ["2026-12-24", 1],
    ["2026-12-25", null],
    ["2026-12-26", null],
    ["2026-12-31", null],
    ["2026-11-30", null],
    ["2027-01-01", null],
  ])("%s gives %s", (key, expected) => {
    expect(daysUntil(key, CHRISTMAS)).toBe(expected);
  });
});

describe("useDaysUntil (the shared Home day clock)", () => {
  it("counts in the household timezone and follows a timezone change", () => {
    // 23:30 UTC on the 23rd is already the 24th in Auckland.
    vi.setSystemTime(new Date("2026-12-23T23:30:00Z"));
    const { container, rerender } = render(<Countdown timeZone="Europe/London" />);
    expect(container.textContent).toBe("2");
    rerender(<Countdown timeZone="Pacific/Auckland" />);
    expect(container.textContent).toBe("1");
  });

  it("changes at midnight while the app stays open, and is gone on Christmas Day", () => {
    vi.setSystemTime(new Date("2026-12-23T23:59:30Z"));
    const { container } = render(<Countdown timeZone="Europe/London" />);
    expect(container.textContent).toBe("2");
    act(() => vi.advanceTimersByTime(60_000));
    expect(container.textContent).toBe("1");
    vi.setSystemTime(new Date("2026-12-24T23:59:30Z"));
    act(() => vi.advanceTimersByTime(60_000));
    expect(container.textContent).toBe("none");
  });

  it("updates when a native app resumes", () => {
    native.enabled = true;
    vi.setSystemTime(new Date("2026-12-07T12:00:00Z"));
    const { container } = render(<Countdown timeZone="Europe/London" />);
    expect(container.textContent).toBe("18");
    vi.setSystemTime(new Date("2026-12-24T09:00:00Z"));
    act(() => native.listener?.({ isActive: true }));
    expect(container.textContent).toBe("1");
  });

  it("does nothing at all without a target (Classic): no timer, no listener", () => {
    vi.setSystemTime(new Date("2026-12-07T12:00:00Z"));
    const { container } = render(<NoTarget />);
    expect(container.textContent).toBe("none");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("shares the Home date's one scheduler instead of adding its own timer", () => {
    vi.setSystemTime(new Date("2026-12-07T12:00:00Z"));
    const { unmount } = render(
      <>
        <HomeHeroDate />
        <Countdown timeZone="Europe/London" />
      </>,
    );
    expect(vi.getTimerCount()).toBe(1);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("an unusable timezone shows nothing", () => {
    vi.setSystemTime(new Date("2026-12-07T12:00:00Z"));
    const { container } = render(<Countdown timeZone="Not/AZone" />);
    expect(container.textContent).toBe("none");
  });
});
