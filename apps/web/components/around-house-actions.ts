"use client";

import {
  CalendarPlus,
  Car,
  ClipboardList,
  Gift,
  ListChecks,
  UserPlus,
  UtensilsCrossed,
  WalletCards,
  type LucideIcon,
} from "lucide-react";
import type { Home } from "@mykhaya/shared-types";
import { canAddMember } from "./member-entitlement-logic";
import { featureEnabled, useHomeAccess, type HomeAccess } from "./home-access";
import { useActiveHome } from "./use-active-home";

/**
 * One Around the house shortcut. The single definition behind every surface
 * that presents these shortcuts in the browser shell: the Around the house
 * dock (760-1279px) and the left rail's Around the house group plus the
 * header Add menu (1280px and wider). Each surface renders this list; none
 * holds its own entitlement, permission or destination rules.
 *
 * `kind` says where the desktop layer presents it: a `destination` is a page
 * (the rail), a `create` action starts something new (the header Add menu).
 */
export interface AroundHouseAction {
  id: "calendar" | "invite" | "nudges" | "meals" | "lists" | "wishlists" | "driveway" | "budget";
  kind: "destination" | "create";
  href: string;
  label: string;
  Icon: LucideIcon;
  /** Released but not in this Home's plan: shown with a lock, and the page
   *  explains the upgrade. */
  locked: boolean;
}

/** The shortcuts this Home may see, in the dock's order. Pure, so the rules
 *  can be tested without rendering a surface. */
export function aroundHouseActionsFor(access: HomeAccess, home: Pick<Home, "capabilities">): AroundHouseAction[] {
  const { billing, features: matrix } = access;
  const canInviteFamily = home.capabilities.includes("members.invite");
  const actions: (AroundHouseAction | false)[] = [
    featureEnabled(matrix, "calendar") && {
      id: "calendar", kind: "create", href: "/calendar", label: "Add event", Icon: CalendarPlus, locked: false,
    },
    canAddMember(billing.member_usage) && canInviteFamily && {
      id: "invite", kind: "create", href: "/settings/members", label: "Invite family", Icon: UserPlus, locked: false,
    },
    featureEnabled(matrix, "nudges") && {
      id: "nudges", kind: "destination", href: "/settings/routines-reminders", label: "Nudges", Icon: ClipboardList, locked: !billing.nudges_enabled,
    },
    featureEnabled(matrix, "meals") && {
      id: "meals", kind: "destination", href: "/meal-plans", label: "Meal plans", Icon: UtensilsCrossed, locked: !billing.meals_enabled,
    },
    featureEnabled(matrix, "shopping") && {
      id: "lists", kind: "destination", href: "/lists", label: "Lists", Icon: ListChecks, locked: !billing.lists_enabled,
    },
    featureEnabled(matrix, "wish_lists") && {
      id: "wishlists", kind: "destination", href: "/wish-lists", label: "Wishlists", Icon: Gift, locked: !billing.wishlists_enabled,
    },
    billing.driveway_enabled && {
      id: "driveway", kind: "destination", href: "/driveway", label: "Driveway", Icon: Car, locked: false,
    },
    billing.budget_enabled && {
      id: "budget", kind: "destination", href: "/budget", label: "Budget", Icon: WalletCards, locked: false,
    },
  ];
  return actions.filter((action): action is AroundHouseAction => Boolean(action));
}

/** The current Home's shortcuts, or null while its Home or access state is
 *  unresolved or failed: no surface ever shows dead shortcuts while loading. */
export function useAroundHouseActions(): AroundHouseAction[] | null {
  const { activeHome } = useActiveHome();
  const { access } = useHomeAccess();
  if (!activeHome || access.state !== "ready") return null;
  return aroundHouseActionsFor(access.value, activeHome);
}
