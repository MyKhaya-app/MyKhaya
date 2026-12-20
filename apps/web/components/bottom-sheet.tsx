"use client";

import { useEffect, useLayoutEffect, useRef } from "react";
import { X } from "lucide-react";
import { isNativeShell } from "./native-runtime";
import { registerDismissible } from "./dismissal-stack";
import { KEYBOARD_THRESHOLD } from "./use-native-keyboard";

/**
 * While the software keyboard shrinks the visual viewport, pin the backdrop
 * to the visual viewport so the sheet (and its footer) sits above the
 * keyboard instead of behind it. dvh does not shrink for the iOS keyboard,
 * and WKWebView does not resize the layout viewport for it either. At rest,
 * or while pinch-zoomed, nothing is set and the ordinary inset: 0 backdrop
 * applies unchanged.
 */
export function syncSheetToVisualViewport(backdrop: HTMLElement, viewport: VisualViewport | null | undefined) {
  const reduced = viewport
    && Math.abs(viewport.scale - 1) < 0.01
    && window.innerHeight - viewport.height > KEYBOARD_THRESHOLD;
  if (reduced) {
    backdrop.style.setProperty("--sheet-viewport-height", `${viewport.height}px`);
    backdrop.style.setProperty("--sheet-viewport-top", `${viewport.offsetTop}px`);
    backdrop.classList.add("sheet-follows-visual-viewport");
  } else {
    backdrop.style.removeProperty("--sheet-viewport-height");
    backdrop.style.removeProperty("--sheet-viewport-top");
    backdrop.classList.remove("sheet-follows-visual-viewport");
  }
}

/**
 * How wide a sheet may become (docs/design/responsive-forms.md): a short
 * question, menu or choice; an ordinary form or list; or a long form whose
 * fields share rows. Chosen by what the sheet holds, never by device. A phone,
 * in either orientation, looks the same with any of them.
 */
export type SheetSize = "compact" | "standard" | "wide";

export function BottomSheet({
  title,
  onDismiss,
  children,
  fullHeight = false,
  size,
  headerAction,
  showCloseButton = true,
  footer,
}: {
  title: string;
  onDismiss: () => void;
  children: React.ReactNode;
  /** The whole height there is. `"phone"` does so on a phone only: elsewhere the
   *  sheet is as tall as its content, for a form that is short once it is wide. */
  fullHeight?: boolean | "phone";
  /** Required, so that no sheet is added without choosing. `null` is only for a
   *  sheet that places itself: the notifications tray, attached to its bell. */
  size: SheetSize | null;
  /** An optional action rendered between the title and the close button —
   *  e.g. the "Edit" action on a read-only event detail sheet. Kept generic
   *  (not calendar-specific) so any sheet can use it. */
  headerAction?: React.ReactNode;
  /** Some focused flows provide their own footer close action. */
  showCloseButton?: boolean;
  /** Actions rendered outside the scrollable body, attached to the sheet footer. */
  footer?: React.ReactNode;
}) {
  const backdrop = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const restoreFocus = useRef<HTMLElement | null>(null);
  const dismiss = useRef(onDismiss);

  useEffect(() => {
    dismiss.current = onDismiss;
  }, [onDismiss]);

  useEffect(() => {
    const element = backdrop.current;
    const viewport = window.visualViewport;
    if (!element || !viewport) return;
    const sync = () => syncSheetToVisualViewport(element, viewport);
    sync();
    viewport.addEventListener("resize", sync);
    viewport.addEventListener("scroll", sync);
    return () => {
      viewport.removeEventListener("resize", sync);
      viewport.removeEventListener("scroll", sync);
    };
  }, []);

  useLayoutEffect(() => {
    restoreFocus.current = document.activeElement as HTMLElement | null;
    const element = dialog.current;
    const scrollY = window.scrollY;
    const initialFocus = element?.querySelector<HTMLElement>(".bottom-sheet-close");
    const hadSheetOpenClass = document.body.classList.contains("sheet-open");
    // Focus the sheet control, never a form field. iOS Safari zooms when it
    // programmatically focuses a small input as a sheet opens.
    (initialFocus ?? element)?.focus();
    // Browser/PWA: the document itself is what scrolls, so the classic
    // iOS Safari body-lock trick applies to document.body. Inside the
    // native shell, body/html never scroll at all (see the native-shell
    // viewport rules in styles.css) — the thing that actually needs
    // locking there is the one scrollable content region instead, or a
    // long Settings/Lists page would keep scrolling underneath the sheet.
    const nativeScrollRegion = isNativeShell()
      ? document.querySelector<HTMLElement>(".app-content-scroll-region")
      : null;
    const previousNativeOverflow = nativeScrollRegion?.style.overflow ?? "";
    const previousBodyStyles = {
      position: document.body.style.position,
      top: document.body.style.top,
      width: document.body.style.width,
    };
    if (nativeScrollRegion) {
      nativeScrollRegion.style.overflow = "hidden";
    } else {
      document.body.style.position = "fixed";
      document.body.style.top = `-${scrollY}px`;
      document.body.style.width = "100%";
    }
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") dismiss.current();
      if (event.key !== "Tab" || !element) return;
      const focusable = Array.from(
        element.querySelectorAll<HTMLElement>(
          'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      );
      if (!focusable.length) return;
      const first = focusable[0]!;
      const last = focusable.at(-1)!;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", keydown);
    document.body.classList.add("sheet-open");
    // Registers this sheet as the thing an Android hardware/gesture Back
    // press should close, instead of navigating away or exiting the app —
    // see native-back-button.ts and dismissal-stack.ts. `dismiss.current()`
    // rather than `onDismiss` directly so a parent re-render that passes a
    // new callback identity is still honoured without re-registering.
    const unregisterDismissible = registerDismissible(() => dismiss.current());
    return () => {
      unregisterDismissible();
      // Blur a still-focused field (e.g. Save tapped straight from a text
      // input, keyboard still open) *before* React removes this sheet's DOM
      // — this cleanup is a layout effect specifically so it runs
      // synchronously while `element` and its focused descendant are still
      // mounted, not after. Letting the browser instead discover the focused
      // node has vanished (implicit unmount-while-focused) races the
      // keyboard-dismiss animation against the focus-restore call below, and
      // on iOS WKWebView that race is what produces the visible
      // zoom/viewport glitch on Save — blurring here first makes keyboard
      // dismissal deterministic and ordered before anything else changes.
      if (element?.contains(document.activeElement)) {
        (document.activeElement as HTMLElement | null)?.blur();
      }
      document.removeEventListener("keydown", keydown);
      if (!hadSheetOpenClass) document.body.classList.remove("sheet-open");
      if (nativeScrollRegion) {
        nativeScrollRegion.style.overflow = previousNativeOverflow;
      } else {
        document.body.style.position = previousBodyStyles.position;
        document.body.style.top = previousBodyStyles.top;
        document.body.style.width = previousBodyStyles.width;
        window.scrollTo(0, scrollY);
      }
      // preventScroll: restoring focus must not itself scroll/jump the page
      // — the calendar's scroll position is exactly what must stay stable.
      restoreFocus.current?.focus({ preventScroll: true });
    };
  }, []);

  return (
    <div
      className="sheet-backdrop"
      ref={backdrop}
      // Dismiss from a genuine backdrop interaction only.  Using click here
      // is intentional: on iOS a state change caused by a button's click can
      // replace the sheet contents before the synthetic mouse sequence has
      // finished.  A mousedown handler can then observe the backdrop as the
      // target and dismiss a sheet whose control was just pressed.  Click
      // target identity preserves backdrop dismissal while making internal
      // view/edit transitions inert to the dismiss path.
      onClick={(event) =>
        event.target === event.currentTarget && onDismiss()
      }
    >
      <div
        className={`bottom-sheet${fullHeight ? " full-height" : ""}${fullHeight === "phone" ? " full-height-phone" : ""}${footer ? " has-footer" : ""}`}
        data-size={size ?? undefined}
        role="dialog"
        aria-modal="true"
        // Its own title, not a shared id: two sheets can be open at once.
        aria-label={title}
        tabIndex={-1}
        ref={dialog}
        onPointerDown={(event) => event.stopPropagation()}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="sheet-handle" aria-hidden="true" />
        <header>
          <h2 id="sheet-title">{title}</h2>
          <div className="sheet-header-actions">
            {headerAction}
            {showCloseButton && (
              <button
                className="icon-button secondary bottom-sheet-close"
                type="button"
                onClick={onDismiss}
                aria-label="Close dialog"
              >
                <X size={18} aria-hidden="true" />
              </button>
            )}
          </div>
        </header>
        <div className="sheet-content">{children}</div>
        {footer ? <div className="sheet-footer">{footer}</div> : null}
      </div>
    </div>
  );
}
