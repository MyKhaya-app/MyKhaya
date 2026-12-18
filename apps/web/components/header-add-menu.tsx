"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { CalendarPlus, ClipboardCheck, Clock, Lock, Plus, Repeat, UserPlus, UtensilsCrossed, type LucideIcon } from "lucide-react";
import type { Home } from "@mykhaya/shared-types";
import type { AroundHouseAction } from "./around-house-actions";

export interface HeaderAddItem {
  id: "event" | "reminder" | "routine" | "todo" | "meal" | "invite";
  label: string;
  href: string;
  Icon: LucideIcon;
  locked: boolean;
}

/**
 * The header Add menu's items, derived from the shared Around the house
 * actions (the same release, plan and invitation rules as the dock and the
 * rail) plus the capability each Nudges form already requires. A locked item
 * opens its module page, which explains the plan, without a create intent.
 */
export function headerAddItemsFor(actions: AroundHouseAction[], home: Pick<Home, "capabilities">): HeaderAddItem[] {
  const has = (id: AroundHouseAction["id"]) => actions.find((action) => action.id === id);
  const can = (capability: string) => home.capabilities.includes(capability);
  const create = (action: AroundHouseAction, intent: string) => (action.locked ? action.href : `${action.href}?create=${intent}`);
  const items: (HeaderAddItem | false)[] = [];
  const calendar = has("calendar");
  if (calendar) items.push({ id: "event", label: "Event", href: create(calendar, "event"), Icon: CalendarPlus, locked: false });
  const nudges = has("nudges");
  if (nudges) {
    items.push(
      can("household.manage_reminders") && { id: "reminder", label: "Reminder", href: create(nudges, "reminder"), Icon: Clock, locked: nudges.locked },
      can("household.manage_routines") && { id: "routine", label: "Routine", href: create(nudges, "routine"), Icon: Repeat, locked: nudges.locked },
      can("household.manage_reminders") && { id: "todo", label: "To-do", href: create(nudges, "todo"), Icon: ClipboardCheck, locked: nudges.locked },
    );
  }
  const meals = has("meals");
  if (meals) items.push({ id: "meal", label: "Meal", href: create(meals, "meal"), Icon: UtensilsCrossed, locked: meals.locked });
  const invite = has("invite");
  if (invite) items.push({ id: "invite", label: "Invite family", href: invite.href, Icon: UserPlus, locked: false });
  return items.filter((item): item is HeaderAddItem => Boolean(item));
}

/** The desktop header's "+ Add" button and its menu (1280px and wider). */
export function HeaderAddMenu({ items }: { items: HeaderAddItem[] }) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<CSSProperties | null>(null);
  const [host, setHost] = useState<Element | null>(null);

  function toggle(next: boolean) {
    setHost(buttonRef.current?.closest(".app-shell") ?? null);
    setOpen(next);
  }

  // The header clips its own overflow (its decorations), so the menu is
  // placed in the app shell, fixed under the button, like the account menu.
  useLayoutEffect(() => {
    if (!open) return;
    function place() {
      const rect = buttonRef.current?.getBoundingClientRect();
      if (rect) setPosition({ top: rect.bottom + 8, right: Math.max(window.innerWidth - rect.right, 12) });
    }
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

  const itemElements = () => Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);

  useEffect(() => {
    if (!open) return;
    requestAnimationFrame(() => itemElements()[0]?.focus());
    function onPointerDown(event: MouseEvent) {
      const target = event.target as Node;
      if (menuRef.current?.contains(target) || buttonRef.current?.contains(target)) return;
      setOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    return () => document.removeEventListener("mousedown", onPointerDown);
  }, [open]);

  function close(returnFocus: boolean) {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }

  function onMenuKeyDown(event: ReactKeyboardEvent) {
    const elements = itemElements();
    const index = elements.indexOf(document.activeElement as HTMLElement);
    const move = (next: number) => {
      event.preventDefault();
      elements[(next + elements.length) % elements.length]?.focus();
    };
    if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    } else if (event.key === "ArrowDown") move(index + 1);
    else if (event.key === "ArrowUp") move(index - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(elements.length - 1);
    else if (event.key === "Tab") setOpen(false);
  }

  if (items.length === 0) return null;

  return (
    <div className="header-add">
      <button
        ref={buttonRef}
        type="button"
        className="header-add-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? "header-add-menu" : undefined}
        onClick={() => toggle(!open)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" && !open) {
            event.preventDefault();
            toggle(true);
          }
        }}
      >
        <Plus size={18} aria-hidden="true" />
        Add
      </button>
      {open && host && createPortal(
        <div
          ref={menuRef}
          id="header-add-menu"
          className="header-add-menu"
          role="menu"
          aria-label="Add"
          style={position ?? { visibility: "hidden" }}
          onKeyDown={onMenuKeyDown}
        >
          {items.map(({ id, label, href, Icon, locked }) => (
            <Link key={id} href={href} role="menuitem" tabIndex={-1} className="header-add-item" onClick={() => close(false)}>
              <Icon size={18} aria-hidden="true" />
              <span>{label}</span>
              {locked && (
                <span className="header-add-lock">
                  <Lock size={12} aria-hidden="true" />
                  <span className="sr-only">, not in your plan</span>
                </span>
              )}
            </Link>
          ))}
        </div>,
        host,
      )}
    </div>
  );
}
