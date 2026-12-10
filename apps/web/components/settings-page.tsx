"use client";

import Link from "next/link";
import {
  Baby,
  Bell,
  Calendar,
  Car,
  ChevronRight,
  CircleUserRound,
  CreditCard,
  ExternalLink,
  Gift,
  Home,
  HelpCircle,
  ListChecks,
  Lock,
  Palette,
  PiggyBank,
  Puzzle,
  Repeat,
  Shield,
  Scale,
  Tag,
  UtensilsCrossed,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { BillingStatus } from "@mykhaya/shared-types";
import { useAuth } from "./auth-provider";
import { featureEnabled, useHomeAccess } from "./home-access";
import { AppShellContent } from "./app-shell";
import { useThemePresentation } from "./themes/app-theme";
import { useSeasonalIconOnDevice } from "./themes/use-seasonal-icon";
import { useActiveHome } from "./use-active-home";
import { SupportBackLink } from "./support-back-link";

// Who may see a given More row. Mirrors the *page's own* access rule in
// every case — this only ever hides a link a visitor genuinely can't (or
// for household-admin items, structurally shouldn't need to) use; it is
// never the source of truth for authorisation, which the destination page
// (and the backend behind it) still enforces independently.
type MoreGate = "all" | "adult" | "homeAdmin";

type TileTone = "sage" | "cream" | "coral" | "blue" | "lavender" | "yellow";

interface MoreItem {
  name: string;
  detail: string;
  href: string;
  icon: LucideIcon;
  tone: TileTone;
  gate: MoreGate;
  // Optional module-awareness — same featureMatrix/billingStatus source of
  // truth the Home dashboard's quick actions already use (see
  // app/home/page.tsx). When set: the row is hidden entirely if the
  // platform/Home module state resolves it unavailable (never a dead link
  // for something genuinely switched off upstream, matching the quick
  // actions' own `{featureOn && (...)}` pattern) — never disabled-but-
  // visible, since nothing in this codebase currently uses that
  // treatment. When the module IS available but this Home's plan doesn't
  // include it, the row stays visible with the same locked treatment
  // (muted + a small Lock icon) quick actions already use, still a normal
  // link to the destination page's own upgrade experience. Used by every
  // optional Household-tools module (Nudges, Lists, Meal Plans, Wishlists);
  // everything else stays on the coarser `gate: "all"`/`"adult"`/`"homeAdmin"`
  // role gates, unaffected.
  featureKey?: string;
  entitlementKey?: keyof BillingStatus;
  // Which plan this row's entitlementKey requires, for the locked-tile
  // wording ("Included with MyKhaya <plan>"). Only meaningful alongside
  // entitlementKey — a row can only actually be locked once billingStatus
  // positively says so (see `locked()`), so this never invents a message on
  // its own. "Family" for Family-only rows (Nudges/Meal Plans/Wishlists);
  // "Ultimate" for the premium tier (Budget, Driveway).
  requiredPlan?: "Family" | "Ultimate";
  // App Themes only (Seasonal Themes Phase 6, restoration Option A): in an
  // iOS build with the AppIcon plugin, keep this row while the module is off
  // (or its state could not be loaded) if the device still shows a seasonal
  // Home Screen icon, so the page's Classic restoration stays reachable.
  keepForSeasonalIcon?: true;
}

interface MoreGroup {
  label: string;
  items: MoreItem[];
}

const MORE_GROUPS: readonly MoreGroup[] = [
  {
    label: "You",
    items: [
      { name: "Profile", detail: "Your name and account details", href: "/settings/profile", icon: CircleUserRound, tone: "sage", gate: "all" },
      // Personal app themes: shown only while the platform has App Themes
      // switched on (FeatureKey.app_themes in the shared feature matrix). Not
      // plan-locked here: Free can open the page and preview themes.
      { name: "App Themes", detail: "Personalise the look and feel of MyKhaya", href: "/settings/themes", icon: Palette, tone: "lavender", gate: "all", featureKey: "app_themes", keepForSeasonalIcon: true },
      { name: "Security", detail: "Review account and session protection", href: "/settings/security", icon: Shield, tone: "blue", gate: "adult" },
      { name: "Legal & Privacy", detail: "Review notices, terms and your recorded versions", href: "/settings/legal", icon: Scale, tone: "sage", gate: "all" },
      { name: "Notifications", detail: "See what has happened in your home", href: "/me/notifications", icon: Bell, tone: "cream", gate: "all" },
      { name: "Notification settings", detail: "Push, reminders and your daily briefing", href: "/settings/notifications", icon: Bell, tone: "sage", gate: "all" },
      { name: "Calendar settings", detail: "Personal reminders and calendar defaults", href: "/settings/calendar", icon: Calendar, tone: "lavender", gate: "all" },
    ],
  },
  {
    label: "Household tools",
    items: [
      {
        name: "Nudges",
        detail: "Routines, reminders and things to do",
        href: "/settings/routines-reminders",
        icon: Repeat,
        tone: "sage",
        gate: "all",
        featureKey: "nudges",
        entitlementKey: "nudges_enabled",
        requiredPlan: "Family",
      },
      {
        name: "Lists",
        detail: "Shopping, chores and shared household lists",
        href: "/lists",
        icon: ListChecks,
        tone: "cream",
        gate: "all",
        featureKey: "shopping",
        // Lists is entitled on both plans (Free's 2-list cap is enforced
        // inside the Lists experience, not here) — set only so the row
        // still hides correctly when the module itself is off; `locked()`
        // never engages since billingStatus.lists_enabled is always true.
        entitlementKey: "lists_enabled",
      },
      {
        name: "Meal Plans",
        detail: "Plan meals together and save family favourites",
        href: "/meal-plans",
        icon: UtensilsCrossed,
        tone: "coral",
        gate: "all",
        featureKey: "meals",
        entitlementKey: "meals_enabled",
        requiredPlan: "Family",
      },
      {
        name: "Wishlists",
        detail: "Gift ideas for birthdays and Christmas, shared without spoiling the surprise",
        href: "/wish-lists",
        icon: Gift,
        tone: "blue",
        gate: "all",
        featureKey: "wish_lists",
        entitlementKey: "wishlists_enabled",
        requiredPlan: "Family",
      },
      {
        name: "Budget",
        detail: "Plan spending, income and optional partner sharing",
        href: "/budget",
        icon: PiggyBank,
        tone: "sage",
        gate: "adult",
        featureKey: "budget",
        entitlementKey: "budget_enabled",
        requiredPlan: "Ultimate",
      },
      {
        name: "Driveway",
        detail: "Vehicles, renewals, inspections, service history and documents",
        href: "/driveway",
        icon: Car,
        tone: "blue",
        gate: "all",
        featureKey: "driveway",
        entitlementKey: "driveway_enabled",
        requiredPlan: "Ultimate",
      },
    ],
  },
  {
    label: "Home & people",
    items: [
      { name: "Home settings", detail: "Name, details, region and ownership", href: "/settings/home", icon: Home, tone: "sage", gate: "adult" },
      { name: "Members and roles", detail: "Relationships, invitations and access", href: "/settings/members", icon: Users, tone: "cream", gate: "adult" },
      { name: "Child permissions", detail: "Guardians, age bands and privacy", href: "/khaya-control-centre/children", icon: Baby, tone: "coral", gate: "homeAdmin" },
    ],
  },
  {
    label: "Calendar",
    items: [
      { name: "Calendar tags", detail: "Colour and organise your events", href: "/settings/calendar-tags", icon: Tag, tone: "blue", gate: "all" },
      { name: "Home calendars", detail: "Manage shared calendars and permissions", href: "/calendar/calendars", icon: Calendar, tone: "lavender", gate: "all" },
    ],
  },
  {
    label: "Features",
    items: [
      { name: "Module management", detail: "Choose which MyKhaya features are available in this home", href: "/khaya-control-centre/feature-management", icon: Puzzle, tone: "sage", gate: "homeAdmin" },
    ],
  },
  {
    label: "Plan & billing",
    items: [
      { name: "Plan & Billing", detail: "Your Home's plan, and payment status if applicable", href: "/settings/billing", icon: CreditCard, tone: "yellow", gate: "adult" },
    ],
  },
  {
    label: "Support",
    items: [
      { name: "Help & Support", detail: "Knowledge base, support tickets and service status", href: "/help-support", icon: HelpCircle, tone: "yellow", gate: "all" },
      { name: "About MyKhaya", detail: "Version information and useful links", href: "/about", icon: ExternalLink, tone: "sage", gate: "all" },
    ],
  },
];

export function SettingsPage({
  title = "More",
  description,
  hideHeading = false,
  className = "",
  backLink,
  children,
}: {
  title?: string;
  description?: string;
  hideHeading?: boolean;
  className?: string;
  backLink?: { href: string; label: string };
  children?: React.ReactNode;
}) {
  // The More hero's decorative slot (Classic: the original HeroFlower).
  // A theme may also give the hero a decorative background class (First
  // Snow); Classic gives none.
  const { HeroDecoration, greenFieldClass } = useThemePresentation();
  // Every input below is resolved state, never a guess: the signed-in user
  // comes from AuthProvider (already settled before the shell renders), the
  // Home list from ActiveHomeProvider, and plan/feature state from the shared,
  // per-Home cached HomeAccess. A row whose visibility or lock depends on
  // something still unresolved renders as a same-sized skeleton instead of
  // being shown "available" and then corrected.
  const { user } = useAuth();
  const { activeHome, loading: homesLoading } = useActiveHome();
  const { access } = useHomeAccess();
  // One native icon read when More itself opens (never on module pages).
  const seasonalIcon = useSeasonalIconOnDevice(!children);

  function rowState(item: MoreItem): "show" | "pending" | "hidden" {
    if (item.gate !== "all") {
      if (!user) return "pending";
      const isAdult = user.principal_type !== "managed_child";
      if (!isAdult) return "hidden";
      if (item.gate === "homeAdmin") {
        if (homesLoading) return "pending";
        if (activeHome?.relationship !== "home_admin") return "hidden";
      }
    }
    // No featureKey: unaffected by module state.
    if (!item.featureKey) return "show";
    if (access.state === "loading") return "pending";
    // Genuinely unavailable (or the state could not be loaded) — hidden,
    // never a dead link, matching the Home dashboard quick actions.
    if (access.state === "ready" && featureEnabled(access.value.features, item.featureKey)) return "show";
    if (item.keepForSeasonalIcon) {
      // Restoration only: null while the single native read is in flight.
      if (seasonalIcon === null) return "pending";
      if (seasonalIcon) return "show";
    }
    return "hidden";
  }

  function locked(item: MoreItem): boolean {
    if (!item.entitlementKey || access.state !== "ready") return false;
    // A lock is only valid after the current Home's billing response
    // positively says this entitlement is unavailable.
    return access.value.billing[item.entitlementKey] === false;
  }

  return (
    <AppShellContent>
      {!children && (
        <div className={`more-hero${greenFieldClass ? ` ${greenFieldClass}` : ""}`}>
          <div className="more-hero-text">
            <h1>More</h1>
            <p>Everything else for your home</p>
          </div>
          <HeroDecoration />
        </div>
      )}
      <main className={`standard-page${children ? " module-page" : ""}${className ? ` ${className}` : ""}`}>
        {children ? (
          <>
            {backLink && <SupportBackLink href={backLink.href} label={backLink.label} />}
            {!hideHeading && (
              <div className="page-heading">
                <div>
                  <p className="eyebrow">A calm place for the details</p>
                  <h1>{title}</h1>
                  {description && <p className="muted">{description}</p>}
                </div>
              </div>
            )}
            {children}
          </>
        ) : (
          <div className="more-groups">
            {MORE_GROUPS.map((group) => {
              const items = group.items
                .map((item) => ({ item, state: rowState(item) }))
                .filter(({ state }) => state !== "hidden");
              if (items.length === 0) return null;
              return (
                <section className="card more-group" key={group.label}>
                  <p className="more-group-label">{group.label}</p>
                  <div className="more-group-rows">
                    {items.map(({ item, state }) => {
                      if (state === "pending") {
                        return (
                          <div className="more-row more-row-skeleton" key={item.href} aria-hidden="true">
                            <span className="more-icon-tile skeleton-block" />
                            <span className="more-row-text">
                              <span className="skeleton-line skeleton-line-title" />
                              <span className="skeleton-line skeleton-line-detail" />
                            </span>
                            <span />
                          </div>
                        );
                      }
                      const itemLocked = locked(item);
                      return (
                        <Link
                          className={`more-row${itemLocked ? " more-row-locked" : ""}`}
                          href={item.href}
                          key={item.href}
                        >
                          <span className={`more-icon-tile ${item.tone}`} aria-hidden="true">
                            <item.icon size={20} strokeWidth={1.75} />
                          </span>
                          <span className="more-row-text">
                            <h2>
                              {item.name}
                              {itemLocked && (
                                <Lock className="more-row-lock" aria-hidden="true" size={12} />
                              )}
                            </h2>
                            <p>
                              {itemLocked
                                ? `Included with MyKhaya ${item.requiredPlan ?? "Family"}`
                                : item.detail}
                            </p>
                          </span>
                          <span className="more-row-chevron" aria-hidden="true">
                            <ChevronRight size={18} strokeWidth={1.75} />
                          </span>
                        </Link>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </main>
    </AppShellContent>
  );
}
