import { shortCommit, webBuild } from "./app-version";
import { isNativeShell } from "./native-runtime";

/**
 * On-screen measurements of the keyboard, viewport and Calendar location
 * panel, for checking a physical device with a screenshot
 * (docs/architecture/location-services.md §21.19).
 *
 * Development builds only: `webBuild()` is null in a stable build, so there it
 * can be neither switched on nor shown. Off until switched on in About.
 * Sizes and positions only: never typed text, results or anything personal.
 * Nothing is stored or sent.
 */
const STORAGE_KEY = "mykhaya.dev.keyboard-readings";

export function keyboardReadingsOn(): boolean {
  if (!webBuild()) return false;
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setKeyboardReadings(on: boolean) {
  try {
    if (on) window.localStorage.setItem(STORAGE_KEY, "1");
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage is unavailable: the readings simply stay off.
  }
}

type Parts = { input: HTMLElement; panel: HTMLElement; body: HTMLElement | null; sheet: HTMLElement | null };

export function startKeyboardReadings({ input, panel, body, sheet }: Parts) {
  if (!keyboardReadingsOn()) return null;
  const started = performance.now();
  const reports: string[] = [];
  const viewport = window.visualViewport;

  const text = document.createElement("pre");
  text.dataset.keyboardReadings = "";
  text.setAttribute("aria-hidden", "true");
  text.style.cssText =
    "position:fixed;left:4px;z-index:2147483647;margin:0;padding:4px 6px;background:rgb(0 0 0 / 78%);color:#fff;font:10px/1.3 monospace;pointer-events:none;white-space:pre";
  // Where the page believes the visible area ends.
  const line = document.createElement("div");
  line.setAttribute("aria-hidden", "true");
  line.style.cssText =
    "position:fixed;left:0;right:0;z-index:2147483647;border-top:2px dashed red;pointer-events:none";
  document.body.append(text, line);

  const span = (element: Element | null | undefined) => {
    const box = element?.getBoundingClientRect();
    return box ? `${Math.round(box.top)}-${Math.round(box.bottom)}` : "none";
  };
  const update = () => {
    const top = viewport?.offsetTop ?? 0;
    const height = viewport?.height ?? window.innerHeight;
    text.style.top = `${top + 4}px`;
    line.style.top = `${top + height - 2}px`;
    text.textContent = [
      `web ${shortCommit(webBuild()?.commit ?? "")} ${isNativeShell() ? "app" : "browser"} coarse ${window.matchMedia?.("(pointer: coarse)").matches}`,
      `layout ${window.innerWidth}x${window.innerHeight} screen ${window.screen.width}x${window.screen.height}`,
      `visual ${Math.round(height)} top ${Math.round(top)} scale ${viewport?.scale.toFixed(2)} page ${Math.round(window.scrollY)}`,
      `body ${span(body)} scroll ${Math.round(body?.scrollTop ?? 0)} footer ${span(sheet?.querySelector(".sheet-footer"))}`,
      `input ${span(input)} panel ${span(panel)} ${panel.dataset.placement} max ${panel.style.maxHeight}`,
      ...reports,
    ].join("\n");
  };
  const report = (event: Event) => {
    reports.push(
      `+${Math.round(performance.now() - started)}ms ${event.type} ${Math.round(viewport?.height ?? 0)} top ${Math.round(viewport?.offsetTop ?? 0)}`,
    );
    reports.splice(0, reports.length - 6);
    update();
  };
  viewport?.addEventListener("resize", report);
  viewport?.addEventListener("scroll", report);
  return {
    update,
    stop() {
      viewport?.removeEventListener("resize", report);
      viewport?.removeEventListener("scroll", report);
      text.remove();
      line.remove();
    },
  };
}
