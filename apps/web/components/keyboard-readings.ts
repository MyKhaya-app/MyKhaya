import { shortCommit, webBuild } from "./app-version";
import { isNativeShell } from "./native-runtime";

/**
 * On-screen measurements of the keyboard, viewport, text and Calendar location
 * panel, and of the text in any open form sheet, for checking a physical
 * device with a screenshot (docs/architecture/location-services.md §21.19 and
 * §21.22, docs/design/responsive-forms.md).
 *
 * Development builds only: `webBuild()` is null in a stable build, so there it
 * can be neither switched on nor shown. Off until switched on in About.
 * Sizes and positions only: never typed text, results or anything personal.
 * Nothing is stored or sent. It only reads the app's own text styles, except
 * while the person has switched on "Compare text" in an open form
 * (startComparison), which ends with that form.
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
function startEnlargementSamples(parent: HTMLElement = document.body) {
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
  parent.append(holder);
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

function enlargement(near: number | null, page: number | null, where = "panel"): string {
  if (near === null || page === null) return "cannot tell here";
  const seen = Math.max(near, page) >= ENLARGED ? "web view seems to enlarge text" : "no enlargement seen";
  return `${where} x${near.toFixed(2)} page x${page.toFixed(2)}\n${seen}`;
}

function readout(name: "keyboardReadings" | "formReadings"): HTMLPreElement {
  const text = document.createElement("pre");
  text.dataset[name] = "";
  text.setAttribute("aria-hidden", "true");
  text.style.cssText =
    "position:fixed;z-index:2147483647;margin:0;padding:4px 6px;background:rgb(0 0 0 / 92%);color:#fff;font:10px/1.3 monospace;pointer-events:none;white-space:pre";
  text.style.setProperty("-webkit-text-size-adjust", "none");
  return text;
}

/** The build, screen and scaling lines both readouts start with. */
function screenLines(): string[] {
  const viewport = window.visualViewport;
  return [
    `web ${shortCommit(webBuild()?.commit ?? "")} ${isNativeShell() ? "app" : "browser"} coarse ${window.matchMedia?.("(pointer: coarse)").matches}`,
    `layout ${window.innerWidth}x${window.innerHeight} screen ${window.screen.width}x${window.screen.height}`,
    `visual ${Math.round(viewport?.height ?? window.innerHeight)} top ${Math.round(viewport?.offsetTop ?? 0)} scale ${viewport?.scale.toFixed(2)} page ${Math.round(window.scrollY)}`,
  ];
}

function pixelLine(): string {
  return `pixel ratio ${window.devicePixelRatio} root ${getComputedStyle(document.documentElement).fontSize}`;
}

/** The text adjustment a sheet really has: "auto" lets the web view enlarge. */
function adjustLine(sheet: HTMLElement | null): string {
  const value = sheet && getComputedStyle(sheet).getPropertyValue("-webkit-text-size-adjust");
  return `text adjust ${value || "cannot tell here"}`;
}

const ADJUST = ["-webkit-text-size-adjust", "text-size-adjust"];

/**
 * "Compare text": draws one open sheet, and everything inside it, at the sizes
 * the app asked for (`text-size-adjust: 100%`) instead of letting the web view
 * enlarge them. Off whenever a form opens. It only sets a style on the sheet,
 * so the form keeps its values, focus and scrolling, and nothing is remembered.
 */
function startComparison(sheet: HTMLElement) {
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.compareText = "";
  button.style.cssText =
    "position:fixed;z-index:2147483647;margin:0;min-height:44px;width:132px;padding:0 8px;border:2px solid #fff;border-radius:8px;background:#000;color:#fff;font:700 12px/1.2 monospace";
  button.style.setProperty("-webkit-text-size-adjust", "none");
  const show = (on: boolean) => {
    for (const name of ADJUST) {
      if (on) sheet.style.setProperty(name, "100%");
      else sheet.style.removeProperty(name);
    }
    button.setAttribute("aria-pressed", String(on));
    button.textContent = `Compare text: ${on ? "100%" : "off"}`;
  };
  show(false);
  // The field being typed in keeps its focus, and so its keyboard.
  button.addEventListener("pointerdown", (event) => event.preventDefault());
  button.addEventListener("mousedown", (event) => event.preventDefault());
  button.addEventListener("click", () => {
    show(button.getAttribute("aria-pressed") !== "true");
    // Text sizes have changed the room there is, as a rotation would: the
    // suggestions are placed again and both readouts are measured again.
    requestAnimationFrame(() => window.dispatchEvent(new Event("resize")));
  });
  document.body.append(button);
  return {
    button,
    stop() {
      show(false);
      button.remove();
    },
  };
}

type Parts = { input: HTMLElement; panel: HTMLElement; body: HTMLElement | null; sheet: HTMLElement | null };

export function startKeyboardReadings({ input, panel, body, sheet }: Parts) {
  if (!keyboardReadingsOn()) return null;
  const started = performance.now();
  const reports: string[] = [];
  const viewport = window.visualViewport;

  const text = readout("keyboardReadings");
  text.style.left = "calc(4px + var(--safe-left, 0px))";
  // Where the page believes the visible area ends.
  const line = document.createElement("div");
  line.setAttribute("aria-hidden", "true");
  line.style.cssText =
    "position:fixed;left:0;right:0;z-index:2147483647;border-top:2px dashed red;pointer-events:none";
  document.body.append(text, line);
  // In the sheet, so that they follow "Compare text" as the suggestions do.
  const samples = startEnlargementSamples(sheet ?? undefined);
  const onPage = startEnlargementSamples();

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
      ...screenLines(),
      `body ${span(body)} scroll ${Math.round(body?.scrollTop ?? 0)} footer ${span(sheet?.querySelector(".sheet-footer"))}`,
      `input ${span(input)} panel ${span(panel)} ${panel.dataset.placement} max ${panel.style.maxHeight}`,
      pixelLine(),
      adjustLine(sheet),
      `label ${textSizes(label)}`,
      `field ${textSizes(input)}`,
      `name ${textSizes(option?.querySelector("strong"))}`,
      `detail ${textSizes(option?.querySelector("span"))}`,
      ...reports,
      "INFERRED from a hidden sample",
      enlargement(samples.ratio(panel.offsetWidth), onPage.ratio(window.innerWidth)),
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
      onPage.remove();
      text.remove();
      line.remove();
    },
  };
}

let pen: CanvasRenderingContext2D | null | undefined;

/**
 * How wide an element's own text is drawn, over how wide its computed font
 * should draw it. A canvas is not subject to text autosizing, so this shows
 * enlargement of the real text rather than of a sample. Some engines report the
 * enlarged size as the computed one (Chromium does). This then stays at 1 and
 * `css` is larger than the stylesheet's size instead, so read both. Null where
 * the text is wrapped or cannot be measured. The text goes no further than here.
 */
function drawnOverExpected(element: Element): number | null {
  const node = [...element.childNodes].find((child) => child.nodeType === Node.TEXT_NODE && child.textContent?.trim());
  if (!node) return null;
  const range = document.createRange();
  range.selectNodeContents(node);
  const lines = range.getClientRects?.();
  if (lines?.length !== 1) return null;
  pen ??= document.createElement("canvas").getContext("2d");
  if (!pen) return null;
  const style = getComputedStyle(element);
  pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  const expected = pen.measureText((node.textContent ?? "").trim().replace(/\s+/g, " ")).width;
  return expected ? lines[0]!.width / expected : null;
}

/** One line for an element: its width, text sizes and drawn/expected ratio. */
function formLine(name: string, element: Element | null | undefined): string | null {
  if (!element) return null;
  const box = element.getBoundingClientRect();
  const line = `${name.padEnd(8)}w${Math.round(box.width)} ${textSizes(element)}`;
  if (element.matches("input, select, textarea")) {
    // The height its text takes up, which grows with the text unless the
    // control has a fixed height.
    const style = getComputedStyle(element);
    const inner = element.clientHeight - Number.parseFloat(style.paddingTop) - Number.parseFloat(style.paddingBottom);
    return `${line} inner ${inner.toFixed(1)}`;
  }
  const ratio = drawnOverExpected(element);
  return `${line} x${ratio === null ? "-" : ratio.toFixed(2)}`;
}

/** Puts the button where it hides no reading: under a readout, or else to its
 *  left or right. With no such place, at the bottom right of what can be seen. */
function placeBeside(button: HTMLElement, readouts: (Element | null)[]) {
  const taken = readouts.flatMap((readout) => (readout ? [readout.getBoundingClientRect()] : []));
  const viewport = window.visualViewport;
  const top = viewport?.offsetTop ?? 0;
  const bottom = top + (viewport?.height ?? window.innerHeight);
  const { offsetWidth: width, offsetHeight: height } = button;
  const free = taken
    .flatMap((box) => [
      { left: box.right - width, top: box.bottom + 4 },
      { left: box.left - width - 4, top: box.top },
      { left: box.right + 4, top: box.top },
    ])
    .find((spot) =>
      spot.left >= 0 && spot.left + width <= window.innerWidth && spot.top >= top && spot.top + height <= bottom
      && taken.every((box) =>
        spot.left >= box.right || spot.left + width <= box.left || spot.top >= box.bottom || spot.top + height <= box.top));
  const spot = free ?? { left: window.innerWidth - width - 4, top: bottom - height - 4 };
  button.style.left = `${spot.left}px`;
  button.style.top = `${spot.top}px`;
}

const fields = (...types: string[]) => types.map((type) => `.form-field input[type="${type}"]`).join(", ");

/** The widest and narrowest labels: web views that enlarge text do so by width. */
function labelRange(sheet: HTMLElement): [Element | undefined, Element | undefined] {
  const labels = [...sheet.querySelectorAll(".form-field-label")]
    .map((label) => ({ label, width: label.getBoundingClientRect().width }))
    .filter(({ width }) => width > 0)
    .sort((a, b) => b.width - a.width);
  const widest = labels[0];
  const narrowest = labels.at(-1);
  return [widest?.label, widest && narrowest && narrowest.width < widest.width - 1 ? narrowest.label : undefined];
}

/**
 * Text and layout sizes of the form in an open sheet, whether or not the
 * keyboard or the location suggestions are open. Nothing is shown while the
 * sheet holds no form (an event's details, before Edit).
 */
export function startFormReadings(sheet: HTMLElement) {
  if (!keyboardReadingsOn()) return null;
  const text = readout("formReadings");
  document.body.append(text);
  const comparison = startComparison(sheet);
  const inSheet = startEnlargementSamples(sheet);
  const onPage = startEnlargementSamples();
  const viewport = window.visualViewport;
  const size = (element: Element | null) => {
    const box = element?.getBoundingClientRect();
    return box ? `${Math.round(box.width)}x${Math.round(box.height)}` : "none";
  };

  const update = () => {
    const form = sheet.querySelector<HTMLElement>(".form-layout");
    text.hidden = !form;
    comparison.button.hidden = !form;
    if (!form) return;
    const first = (selector: string) => sheet.querySelector(selector);
    const body = first(".sheet-content");
    const location = document.querySelector("[data-keyboard-readings]");
    const states = [...(document.querySelector(".app-shell")?.classList ?? [])]
      .filter((name) => /^native-(wide|compact|right|status|keyboard)/.test(name))
      .map((name) => name.replace("native-", ""));
    const [wide, narrow] = labelRange(sheet);
    text.textContent = [
      "MEASURED form",
      // The location readings already show these.
      ...(location ? [] : [...screenLines(), pixelLine()]),
      `shell ${states.join(" ") || "none"}`,
      adjustLine(sheet),
      `sheet ${size(sheet)} body ${size(body)} form ${size(form)}`,
      formLine("title", first("#sheet-title")),
      formLine("section", first(".form-section-title")),
      formLine("label", wide),
      formLine("label", narrow),
      formLine("text", first(`.form-field input:not([type]), ${fields("text", "number", "url", "email")}`)),
      formLine("date", first(fields("date", "time", "month"))),
      formLine("select", first(".form-field select")),
      formLine("member", first(".member-row-name")),
      first(".member-row") ? `row     ${size(first(".member-row"))}` : null,
      formLine("button", first(".sheet-footer button") ?? first(".form-layout button")),
      "INFERRED from hidden samples",
      enlargement(inSheet.ratio(body?.clientWidth ?? sheet.clientWidth), onPage.ratio(window.innerWidth), "sheet"),
    ].filter((line) => line !== null).join("\n");
    // On the right, so that a wide form's title and labels stay in view. Where
    // the location readings leave no room beside them, underneath.
    const other = location?.getBoundingClientRect();
    const top = (viewport?.offsetTop ?? 0) + 4;
    text.style.right = "calc(4px + var(--safe-right, 0px))";
    text.style.top = `calc(${top}px + var(--safe-top, 0px))`;
    if (other && text.getBoundingClientRect().left < other.right) text.style.top = `${other.bottom + 4}px`;
    placeBeside(comparison.button, [text, location]);
  };

  // Once per frame at most, after the sheet has laid itself out.
  let frame = 0;
  const schedule = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(update);
  };
  viewport?.addEventListener("resize", schedule);
  viewport?.addEventListener("scroll", schedule);
  window.addEventListener("resize", schedule);
  sheet.addEventListener("toggle", schedule, true);
  // The form's own changes, and the location readings coming and going.
  const changes = new MutationObserver(schedule);
  changes.observe(sheet, { childList: true, subtree: true });
  changes.observe(document.body, { childList: true });
  schedule();
  return () => {
    cancelAnimationFrame(frame);
    viewport?.removeEventListener("resize", schedule);
    viewport?.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", schedule);
    sheet.removeEventListener("toggle", schedule, true);
    changes.disconnect();
    inSheet.remove();
    onPage.remove();
    comparison.stop();
    text.remove();
  };
}
