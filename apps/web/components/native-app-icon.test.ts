import { beforeEach, describe, expect, it, vi } from "vitest";

// The AppIcon bridge against a fake native plugin. Native behaviour itself
// (UIKit, the system alert) is only provable on a device.

const plugin = { getState: vi.fn(), setIcon: vi.fn() };
vi.mock("@capacitor/core", () => ({ registerPlugin: () => plugin }));

let platform: "ios" | "android" | "web" = "ios";
let pluginPresent = true;
vi.mock("./native-runtime", () => ({
  nativePlatform: () => platform,
  nativePluginAvailable: (name: string) => platform !== "web" && pluginPresent && name === "AppIcon",
}));

const { applyNativeAppIcon, isSeasonalIcon, nativeAppIconAvailable, readNativeAppIcon } = await import("./native-app-icon");

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  platform = "ios";
  pluginPresent = true;
  plugin.getState.mockReset().mockResolvedValue({ supported: true, current: "classic" });
  plugin.setIcon.mockReset();
});

describe("availability", () => {
  it("is available only in an iOS build that has the plugin", () => {
    expect(nativeAppIconAvailable()).toBe(true);
  });

  it.each([
    ["the web", "web" as const, true],
    ["Android", "android" as const, true],
    ["an older iOS build without the plugin", "ios" as const, false],
  ])("is unavailable on %s, with no bridge call and no error", async (_label, value, present) => {
    platform = value;
    pluginPresent = present;
    expect(nativeAppIconAvailable()).toBe(false);
    await expect(readNativeAppIcon()).resolves.toBeNull();
    await expect(applyNativeAppIcon("classic")).resolves.toEqual({ ok: false, reason: "unavailable" });
    expect(plugin.getState).not.toHaveBeenCalled();
    expect(plugin.setIcon).not.toHaveBeenCalled();
  });

  it("treats a failing bridge read as unavailable rather than an error", async () => {
    plugin.getState.mockRejectedValue(new Error("UNIMPLEMENTED"));
    await expect(readNativeAppIcon()).resolves.toBeNull();
  });
});

describe("current icon", () => {
  it.each([
    [{ supported: true, current: "classic" }, { supported: true, current: "classic" }],
    [{ supported: true, current: "christmas" }, { supported: true, current: "christmas" }],
    [{ supported: true, current: "AppIcon-Halloween" }, { supported: true, current: "unknown" }],
    [{ supported: false, current: "classic" }, { supported: false, current: "classic" }],
  ])("reports what iOS says (%j)", async (raw, expected) => {
    plugin.getState.mockResolvedValue(raw);
    await expect(readNativeAppIcon()).resolves.toEqual(expected);
  });

  it("rejects a malformed native answer", async () => {
    plugin.getState.mockResolvedValue({ current: "classic" });
    await expect(readNativeAppIcon()).resolves.toBeNull();
  });
});

describe("applying", () => {
  it("applies an approved icon and reports the icon iOS then reports", async () => {
    plugin.setIcon.mockResolvedValue({ supported: true, current: "christmas", changed: true });
    await expect(applyNativeAppIcon("christmas")).resolves.toEqual({
      ok: true,
      changed: true,
      state: { supported: true, current: "christmas" },
    });
    expect(plugin.setIcon).toHaveBeenCalledWith({ icon: "christmas" });
  });

  it("restores the primary icon", async () => {
    plugin.setIcon.mockResolvedValue({ supported: true, current: "classic", changed: true });
    await expect(applyNativeAppIcon("classic")).resolves.toMatchObject({ ok: true, state: { current: "classic" } });
    expect(plugin.setIcon).toHaveBeenCalledWith({ icon: "classic" });
  });

  it("never sends an unapproved icon to native code", async () => {
    for (const name of ["AppIcon-Christmas", "halloween", "../AppIcon", "", "__proto__"]) {
      await expect(applyNativeAppIcon(name as never)).resolves.toEqual({ ok: false, reason: "unknown_icon" });
    }
    expect(plugin.setIcon).not.toHaveBeenCalled();
  });

  it.each([["unsupported"], ["unknown_icon"], ["busy"], ["not_active"], ["failed"]])(
    "passes on the native refusal %s",
    async (code) => {
      plugin.setIcon.mockRejectedValue(Object.assign(new Error("native"), { code }));
      await expect(applyNativeAppIcon("christmas")).resolves.toEqual({ ok: false, reason: code });
    },
  );

  it("reports an unexpected failure as failed, never as success", async () => {
    plugin.setIcon.mockRejectedValue(new Error("Some raw system text"));
    await expect(applyNativeAppIcon("christmas")).resolves.toEqual({ ok: false, reason: "failed" });
    plugin.setIcon.mockResolvedValue({ changed: true });
    await expect(applyNativeAppIcon("christmas")).resolves.toEqual({ ok: false, reason: "failed" });
  });

  it("does not report success before iOS answers, and refuses a concurrent request", async () => {
    const native = deferred<{ supported: boolean; current: string; changed: boolean }>();
    plugin.setIcon.mockReturnValue(native.promise);
    let settled = false;
    const first = applyNativeAppIcon("christmas").then((result) => {
      settled = true;
      return result;
    });
    await Promise.resolve();
    expect(settled).toBe(false);
    // A duplicate or concurrent request while iOS is still answering.
    await expect(applyNativeAppIcon("christmas")).resolves.toEqual({ ok: false, reason: "busy" });
    await expect(applyNativeAppIcon("classic")).resolves.toEqual({ ok: false, reason: "busy" });
    expect(plugin.setIcon).toHaveBeenCalledTimes(1);
    native.resolve({ supported: true, current: "christmas", changed: true });
    await expect(first).resolves.toMatchObject({ ok: true });
    // Free again afterwards.
    plugin.setIcon.mockResolvedValue({ supported: true, current: "classic", changed: true });
    await expect(applyNativeAppIcon("classic")).resolves.toMatchObject({ ok: true });
  });

  it("is free again after a failure", async () => {
    plugin.setIcon.mockRejectedValueOnce(Object.assign(new Error("x"), { code: "failed" }));
    await applyNativeAppIcon("christmas");
    plugin.setIcon.mockResolvedValue({ supported: true, current: "christmas", changed: true });
    await expect(applyNativeAppIcon("christmas")).resolves.toMatchObject({ ok: true });
  });
});

describe("reading (restoration Option A)", () => {
  it("shares one bridge call between readers asking at the same moment, and asks again later", async () => {
    const native = deferred<{ supported: boolean; current: string }>();
    plugin.getState.mockReturnValueOnce(native.promise);
    const a = readNativeAppIcon();
    const b = readNativeAppIcon();
    native.resolve({ supported: true, current: "christmas" });
    await expect(a).resolves.toEqual({ supported: true, current: "christmas" });
    await expect(b).resolves.toEqual({ supported: true, current: "christmas" });
    expect(plugin.getState).toHaveBeenCalledTimes(1);
    await readNativeAppIcon();
    expect(plugin.getState).toHaveBeenCalledTimes(2);
  });

  it("is free again after a failed read", async () => {
    plugin.getState.mockRejectedValueOnce(new Error("bridge"));
    await expect(readNativeAppIcon()).resolves.toBeNull();
    await expect(readNativeAppIcon()).resolves.toEqual({ supported: true, current: "classic" });
  });

  it.each([
    [{ supported: true, current: "christmas" as const }, true],
    [{ supported: true, current: "classic" as const }, false],
    [{ supported: true, current: "unknown" as const }, false],
    [{ supported: false, current: "christmas" as const }, false],
    [null, false],
  ])("isSeasonalIcon(%j) is %s (only a recognised seasonal icon counts)", (state, expected) => {
    expect(isSeasonalIcon(state)).toBe(expected);
  });
});
