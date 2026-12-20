"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { MealPlanEntry, MealSlot, Member } from "@mykhaya/shared-types";
import { api } from "@mykhaya/api-client";
import { ChevronRight, Plus, Utensils } from "lucide-react";
import { AvatarStack } from "./avatar";

// The Home screen's "smallest clean integration" for Meal Plans (see
// docs/architecture/meal-plans.md) — deliberately a small, self-contained
// component that owns its own data, rather than threading more state
// through the already-large Home page. Renders nothing at all for a Home
// without the Meal Plans entitlement/feature, exactly like the rest of
// Home already does for calendar-gated content.
//
// Shows every meal-plan entry for today (not just Dinner) — a household may
// have Breakfast, Lunch and/or Dinner planned for the same day, and the
// card should reflect all of them, in that order.

const SLOT_ORDER: { key: MealSlot; label: string }[] = [
  { key: "breakfast", label: "Breakfast" },
  { key: "lunch", label: "Lunch" },
  { key: "dinner", label: "Dinner" },
];

// Mirrors meal-plans/page.tsx's isoToday()/entryTitle() — a plain
// wall-clock calendar date (the browser's local date, never UTC or the
// server's timezone) and the same meal_name/quick_meal_name fallback used
// throughout Meal Plans, so "today" and a meal's display name always agree
// with what the Meal Plans page itself would show.
function todayIso(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function entryTitle(entry: MealPlanEntry): string {
  return entry.meal_name ?? entry.quick_meal_name ?? "Meal";
}

export function MealPlansTodayCard({
  homeId,
  members = [],
  desktopLayer = false,
  released = false,
}: {
  homeId: string;
  members?: Member[];
  /** Browser, 1280px and wider: also render the "Today's meals" section
   *  (every slot, with its empty and error states) from this same request.
   *  The card above is hidden there by CSS; elsewhere it is unchanged. */
  desktopLayer?: boolean;
  /** Meal Plans is released for this Home (the feature matrix). The desktop
   *  section shows only when released and in the plan. */
  released?: boolean;
}) {
  const [enabled, setEnabled] = useState(false);
  const [todayEntries, setTodayEntries] = useState<MealPlanEntry[]>([]);
  const [checked, setChecked] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    api
      .billingStatus(homeId)
      .then(async (billing) => {
        setEnabled(billing.meals_enabled);
        if (!billing.meals_enabled) return;
        const day = await api.mealPlanDay(homeId, todayIso()).catch((cause: unknown) => {
          setFailed(true);
          throw cause;
        });
        setTodayEntries(day.entries);
      })
      .catch(() => setEnabled(false))
      .finally(() => setChecked(true));
  }, [homeId]);

  const desktop = desktopLayer && released && checked && (enabled || failed) ? (
    <DesktopTodaysMeals entries={todayEntries} failed={failed} members={members} />
  ) : null;

  if (!checked || !enabled || todayEntries.length === 0) return desktop;

  const mealsBySlot = SLOT_ORDER.map((slot) => ({
    slot,
    entry: todayEntries.find((entry) => entry.meal_slot === slot.key),
  })).filter((row): row is { slot: (typeof SLOT_ORDER)[number]; entry: MealPlanEntry } =>
    Boolean(row.entry),
  );

  return (
    <>
    <section className="card home-section home-summary-card home-meals-card">
      <div className="section-heading">
        <img className="home-card-image" src="/images/home-meals.svg" alt="" aria-hidden="true" />
        <h2>Meals</h2>
        <Link className="tertiary home-card-action" href="/meal-plans">
          View meal plan
          <ChevronRight size={20} aria-hidden="true" />
        </Link>
      </div>
      <div className="meal-today-list">
        {mealsBySlot.map(({ slot, entry }) => (
          <div className={`meal-today-summary meal-today-${slot.key}`} key={slot.key}>
            <div className="meal-today-copy">
              <span>{slot.label}</span>
              <strong>{entryTitle(entry)}</strong>
              <small><Utensils size={16} aria-hidden="true" /> {entry.member_ids.length} eating</small>
            </div>
            <AvatarStack people={members.filter((member) => entry.member_ids.includes(member.user_id))} size="sm" />
          </div>
        ))}
      </div>
    </section>
    {desktop}
    </>
  );
}

const SLOT_IMAGES: Record<MealSlot, string> = {
  breakfast: "/images/meal-plans-breakfast.png",
  lunch: "/images/meal-plans-lunch.png",
  dinner: "/images/meal-plans-dinner.png",
};

/** Home's "Today's meals" in the desktop layer: every slot, planned or not. */
function DesktopTodaysMeals({ entries, failed, members }: { entries: MealPlanEntry[]; failed: boolean; members: Member[] }) {
  return (
    <section className="card home-section home-summary-card home-meals-desk" aria-labelledby="home-meals-desk-title">
      <div className="section-heading">
        <img className="home-card-image" src="/images/home-meals.svg" alt="" aria-hidden="true" />
        <h2 id="home-meals-desk-title">Today&apos;s meals</h2>
        <Link className="tertiary home-card-action" href="/meal-plans">
          Meal plans
          <ChevronRight size={20} aria-hidden="true" />
        </Link>
      </div>
      {failed ? (
        <p className="empty-mini">Today&apos;s meals could not be loaded. They are all in Meal plans.</p>
      ) : (
        <ul className="home-meal-slots">
          {SLOT_ORDER.map((slot) => {
            const entry = entries.find((candidate) => candidate.meal_slot === slot.key);
            const eating = entry ? members.filter((member) => entry.member_ids.includes(member.user_id)) : [];
            return (
              <li key={slot.key} className="home-meal-slot">
                <img src={SLOT_IMAGES[slot.key]} alt="" aria-hidden="true" />
                <span className="home-meal-slot-copy">
                  <strong>{slot.label}</strong>
                  <small>{entry ? entryTitle(entry) : "Nothing planned yet"}</small>
                </span>
                {entry ? (
                  eating.length > 0 && <AvatarStack people={eating} size="sm" />
                ) : (
                  <Link
                    className="secondary home-meal-slot-add"
                    href={`/meal-plans?create=meal&slot=${slot.key}&date=${todayIso()}`}
                    aria-label={`Add ${slot.label.toLowerCase()} for today`}
                  >
                    <Plus size={16} aria-hidden="true" />
                    Add
                  </Link>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
