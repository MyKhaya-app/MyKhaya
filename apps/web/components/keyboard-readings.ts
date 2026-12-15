import { shortCommit, webBuild } from "./app-version";
import { isNativeShell } from "./native-runtime";

/**
 * On-screen measurements of the keyboard, viewport, text and Calendar location
 * panel, for checking a physical device with a screenshot
 * (docs/architecture/location-services.md §21.19 and §21.22).
 *
 * Development builds only: `webBuild()` is null in a stable build, so there it
 * can be neither switched on nor shown. Off until switched on in About.
 * Sizes and positions only: never typed text, results or anything personal.
 * Nothing is stored or sent. It only reads the app's own text styles.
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

/** Text drawn this much larger than asked is reported as enlarged. */
const ENLARGED = 1.03;

/**
 * Whether the web view enlarges text by itself ("text autosizing"), which the
 * computed styles of the app need not show. The same sample is laid out twice,
 * unseen and outside the app, once as the page is and once with the adjustment
 * refused, and one word is measured in each. It depends on how wide the text
 * runs, so it is done at the panel's width and at the page's.
 */
function startEnlargementSamples() {
  const supported = Boolean(window.CSS?.supports?.("-webkit-text-size-adjust", "none"));
  const holder = document.createElement("div");
  holder.dataset.textSamples = "";
  holder.setAttribute("aria-hidden", "true");
  holder.style.cssText = "position:fixed;left:0;top:0;opacity:0;pointer-events:none;z-index:-1";
  const sample = (adjust: string) => {
    const block = document.createElement("p");
    block.style.cssText = "margin:0;font-size:15px;line-height:1.25";
    if (adjust) block.style.setProperty("-webkit-text-size-adjust", adjust);
    const word = document.createElement("span");
    word.style.whiteSpace = "nowrap";
    word.textContent = "measurement";
    block.append(word, " sample text for comparing sizes".repeat(12));
    holder.append(block);
    return word;
  };
  const asIs = sample("");
  const refused = sample("none");
  document.body.append(holder);
  return {
    /** Drawn size with the page's own setting over the size asked for. */
    ratio(width: number): number | null {
      holder.style.width = `${width}px`;
      const plain = refused.getBoundingClientRect().width;
      return supported && plain ? asIs.getBoundingClientRect().width / plain : null;
    },
    remove: () => holder.remove(),
  };
}

/** The computed text size and line height, the height of the first line as
 *  drawn, and the element's own height. Never the text. */
function textSizes(element: Element | null | undefined): string {
  if (!element) return "none";
  const style = getComputedStyle(element);
  const range = document.createRange();
  range.selectNodeContents(element);
  const line = range.getClientRects?.()[0];
  const size = (value: string) => Number.parseFloat(value).toFixed(1);
  return [
    `css ${size(style.fontSize)}/${style.lineHeight === "normal" ? "normal" : size(style.lineHeight)}`,
    // A field's own text cannot be measured, only its box.
    `drawn ${line && !element.matches("input") ? line.height.toFixed(1) : "-"}`,
    `box ${element.getBoundingClientRect().height.toFixed(1)}`,
  ].join(" ");
}

function enlargement(panel: number | null, page: number | null): string {
  if (panel === null || page === null) return "cannot tell here";
  const seen = Math.max(panel, page) >= ENLARGED ? "web view seems to enlarge text" : "no enlargement seen";
  return `panel x${panel.toFixed(2)} page x${page.toFixed(2)}\n${seen}`;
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
    "position:fixed;left:calc(4px + var(--safe-left, 0px));z-index:2147483647;margin:0;padding:4px 6px;background:rgb(0 0 0 / 92%);color:#fff;font:10px/1.3 monospace;pointer-events:none;white-space:pre";
  text.style.setProperty("-webkit-text-size-adjust", "none");
  // Where the page believes the visible area ends.
  const line = document.createElement("div");
  line.setAttribute("aria-hidden", "true");
  line.style.cssText =
    "position:fixed;left:0;right:0;z-index:2147483647;border-top:2px dashed red;pointer-events:none";
  document.body.append(text, line);
  const samples = startEnlargementSamples();

  const span = (element: Element | null | undefined) => {
    const box = element?.getBoundingClientRect();
    return box ? `${Math.round(box.top)}-${Math.round(box.bottom)}` : "none";
  };
  const update = () => {
    const top = viewport?.offsetTop ?? 0;
    const height = viewport?.height ?? window.innerHeight;
    // Clear of the status bar and the Dynamic Island.
    text.style.top = `calc(${top + 4}px + var(--safe-top, 0px))`;
    line.style.top = `${top + height - 2}px`;
    const option = panel.querySelector("[role=option]:last-child");
    const label = input.id ? sheet?.querySelector(`label[for="${CSS.escape(input.id)}"]`) : null;
    text.textContent = [
      "MEASURED",
      `web ${shortCommit(webBuild()?.commit ?? "")} ${isNativeShell() ? "app" : "browser"} coarse ${window.matchMedia?.("(pointer: coarse)").matches}`,
      `layout ${window.innerWidth}x${window.innerHeight} screen ${window.screen.width}x${window.screen.height}`,
      `visual ${Math.round(height)} top ${Math.round(top)} scale ${viewport?.scale.toFixed(2)} page ${Math.round(window.scrollY)}`,
      `body ${span(body)} scroll ${Math.round(body?.scrollTop ?? 0)} footer ${span(sheet?.querySelector(".sheet-footer"))}`,
      `input ${span(input)} panel ${span(panel)} ${panel.dataset.placement} max ${panel.style.maxHeight}`,
      `pixel ratio ${window.devicePixelRatio} root ${getComputedStyle(document.documentElement).fontSize}`,
      `label ${textSizes(label)}`,
      `field ${textSizes(input)}`,
      `name ${textSizes(option?.querySelector("strong"))}`,
      `detail ${textSizes(option?.querySelector("span"))}`,
      ...reports,
      "INFERRED from a hidden sample",
      enlargement(samples.ratio(panel.offsetWidth), samples.ratio(window.innerWidth)),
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
  // Results arrive without the panel being placed again.
  const results = new MutationObserver(update);
  results.observe(panel, { childList: true, subtree: true });
  return {
    update,
    stop() {
      viewport?.removeEventListener("resize", report);
      viewport?.removeEventListener("scroll", report);
      results.disconnect();
      samples.remove();
      text.remove();
      line.remove();
    },
  };
}
