"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  CalendarDays,
  ChefHat,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Copy,
  FilePlus2,
  Link2,
  ListPlus,
  MoreVertical,
  Pencil,
  Plus,
  Star,
  Trash2,
  Users,
  UtensilsCrossed,
  X,
} from "lucide-react";
import type {
  AddIngredientsToListResult,
  BillingStatus,
  HouseholdList,
  Meal,
  MealIngredient,
  MealIngredientInput,
  MealPlanEntry,
  MealSlot,
  MealSummary,
  MealType,
  Member,
  RecentMeal,
  RecipeImportDraft,
} from "@mykhaya/shared-types";
import { ApiError, api } from "@mykhaya/api-client";
import { AppShellContent } from "@/components/app-shell";
import { ProtectedImage } from "@/components/protected-image";
import { Avatar, AvatarStack } from "@/components/avatar";
import { BottomSheet } from "@/components/bottom-sheet";
import { FamilyUpsell } from "@/components/family-upsell";
import { FormStatus } from "@/components/form-status";
import { FormField, FormLayout, FormRow, FormSection, FormSheet } from "@/components/form-layout";
import { useFormFieldErrors } from "@/components/form-field-errors";
import { useActiveHome } from "@/components/use-active-home";
import { useConsumerPrimaryAction } from "@/components/consumer-action-dock";
import { isNativeShell } from "@/components/native-runtime";
import { pickAvatarFromGallery } from "@/components/native-avatar-picker";
import { useDaySwipe } from "./use-day-swipe";
import { recentPlannedLabel } from "./recent-label";
import { useCreateIntent } from "@/components/use-create-intent";
import { useWideDesktopShellActive, wideDesktopShellViewport } from "@/components/use-desktop-shell";
import { useOncePerHome, type Loadable } from "@/components/use-once-per-home";

// Meal Plans is a native MyKhaya module, not a bolted-on mini-app — this
// page reuses AppShell, BottomSheet, Avatar/AvatarStack, .card/.button/
// .member-list and the existing FamilyUpsell paid-gate pattern throughout,
// exactly as the other modules (Calendar, Routines) do. See
// docs/architecture/meal-plans.md. "Add ingredients to list" now targets
// mykhaya.routers.lists' HouseholdList — MyKhaya's one shared-list
// primitive, added alongside this iteration rather than a second,
// meal-specific shopping-list implementation.

const SLOTS: {
  key: MealSlot;
  label: string;
  subtitle: string;
  icon: string;
}[] = [
  {
    key: "breakfast",
    label: "Breakfast",
    subtitle: "Start the day well",
    icon: "/images/meal-plans-breakfast.png",
  },
  {
    key: "lunch",
    label: "Lunch",
    subtitle: "Keep everyone fuelled",
    icon: "/images/meal-plans-lunch.png",
  },
  {
    key: "dinner",
    label: "Dinner",
    subtitle: "Good food, great company",
    icon: "/images/meal-plans-dinner.png",
  },
];

const MEAL_TYPES: { key: MealType; label: string }[] = [
  { key: "breakfast", label: "Breakfast" },
  { key: "lunch", label: "Lunch" },
  { key: "dinner", label: "Dinner" },
  { key: "snack", label: "Snack" },
  { key: "dessert", label: "Dessert" },
  { key: "other", label: "Other" },
];

const QUICK_MEAL_PLACEHOLDERS: Record<MealSlot, string> = {
  breakfast: "e.g. Overnight oats, Toast, Cereal",
  lunch: "e.g. Sandwiches, School lunch, Leftovers",
  dinner: "e.g. Lasagne, Takeaway, Leftovers",
};

// Meal dates/times are plain wall-clock values (no timezone conversion —
// see MealPlanEntry.date/time in the backend model) — so date arithmetic
// here is pure calendar-date maths on the "YYYY-MM-DD" string, the same
// UTC-midnight-anchored technique calendar-utils.ts already uses for
// all-day event boundaries, never a real instant/timezone conversion.
function isoToday(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}
function addDays(iso: string, days: number): string {
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
function startOfWeek(iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`);
  const offset = (date.getUTCDay() + 6) % 7; // Monday-anchored, matching Calendar's week view
  return addDays(iso, -offset);
}
function dayHeading(iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`);
  return date.toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
}
function formatTime(value: string | null): string | null {
  if (!value) return null;
  return value.slice(0, 5);
}

function entryTitle(entry: MealPlanEntry): string {
  return entry.meal_name ?? entry.quick_meal_name ?? "Meal";
}

function ingredientLine(
  ingredient: MealIngredient | MealIngredientInput,
): string {
  return [ingredient.quantity, ingredient.unit, ingredient.text]
    .filter(Boolean)
    .join(" ");
}

function recipeSourceName(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

// What PlanFromMealSheet actually needs — satisfied by both the library's
// lightweight MealSummary and a full Meal (from the detail sheet), so
// "Plan this meal" works from either without forcing a shared shape.
type PlannableMeal = Pick<MealSummary, "id" | "name" | "meal_type">;

// A 404 here means the Meal Plans module itself isn't switched on for this
// Home yet (a separate, Platform-Admin-controlled release gate ahead of the
// Family/Free entitlement check this page already handles via
// FamilyUpsell) — a real but different situation from "your request
// failed", so it gets its own calm message rather than surfacing the raw
// backend "Not found" detail as a technical-looking error banner.
function loadErrorMessage(cause: unknown, fallback: string): string {
  if (cause instanceof ApiError && cause.status === 404) {
    return "Meal Plans isn't available for this Home yet. Please check back soon.";
  }
  return cause instanceof ApiError ? cause.message : fallback;
}

function memberNamesFor(memberIds: string[], members: Member[]): string {
  const names = memberIds
    .map((id) => members.find((member) => member.user_id === id)?.display_name)
    .filter((name): name is string => Boolean(name));
  if (names.length === 0) return "";
  if (names.length === members.length && members.length > 0) return "Everyone";
  return names.join(", ");
}

export default function MealPlansPage() {
  const { activeHomeId } = useActiveHome();
  const [billing, setBilling] = useState<BillingStatus | null>(null);
  // The frontend's Family/Free gate (billing.meals_enabled) and the
  // backend's separate Platform-Admin release gate (require_feature) used
  // to disagree silently — a Family Home could see the full interactive
  // planner while every request 404'd underneath it (see
  // docs/architecture/meal-plans.md "Migration-head safety" incident
  // report). Checking the same feature matrix the Home shortcut already
  // uses closes that gap here too, rather than duplicating a second
  // feature-state check.
  const [moduleReleased, setModuleReleased] = useState<boolean | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [tab, setTab] = useState<"plan" | "meals">("plan");
  const [error, setError] = useState("");
  // Family favourites beside the planner, browser 1280px and wider only: the
  // existing saved-meals request (favourites only), made once per visit and
  // Home, and only once the Plan tab's side column is shown with the module
  // on. If it fails, the section is not shown.
  const desktopLayer = useWideDesktopShellActive();
  const favourites = useOncePerHome(
    activeHomeId,
    desktopLayer && tab === "plan" && billing?.meals_enabled === true && moduleReleased === true,
    (homeId) => api.meals(homeId, { favourite: true }).then((result) => result.items),
  );

  useEffect(() => {
    if (!activeHomeId) return;
    api
      .billingStatus(activeHomeId)
      .then(setBilling)
      .catch(() => setBilling(null));
    api
      .members(activeHomeId)
      .then(setMembers)
      .catch(() => setMembers([]));
    api
      .featureMatrix(activeHomeId)
      .then((matrix) =>
        setModuleReleased(
          matrix.features.some((row) => row.feature === "meals" && row.enabled),
        ),
      )
      .catch(() => setModuleReleased(false));
  }, [activeHomeId]);

  if (!activeHomeId || !billing || moduleReleased === null) {
    return (
      <AppShellContent>
        <main className="standard-page module-page">
          <p role="status">Loading Meal Plans…</p>
        </main>
      </AppShellContent>
    );
  }

  if (!billing.meals_enabled) {
    return (
      <AppShellContent>
        <main className="standard-page module-page">
          <div className="page-heading">
            <div>
              <p className="eyebrow">Meal Plans</p>
              <h1>Meal Plans</h1>
            </div>
          </div>
          <FamilyUpsell
            title="Meal Plans"
            description="Plan meals together, save family favourites and turn ingredients into shopping lists. Included with Family."
          />
        </main>
      </AppShellContent>
    );
  }

  if (!moduleReleased) {
    return (
      <AppShellContent>
        <main className="standard-page module-page">
          <div className="page-heading">
            <div>
              <p className="eyebrow">Meal Plans</p>
              <h1>Meal Plans</h1>
            </div>
          </div>
          <p className="empty-mini">
            Meal Plans isn't available for this Home yet. Please check back
            soon.
          </p>
        </main>
      </AppShellContent>
    );
  }

  return (
    <AppShellContent>
      <main className="standard-page module-page meal-plans-page">
        <div className="page-heading meal-plans-hero browser-module-header">
          <div className="meal-plans-hero-text">
            <p className="eyebrow">
              <UtensilsCrossed size={14} aria-hidden="true" /> Meal Plans
            </p>
            <h1>Meal Plans</h1>
            <p className="muted">
              Plan, cook and enjoy mealtimes together.
            </p>
          </div>
          <img
            className="meal-plans-hero-art"
            src="/images/meal-plans-good-food.png"
            alt="Good food, happier days"
            width={640}
            height={387}
          />
        </div>
        <FormStatus error={error} />
        <div
          className="meal-tabs"
          role="tablist"
          aria-label="Meal Plans sections"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === "plan"}
            className={tab === "plan" ? "toggle-active" : "secondary"}
            onClick={() => setTab("plan")}
          >
            Plan
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "meals"}
            className={tab === "meals" ? "toggle-active" : "secondary"}
            onClick={() => setTab("meals")}
          >
            Meals
          </button>
        </div>
        {tab === "plan" ? (
          <PlannerTab
            homeId={activeHomeId}
            members={members}
            onError={setError}
            favourites={favourites}
          />
        ) : (
          <MealsLibraryTab homeId={activeHomeId} onError={setError} />
        )}
      </main>
    </AppShellContent>
  );
}

// ---------------------------------------------------------------------------
// Planner tab: single-day vertical planner (default) + a Week overview.
// ---------------------------------------------------------------------------

const MEAL_CREATE_INTENTS = ["meal"] as const;

function PlannerTab({
  homeId,
  members,
  onError,
  favourites,
}: {
  homeId: string;
  members: Member[];
  onError: (message: string) => void;
  /** The browser desktop layer's Family favourites (idle elsewhere). */
  favourites: Loadable<MealSummary[]>;
}) {
  // The browser's desktop layer (1280px and wider) opens on the week, as a
  // grid of every day and meal; everywhere else Day stays the default. A
  // choice made with the Day/Week toggle is kept across the 1280px line.
  const desktopLayer = useWideDesktopShellActive();
  const viewChosen = useRef(false);
  const [view, setView] = useState<"day" | "week">(() => (wideDesktopShellViewport() ? "week" : "day"));
  useEffect(() => {
    if (!viewChosen.current) setView(wideDesktopShellViewport() ? "week" : "day");
  }, [desktopLayer]);
  function chooseView(next: "day" | "week") {
    viewChosen.current = true;
    setView(next);
  }
  const [mealFilter, setMealFilter] = useState<MealSlot | "all">("all");
  const [focusDate, setFocusDate] = useState(isoToday());
  const [dayEntries, setDayEntries] = useState<MealPlanEntry[]>([]);
  const [weekDays, setWeekDays] = useState<
    { date: string; entries: MealPlanEntry[] }[]
  >([]);
  const [sheet, setSheet] = useState<
    | { mode: "view"; entry: MealPlanEntry }
    | { mode: "edit"; entry: MealPlanEntry }
    | { mode: "create"; date: string; slot: MealSlot }
    | null
  >(null);
  const [copyingWeek, setCopyingWeek] = useState(false);
  const [addingIngredientsFor, setAddingIngredientsFor] = useState<
    string | null
  >(null);
  const [editingMealId, setEditingMealId] = useState<string | null>(null);
  const [planningFavourite, setPlanningFavourite] = useState<PlannableMeal | null>(null);
  // The desktop header's Add menu (?create=meal): the same sheet as Quick
  // add's Add meal. The planner only renders for a Home with Meal plans.
  // ?slot= and ?date= (validated; ignored if not) choose the slot and day,
  // as Home's Today's meals does for each slot.
  useCreateIntent(MEAL_CREATE_INTENTS, sheet === null, (_intent, details) =>
    setSheet({ mode: "create", date: details.date ?? focusDate, slot: details.slot ?? "dinner" }),
  );

  async function loadDay() {
    try {
      const result = await api.mealPlanDay(homeId, focusDate);
      setDayEntries(result.entries);
    } catch (cause) {
      onError(loadErrorMessage(cause, "Could not load your meal plan."));
    }
  }
  async function loadWeek() {
    try {
      const result = await api.mealPlanWeek(homeId, startOfWeek(focusDate));
      setWeekDays(result.days);
    } catch (cause) {
      onError(loadErrorMessage(cause, "Could not load your meal plan."));
    }
  }

  useEffect(() => {
    if (view === "day") void loadDay();
    else void loadWeek();
  }, [homeId, focusDate, view]);

  async function refresh() {
    if (view === "day") await loadDay();
    else await loadWeek();
  }

  async function removeEntry(entry: MealPlanEntry) {
    if (!window.confirm(`Remove ${entryTitle(entry)} from the plan?`)) return;
    try {
      await api.deleteMealPlanEntry(homeId, entry.id);
      setSheet(null);
      await refresh();
    } catch (cause) {
      onError(
        cause instanceof ApiError
          ? cause.message
          : "Could not remove that meal.",
      );
    }
  }

  async function saveAsMeal(entry: MealPlanEntry) {
    try {
      await api.saveMealPlanEntryAsMeal(homeId, entry.id);
      setSheet(null);
      await refresh();
    } catch (cause) {
      onError(
        cause instanceof ApiError
          ? cause.message
          : "Could not save this to your Meals library.",
      );
    }
  }

  const week = useMemo(() => {
    const start = startOfWeek(focusDate);
    return Array.from({ length: 7 }, (_, index) => addDays(start, index));
  }, [focusDate]);

  const daySwipeHandlers = useDaySwipe({
    onSwipeLeft: () => setFocusDate((current) => addDays(current, 1)),
    onSwipeRight: () => setFocusDate((current) => addDays(current, -1)),
    disabled: view !== "day",
  });
  const visibleSlots =
    mealFilter === "all"
      ? SLOTS
      : SLOTS.filter((slot) => slot.key === mealFilter);

  return (
    <section>
      <div className="meal-plans-layout">
        <div className="meal-plans-main">
          <header className="meal-plans-toolbar">
            <div className="meal-plans-date-nav">
              <button
                className="icon-button secondary"
                type="button"
                onClick={() =>
                  setFocusDate(addDays(focusDate, view === "day" ? -1 : -7))
                }
                aria-label={view === "day" ? "Previous day" : "Previous week"}
              >
                <ChevronLeft size={18} aria-hidden="true" />
              </button>
              <strong className="meal-plan-date-pill">
                <CalendarDays size={15} aria-hidden="true" />
                {view === "day"
                  ? dayHeading(focusDate)
                  : `Week of ${dayHeading(week[0]!)}`}
              </strong>
              <button
                className="icon-button secondary"
                type="button"
                onClick={() =>
                  setFocusDate(addDays(focusDate, view === "day" ? 1 : 7))
                }
                aria-label={view === "day" ? "Next day" : "Next week"}
              >
                <ChevronRight size={18} aria-hidden="true" />
              </button>
            </div>
          </header>

          <div className="meal-plans-controls-row">
            <div className="meal-plans-controls-left">
              <label className="meal-filter-control">
                <span className="visually-hidden">Filter meals</span>
                <select
                  aria-label="Filter meals"
                  value={mealFilter}
                  onChange={(event) =>
                    setMealFilter(event.target.value as MealSlot | "all")
                  }
                >
                  <option value="all">All meals</option>
                  {SLOTS.map((slot) => (
                    <option value={slot.key} key={slot.key}>
                      {slot.label}
                    </option>
                  ))}
                </select>
              </label>
              {focusDate !== isoToday() && (
                <button
                  type="button"
                  className="tertiary meal-plans-today-button"
                  onClick={() => setFocusDate(isoToday())}
                >
                  Today
                </button>
              )}
            </div>
            <div
              className="meal-view-toggle meal-plans-view-toggle"
            role="tablist"
            aria-label="Choose view"
          >
            <button
              type="button"
              role="tab"
              aria-selected={view === "day"}
              className={view === "day" ? "toggle-active" : "secondary"}
              onClick={() => chooseView("day")}
            >
              Day
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "week"}
              className={view === "week" ? "toggle-active" : "secondary"}
              onClick={() => chooseView("week")}
            >
              Week
            </button>
          </div>
          </div>

          {view === "day" ? (
        <>
          <h2 className="mealplan-section-title">Today&rsquo;s Plan</h2>
          <div className="meal-day-swipe-surface" {...daySwipeHandlers}>
            <div className="meal-slot-list">
              {visibleSlots.map((slot) => (
                <MealSlotCard
                  key={slot.key}
                  slot={slot}
                  entries={dayEntries.filter((entry) => entry.meal_slot === slot.key)}
                  members={members}
                  onOpenEntry={(entry) => setSheet({ mode: "view", entry })}
                  onAdd={() =>
                    setSheet({
                      mode: "create",
                      date: focusDate,
                      slot: slot.key,
                    })
                  }
                />
              ))}
            </div>
          </div>
        </>
      ) : (
        <>
          <button
            type="button"
            className="tertiary meal-copy-week-button"
            onClick={() => setCopyingWeek(true)}
          >
            <Copy size={14} aria-hidden="true" /> Copy previous week
          </button>
          {desktopLayer ? (
            <MealWeekGrid
              days={weekDays}
              slots={visibleSlots}
              members={members}
              onOpenEntry={(entry) => setSheet({ mode: "view", entry })}
              onAdd={(date, slot) => setSheet({ mode: "create", date, slot })}
            />
          ) : (
          <div className="meal-week-list">
            {weekDays.map((day) => (
              <div className="card meal-week-day" key={day.date}>
                <h2>{dayHeading(day.date)}</h2>
                {visibleSlots.map((slot) => {
                  const entry = day.entries.find(
                    (row) => row.meal_slot === slot.key,
                  );
                  return (
                    <button
                      type="button"
                      className="meal-week-row"
                      key={slot.key}
                      onClick={() =>
                        entry
                          ? setSheet({ mode: "view", entry })
                          : setSheet({
                              mode: "create",
                              date: day.date,
                              slot: slot.key,
                            })
                      }
                    >
                      <span className="meal-week-slot">{slot.label}</span>
                      <span className="meal-week-name">
                        {entry ? (
                          entryTitle(entry)
                        ) : (
                          <span className="quiet-state">+ Add</span>
                        )}
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
          )}
        </>
          )}
        </div>

        <aside className="meal-plans-support" aria-label="Meal planning shortcuts">
          <section className="card meal-plans-support-card meal-plans-quick-add">
            <div className="meal-plans-support-heading">
              <Plus size={19} aria-hidden="true" />
              <h2>Quick add</h2>
            </div>
            <div className="meal-plans-support-actions">
              <button
                type="button"
                className="meal-plans-support-action"
                onClick={() =>
                  setSheet({ mode: "create", date: focusDate, slot: "dinner" })
                }
              >
                <UtensilsCrossed size={20} aria-hidden="true" />
                <span>Add meal</span>
              </button>
              <button
                type="button"
                className="meal-plans-support-action"
                onClick={() => setCopyingWeek(true)}
              >
                <Copy size={20} aria-hidden="true" />
                <span>Copy from week</span>
              </button>
            </div>
          </section>

          <Link href="/lists" className="card meal-plans-support-card meal-plans-link-card">
            <ListPlus size={22} aria-hidden="true" />
            <span className="meal-plans-support-copy">
              <strong>Shopping list</strong>
              <small>Open your household lists</small>
            </span>
            <ChevronRight size={18} aria-hidden="true" />
          </Link>

          {desktopLayer && favourites.state === "ready" && favourites.value.length > 0 && (
            <section className="card meal-plans-support-card meal-plans-favourites" aria-labelledby="meal-plans-favourites-title">
              <h2 id="meal-plans-favourites-title">Family favourites</h2>
              <ul>
                {favourites.value.map((meal) => (
                  <li key={meal.id}>
                    <button
                      type="button"
                      className="meal-plans-favourite"
                      onClick={() => setPlanningFavourite(meal)}
                      aria-label={`Plan ${meal.name}`}
                      title={meal.name}
                    >
                      <span className="meal-plans-favourite-name">{meal.name}</span>
                      <Plus size={16} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>

      {sheet && (
        <MealEntrySheet
          homeId={homeId}
          members={members}
          state={sheet}
          onClose={() => setSheet(null)}
          onEdit={(entry) => setSheet({ mode: "edit", entry })}
          onDelete={removeEntry}
          onSaveAsMeal={saveAsMeal}
          onAddIngredients={(mealId) => setAddingIngredientsFor(mealId)}
          onEditMeal={(mealId) => setEditingMealId(mealId)}
          onSaved={async () => {
            setSheet(null);
            await refresh();
          }}
        />
      )}
      {addingIngredientsFor && (
        <AddIngredientsToListSheet
          homeId={homeId}
          mealId={addingIngredientsFor}
          onClose={() => setAddingIngredientsFor(null)}
        />
      )}
      {editingMealId && (
        <MealFormSheet
          homeId={homeId}
          mealId={editingMealId}
          onClose={() => setEditingMealId(null)}
          onSaved={async () => {
            setEditingMealId(null);
            await refresh();
          }}
        />
      )}
      {planningFavourite && (
        <PlanFromMealSheet
          homeId={homeId}
          meal={planningFavourite}
          onClose={() => {
            setPlanningFavourite(null);
            void refresh();
          }}
        />
      )}
      {copyingWeek && (
        <CopyPreviousWeekSheet
          homeId={homeId}
          targetStartDate={startOfWeek(focusDate)}
          onClose={() => setCopyingWeek(false)}
          // Refreshes the plan in the background but leaves the sheet open
          // — it shows its own "N meals copied" confirmation, and closing
          // it immediately would mean the user never sees that result.
          onCopied={refresh}
        />
      )}
    </section>
  );
}

// The browser desktop layer's week (1280px and wider): one column a day and
// one row a meal, from the same week the Week view already loads. A planned
// cell opens its meal; an empty one opens Add meal for that day and meal.
function MealWeekGrid({
  days,
  slots,
  members,
  onOpenEntry,
  onAdd,
}: {
  days: { date: string; entries: MealPlanEntry[] }[];
  slots: typeof SLOTS;
  members: Member[];
  onOpenEntry: (entry: MealPlanEntry) => void;
  onAdd: (date: string, slot: MealSlot) => void;
}) {
  const today = isoToday();
  const total = days.length * slots.length;
  const planned = days.reduce(
    (count, day) => count + slots.filter((slot) => day.entries.some((entry) => entry.meal_slot === slot.key)).length,
    0,
  );
  const long = (iso: string) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
  return (
    <section className="card meal-week-grid" aria-label="Week of meals">
      <p className="meal-week-grid-count">
        {planned} of {total} meals planned
      </p>
      <div className="meal-week-grid-table" role="table" aria-label="Meals by day">
        <div className="meal-week-grid-row meal-week-grid-head" role="row">
          <span role="columnheader" className="meal-week-grid-corner">
            <span className="visually-hidden">Meal</span>
          </span>
          {days.map((day) => {
            const date = new Date(`${day.date}T00:00:00Z`);
            return (
              <span role="columnheader" key={day.date} className={day.date === today ? "is-today" : undefined} aria-label={long(day.date)}>
                {date.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" })} {date.getUTCDate()}
              </span>
            );
          })}
        </div>
        {slots.map((slot) => (
          <div className="meal-week-grid-row" role="row" key={slot.key}>
            <span role="rowheader" className="meal-week-grid-slot">
              <img src={slot.icon} alt="" aria-hidden="true" width={36} height={36} />
              {slot.label}
            </span>
            {days.map((day) => {
              const entries = day.entries.filter((entry) => entry.meal_slot === slot.key);
              return (
                <div role="cell" key={day.date} className={`meal-week-grid-cell${day.date === today ? " is-today" : ""}`}>
                  {entries.length > 0 ? (
                    entries.map((entry) => {
                      const cook = members.find((member) => member.user_id === entry.cook_member_id);
                      return (
                        <button
                          type="button"
                          key={entry.id}
                          className="meal-week-grid-entry"
                          onClick={() => onOpenEntry(entry)}
                          title={entryTitle(entry)}
                          aria-label={`${entryTitle(entry)}, ${slot.label.toLowerCase()} on ${long(day.date)}${cook ? `, ${cook.display_name} cooking` : ""}`}
                        >
                          <strong>{entryTitle(entry)}</strong>
                          {cook && <small>{cook.display_name} cooking</small>}
                        </button>
                      );
                    })
                  ) : (
                    <button
                      type="button"
                      className="meal-week-grid-add"
                      aria-label={`Add ${slot.label.toLowerCase()} on ${long(day.date)}`}
                      onClick={() => onAdd(day.date, slot.key)}
                    >
                      <Plus size={16} aria-hidden="true" />
                      <span aria-hidden="true">Add</span>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </section>
  );
}

// One row per meal period ("Today's Plan") in the Lists-row visual family:
// a leading image, the meal-period label, the *real* planned content
// beneath it (never a hard-coded example), and a trailing chevron/Add
// control. A slot with exactly one entry collapses into a single tappable
// row (matching the approved mockup exactly); a slot with several real
// entries keeps the period label as a plain heading and lists each entry
// as its own compact, individually-tappable line beneath it, since one
// outer chevron could otherwise ambiguously mean "open which entry?".
function MealEntryMeta({ entry, members }: { entry: MealPlanEntry; members: Member[] }) {
  const stackPeople = entry.member_ids
    .map((id) => members.find((member) => member.user_id === id))
    .filter((member): member is Member => Boolean(member));
  const cook = members.find((member) => member.user_id === entry.cook_member_id);
  if (stackPeople.length === 0 && !cook && !entry.makes_leftovers) return null;
  return (
    <span className="mealplan-entry-meta">
      {stackPeople.length > 0 && (
        <span>
          <Users size={12} aria-hidden="true" /> {memberNamesFor(entry.member_ids, members)}
        </span>
      )}
      {cook && (
        <span>
          <ChefHat size={12} aria-hidden="true" /> {cook.display_name} cooking
        </span>
      )}
      {entry.makes_leftovers && <span className="quiet-state">Leftovers</span>}
    </span>
  );
}

function MealSlotCard({
  slot,
  entries,
  members,
  onOpenEntry,
  onAdd,
}: {
  slot: { key: MealSlot; label: string; subtitle: string; icon: string };
  entries: MealPlanEntry[];
  members: Member[];
  onOpenEntry: (entry: MealPlanEntry) => void;
  onAdd: () => void;
}) {
  const icon = (
    <img className="mealplan-slot-icon" src={slot.icon} alt="" aria-hidden="true" width={44} height={44} />
  );

  if (entries.length === 0) {
    return (
      <div className="card mealplan-slot-card">
        <div className="mealplan-slot-row">
          {icon}
          <div className="mealplan-slot-body text-shrinkable">
            <strong>{slot.label}</strong>
            <span className="mealplan-slot-empty-text">Nothing planned yet</span>
          </div>
          <button type="button" className="mealplan-slot-add" onClick={onAdd}>
            <Plus size={15} aria-hidden="true" /> Add
          </button>
        </div>
      </div>
    );
  }

  if (entries.length === 1) {
    const entry = entries[0]!;
    const time = formatTime(entry.time);
    const stackPeople = entry.member_ids
      .map((id) => members.find((member) => member.user_id === id))
      .filter((member): member is Member => Boolean(member));
    return (
      <button
        type="button"
        className="card mealplan-slot-card mealplan-slot-row-button"
        onClick={() => onOpenEntry(entry)}
      >
        <div className="mealplan-slot-row">
          {icon}
          <div className="mealplan-slot-body text-shrinkable">
            <span className="mealplan-slot-label-line">
              <strong>{slot.label}</strong>
              {entry.is_favourite && (
                <Star size={13} aria-hidden="true" className="meal-favourite-star" />
              )}
            </span>
            {time && <span className="mealplan-entry-time">{time}</span>}
            <span className="mealplan-entry-title text-wrap-anywhere">{entryTitle(entry)}</span>
            <MealEntryMeta entry={entry} members={members} />
          </div>
          <span className="mealplan-slot-actions">
            {stackPeople.length > 0 && <AvatarStack people={stackPeople} size="sm" />}
            <ChevronRight size={18} className="mealplan-slot-chevron" aria-hidden="true" />
          </span>
        </div>
      </button>
    );
  }

  return (
    <div className="card mealplan-slot-card">
      <div className="mealplan-slot-row">
        {icon}
        <div className="mealplan-slot-body text-shrinkable">
          <strong>{slot.label}</strong>
          <div className="mealplan-entry-lines">
            {entries.map((entry) => {
              const time = formatTime(entry.time);
              const stackPeople = entry.member_ids
                .map((id) => members.find((member) => member.user_id === id))
                .filter((member): member is Member => Boolean(member));
              return (
                <button
                  type="button"
                  className="mealplan-entry-line"
                  key={entry.id}
                  onClick={() => onOpenEntry(entry)}
                >
                  <span className="mealplan-entry-line-copy text-shrinkable">
                    {time && <span className="mealplan-entry-time">{time}</span>}
                    <span className="mealplan-entry-title text-wrap-anywhere">{entryTitle(entry)}</span>
                    <MealEntryMeta entry={entry} members={members} />
                  </span>
                  <span className="mealplan-slot-actions">
                    {stackPeople.length > 0 && <AvatarStack people={stackPeople} size="sm" />}
                    <ChevronRight size={16} className="mealplan-slot-chevron" aria-hidden="true" />
                  </span>
                </button>
              );
            })}
          </div>
          <button type="button" className="mealplan-slot-add-another" onClick={onAdd}>
            <Plus size={13} aria-hidden="true" /> Add another
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Add/Edit/View Meal Plan entry — one BottomSheet for all three modes.
// ---------------------------------------------------------------------------

function MealEntrySheet({
  homeId,
  members,
  state,
  onClose,
  onEdit,
  onDelete,
  onSaveAsMeal,
  onAddIngredients,
  onEditMeal,
  onSaved,
}: {
  homeId: string;
  members: Member[];
  state:
    | { mode: "view"; entry: MealPlanEntry }
    | { mode: "edit"; entry: MealPlanEntry }
    | { mode: "create"; date: string; slot: MealSlot };
  onClose: () => void;
  onEdit: (entry: MealPlanEntry) => void;
  onDelete: (entry: MealPlanEntry) => void;
  onSaveAsMeal: (entry: MealPlanEntry) => void;
  onAddIngredients: (mealId: string) => void;
  onEditMeal: (mealId: string) => void;
  onSaved: () => Promise<void>;
}) {
  const [savedMeals, setSavedMeals] = useState<MealSummary[]>([]);
  const [source, setSource] = useState<"saved" | "quick">(
    state.mode !== "create" && state.entry.meal_id ? "saved" : "quick",
  );
  const [mealId, setMealId] = useState(
    state.mode !== "create" ? (state.entry.meal_id ?? "") : "",
  );
  const [quickName, setQuickName] = useState(
    state.mode !== "create" ? (state.entry.quick_meal_name ?? "") : "",
  );
  const [date, setDate] = useState(
    state.mode === "create" ? state.date : state.entry.date,
  );
  const [slot, setSlot] = useState<MealSlot>(
    state.mode === "create" ? state.slot : state.entry.meal_slot,
  );
  const [time, setTime] = useState(
    state.mode !== "create" ? (formatTime(state.entry.time) ?? "") : "",
  );
  const [everyone, setEveryone] = useState(
    state.mode === "create" || state.entry.member_ids.length === members.length,
  );
  const [memberIds, setMemberIds] = useState<string[]>(
    state.mode !== "create"
      ? state.entry.member_ids
      : members.map((member) => member.user_id),
  );
  const [cookId, setCookId] = useState(
    state.mode !== "create" ? (state.entry.cook_member_id ?? "") : "",
  );
  const [leftovers, setLeftovers] = useState(
    state.mode !== "create" ? state.entry.makes_leftovers : false,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fields = useFormFieldErrors({
    mealId: { missing: "Choose a saved meal, or switch to Quick meal." },
    quickName: { missing: "Enter a name for this meal.", blank: "Enter a name for this meal." },
    date: { missing: "Choose a date." },
  });

  useEffect(() => {
    api
      .meals(homeId)
      .then((result) => setSavedMeals(result.items))
      .catch(() => setSavedMeals([]));
  }, [homeId]);

  if (state.mode === "view") {
    const entry = state.entry;
    const time = formatTime(entry.time);
    const cook = members.find(
      (member) => member.user_id === entry.cook_member_id,
    );
    const people = entry.member_ids
      .map((id) => members.find((member) => member.user_id === id))
      .filter((member): member is Member => Boolean(member));
    return (
      <BottomSheet
        size="standard"
        title={entryTitle(entry)}
        onDismiss={onClose}
        headerAction={
          <button
            type="button"
            className="icon-button secondary"
            onClick={() => onEdit(entry)}
            aria-label="Edit meal"
          >
            <Pencil size={16} aria-hidden="true" />
          </button>
        }
      >
        <div className="meal-view-details">
          {entry.meal_image_url && (
            <ProtectedImage
              className="meal-view-image"
              path={entry.meal_image_url}
              alt=""
            />
          )}
          {entry.is_favourite && (
            <p className="quiet-state">
              <Star size={14} aria-hidden="true" /> Favourite
            </p>
          )}
          {time && (
            <p>
              <Clock size={14} aria-hidden="true" /> {time}
            </p>
          )}
          {people.length > 0 && (
            <div className="meal-view-people">
              <AvatarStack people={people} size="sm" />
              <span>{memberNamesFor(entry.member_ids, members)}</span>
            </div>
          )}
          {cook && (
            <p>
              <ChefHat size={14} aria-hidden="true" /> {cook.display_name}{" "}
              cooking
            </p>
          )}
          {entry.makes_leftovers && (
            <p className="quiet-state">Makes leftovers</p>
          )}

          <div className="meal-view-actions">
            {entry.meal_id ? (
              <>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => onAddIngredients(entry.meal_id!)}
                >
                  <ListPlus size={16} aria-hidden="true" /> Add ingredients to
                  list
                </button>
                <button
                  type="button"
                  className="tertiary"
                  onClick={() => onEditMeal(entry.meal_id!)}
                >
                  <Pencil size={14} aria-hidden="true" /> Edit saved meal
                </button>
              </>
            ) : (
              entry.quick_meal_name && (
                <button
                  type="button"
                  className="secondary"
                  onClick={() => onSaveAsMeal(entry)}
                >
                  <Star size={16} aria-hidden="true" /> Save to Meals
                </button>
              )
            )}
          </div>

          {/* Removing this occurrence from the plan is a distinct action
              from deleting the saved Meal it references — that lives only
              in the Meals library's own overflow menu, never here. */}
          <button
            type="button"
            className="secondary"
            onClick={() => onDelete(entry)}
          >
            <Trash2 size={16} aria-hidden="true" /> Remove from plan
          </button>
        </div>
      </BottomSheet>
    );
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!fields.check()) {
      setError("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const payload = {
        meal_id: source === "saved" ? mealId : null,
        quick_meal_name: source === "quick" ? quickName.trim() : null,
        date,
        meal_slot: slot,
        time: time || null,
        member_ids: everyone ? undefined : memberIds,
        cook_member_id: cookId || null,
        makes_leftovers: leftovers,
      };
      if (state.mode === "edit") {
        await api.updateMealPlanEntry(homeId, state.entry.id, {
          ...payload,
          expected_updated_at: state.entry.updated_at,
        });
      } else {
        await api.createMealPlanEntry(homeId, payload);
      }
      await onSaved();
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : "Could not save this meal.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormSheet
      size="standard"
      title={state.mode === "edit" ? "Edit meal" : "Add meal"}
      onDismiss={onClose}
      busy={busy}
      primaryAction={
        <button type="submit" form="meal-entry-form" disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
      }
    >
      <FormLayout id="meal-entry-form" ref={fields.formRef} onSubmit={submit}>
        {error && <p className="notice error" role="alert">{error}</p>}
        <div className="meal-source-toggle">
          <button
            type="button"
            className={source === "saved" ? "toggle-active" : "secondary"}
            onClick={() => {
              setSource("saved");
              fields.clear("quickName");
            }}
          >
            Saved meal
          </button>
          <button
            type="button"
            className={source === "quick" ? "toggle-active" : "secondary"}
            onClick={() => {
              setSource("quick");
              fields.clear("mealId");
            }}
          >
            Quick meal
          </button>
        </div>
        {source === "saved" ? (
          <FormField label="Meal" error={fields.errors.mealId}>
            {(control) => (
              <select
                {...control}
                name="mealId"
                value={mealId}
                onChange={(event) => {
                  setMealId(event.target.value);
                  fields.clear("mealId");
                }}
                required
              >
                <option value="">Choose a saved meal…</option>
                {savedMeals.map((meal) => (
                  <option key={meal.id} value={meal.id}>
                    {meal.is_favourite ? "★ " : ""}
                    {meal.name}
                  </option>
                ))}
              </select>
            )}
          </FormField>
        ) : (
          <FormField
            label={<>What's for {SLOTS.find((row) => row.key === slot)?.label.toLowerCase()}?</>}
            error={fields.errors.quickName}
          >
            {(control) => (
              <input
                {...control}
                name="quickName"
                value={quickName}
                onChange={(event) => {
                  setQuickName(event.target.value);
                  fields.clear("quickName");
                }}
                placeholder={QUICK_MEAL_PLACEHOLDERS[slot]}
                maxLength={160}
                required
              />
            )}
          </FormField>
        )}

        <FormRow whenRoomy minColumnWidth="17rem">
          <FormField label="Date" error={fields.errors.date}>
            {(control) => (
              <input
                {...control}
                name="date"
                type="date"
                value={date}
                onChange={(event) => {
                  setDate(event.target.value);
                  fields.clear("date");
                }}
                required
              />
            )}
          </FormField>
          <FormRow>
            <FormField label="Meal">
              {(control) => (
                <select
                  {...control}
                  value={slot}
                  onChange={(event) => setSlot(event.target.value as MealSlot)}
                >
                  {SLOTS.map((row) => (
                    <option key={row.key} value={row.key}>
                      {row.label}
                    </option>
                  ))}
                </select>
              )}
            </FormField>
            <FormField label="Time (optional)" error={fields.errors.time}>
              {(control) => (
                <input
                  {...control}
                  name="time"
                  type="time"
                  value={time}
                  onChange={(event) => {
                    setTime(event.target.value);
                    fields.clear("time");
                  }}
                />
              )}
            </FormField>
          </FormRow>
        </FormRow>

        <FormSection title="Who's eating">
          <label className="check-row">
            <input
              type="checkbox"
              checked={everyone}
              onChange={(event) => {
                setEveryone(event.target.checked);
                if (event.target.checked)
                  setMemberIds(members.map((member) => member.user_id));
              }}
            />
            Everyone
          </label>
          {!everyone && (
            <div className="member-list">
              {members.map((member) => (
                <label className="member-row" key={member.user_id}>
                  <Avatar
                    id={member.user_id}
                    name={member.display_name}
                    colour={member.colour}
                    avatarVersion={member.avatar_version}
                    size="sm"
                  />
                  <span className="member-row-name">{member.display_name}</span>
                  <input
                    type="checkbox"
                    checked={memberIds.includes(member.user_id)}
                    onChange={(event) =>
                      setMemberIds((current) =>
                        event.target.checked
                          ? [...current, member.user_id]
                          : current.filter((id) => id !== member.user_id),
                      )
                    }
                    aria-label={`Include ${member.display_name}`}
                  />
                </label>
              ))}
            </div>
          )}
        </FormSection>

        <FormField label="Cooking (optional)">
          {(control) => (
            <select
              {...control}
              value={cookId}
              onChange={(event) => setCookId(event.target.value)}
            >
              <option value="">No one set</option>
              {members.map((member) => (
                <option key={member.user_id} value={member.user_id}>
                  {member.display_name}
                </option>
              ))}
            </select>
          )}
        </FormField>

        <label className="check-row">
          <input
            type="checkbox"
            checked={leftovers}
            onChange={(event) => setLeftovers(event.target.checked)}
          />
          Makes leftovers
        </label>
      </FormLayout>
    </FormSheet>
  );
}

// ---------------------------------------------------------------------------
// Copy previous week
// ---------------------------------------------------------------------------

function CopyPreviousWeekSheet({
  homeId,
  targetStartDate,
  onClose,
  onCopied,
}: {
  homeId: string;
  targetStartDate: string;
  onClose: () => void;
  onCopied: () => Promise<void>;
}) {
  const sourceStartDate = addDays(targetStartDate, -7);
  const [preview, setPreview] = useState<{
    copied: number;
    skipped: number;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ copied: number; skipped: number } | null>(
    null,
  );

  useEffect(() => {
    api
      .copyMealPlanWeek(homeId, {
        source_start_date: sourceStartDate,
        target_start_date: targetStartDate,
        dry_run: true,
      })
      .then((result) =>
        setPreview({
          copied: result.copied_count,
          skipped: result.skipped_count,
        }),
      )
      .catch((cause) =>
        setError(
          cause instanceof ApiError
            ? cause.message
            : "Could not preview last week's plan.",
        ),
      );
  }, [homeId, sourceStartDate, targetStartDate]);

  async function confirmCopy() {
    setBusy(true);
    setError("");
    try {
      const result = await api.copyMealPlanWeek(homeId, {
        source_start_date: sourceStartDate,
        target_start_date: targetStartDate,
      });
      setDone({ copied: result.copied_count, skipped: result.skipped_count });
      await onCopied();
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "Could not copy last week's plan.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <BottomSheet size="compact" title="Copy previous week" onDismiss={onClose}>
      {done ? (
        <p className="notice success" role="status">
          {done.copied} meal{done.copied === 1 ? "" : "s"} copied.
          {done.skipped > 0 &&
            ` ${done.skipped} existing meal${done.skipped === 1 ? "" : "s"} left unchanged.`}
        </p>
      ) : (
        <div className="meal-view-details">
          {preview ? (
            preview.copied === 0 ? (
              <p className="empty-mini">
                {sourceStartDate} to {addDays(sourceStartDate, 6)} has nothing
                planned to copy.
              </p>
            ) : (
              <p>
                This will copy {preview.copied} planned meal
                {preview.copied === 1 ? "" : "s"} from{" "}
                {dayHeading(sourceStartDate)}–
                {dayHeading(addDays(sourceStartDate, 6))} into{" "}
                {dayHeading(targetStartDate)}–
                {dayHeading(addDays(targetStartDate, 6))}.
                {preview.skipped > 0 && (
                  <>
                    {" "}
                    {preview.skipped} day/slot{preview.skipped === 1 ? "" : "s"}{" "}
                    already planned won't be overwritten.
                  </>
                )}
              </p>
            )
          ) : (
            <p role="status">Checking last week's plan…</p>
          )}
          <FormStatus error={error} />
          <div className="meal-copy-week-actions">
            <button type="button" className="secondary" onClick={onClose}>
              Cancel
            </button>
            <button
              type="button"
              className="sheet-primary"
              disabled={busy || !preview || preview.copied === 0}
              onClick={() => void confirmCopy()}
            >
              {busy ? "Copying…" : "Copy week"}
            </button>
          </div>
        </div>
      )}
    </BottomSheet>
  );
}

// ---------------------------------------------------------------------------
// Add ingredients to a Household List
// ---------------------------------------------------------------------------

function AddIngredientsToListSheet({
  homeId,
  mealId,
  onClose,
}: {
  homeId: string;
  mealId: string;
  onClose: () => void;
}) {
  const [meal, setMeal] = useState<Meal | null>(null);
  const [lists, setLists] = useState<HouseholdList[]>([]);
  const [listId, setListId] = useState("");
  const [newListName, setNewListName] = useState("");
  const [creatingList, setCreatingList] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmState, setConfirmState] =
    useState<AddIngredientsToListResult | null>(null);
  const [result, setResult] = useState<AddIngredientsToListResult | null>(null);

  useEffect(() => {
    api
      .meal(homeId, mealId)
      .then((row) => {
        setMeal(row);
        setSelected(
          new Set(row.ingredients.map((ingredient) => ingredient.id)),
        );
      })
      .catch(() => setMeal(null));
    api
      .lists(homeId)
      .then((response) => {
        setLists(response.items);
        if (response.items.length > 0) setListId(response.items[0]!.id);
        else setCreatingList(true);
      })
      .catch(() => setLists([]));
  }, [homeId, mealId]);

  async function createList() {
    if (!newListName.trim()) return;
    setBusy(true);
    setError("");
    try {
      const created = await api.createList(homeId, {
        name: newListName.trim(),
      });
      setLists((current) => [
        ...current,
        { ...created, item_count: 0, remaining_count: 0 },
      ]);
      setListId(created.id);
      setCreatingList(false);
      setNewListName("");
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "Could not create that list.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function addIngredients(confirm: boolean) {
    if (!listId) {
      setError("Choose a list first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const response = await api.addIngredientsToList(homeId, mealId, {
        list_id: listId,
        ingredient_ids: Array.from(selected),
        confirm,
      });
      if (response.requires_confirmation) {
        setConfirmState(response);
      } else {
        setConfirmState(null);
        setResult(response);
      }
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "Could not add these ingredients.",
      );
    } finally {
      setBusy(false);
    }
  }

  const listName = lists.find((row) => row.id === listId)?.name ?? "your list";

  if (meal && meal.ingredients.length === 0) {
    return (
      <BottomSheet size="standard" title="Add ingredients to list" onDismiss={onClose}>
        <p className="empty-mini">
          This meal doesn't have any ingredients yet.
        </p>
      </BottomSheet>
    );
  }

  if (result) {
    return (
      <BottomSheet size="standard" title="Add ingredients to list" onDismiss={onClose}>
        <p className="notice success" role="status">
          Added {result.added_count} item{result.added_count === 1 ? "" : "s"}{" "}
          to {listName}.
          {result.duplicate_count > 0 &&
            ` ${result.duplicate_count} ${result.duplicate_count === 1 ? "was" : "were"} already there.`}
        </p>
        <div className="meal-copy-week-actions">
          <button type="button" className="secondary" onClick={onClose}>
            Done
          </button>
          <Link
            className="button sheet-primary"
            href={`/lists/${result.list_id}`}
          >
            View {listName}
          </Link>
        </div>
      </BottomSheet>
    );
  }

  if (confirmState) {
    return (
      <BottomSheet size="standard" title="Some items already exist" onDismiss={onClose}>
        <div className="meal-view-details">
          <p>
            {confirmState.duplicate_count} item
            {confirmState.duplicate_count === 1 ? " is" : "s are"} already on{" "}
            {listName}.
          </p>
          <ul className="meal-duplicate-list">
            {confirmState.duplicate_texts.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
          <p>
            Add the remaining {selected.size - confirmState.duplicate_count}
            {selected.size - confirmState.duplicate_count === 1
              ? " item"
              : " items"}
            ?
          </p>
          <FormStatus error={error} />
          <div className="meal-copy-week-actions">
            <button
              type="button"
              className="secondary"
              onClick={() => setConfirmState(null)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="sheet-primary"
              disabled={busy}
              onClick={() => void addIngredients(true)}
            >
              {busy ? "Adding…" : "Add remaining"}
            </button>
          </div>
        </div>
      </BottomSheet>
    );
  }

  const creatingNew = creatingList || lists.length === 0;
  // Not a <form>: Enter in the new-list name must not add the ingredients,
  // so the footer action is a plain button, as it always was.
  return (
    <FormSheet
      size="standard"
      title="Add ingredients to list"
      onDismiss={onClose}
      busy={busy}
      primaryAction={
        <button
          type="button"
          disabled={
            busy || selected.size === 0 || !listId || listId === "__new__"
          }
          onClick={() => void addIngredients(false)}
        >
          {busy
            ? "Adding…"
            : `Add ${selected.size} item${selected.size === 1 ? "" : "s"}`}
        </button>
      }
    >
      <FormLayout>
        {error && <p className="notice error" role="alert">{error}</p>}
        <FormField label={creatingNew ? "New list name" : "Choose list"}>
          {(control) =>
            creatingNew ? (
              <div className="meal-time-row">
                <input
                  {...control}
                  value={newListName}
                  onChange={(event) => setNewListName(event.target.value)}
                  placeholder="e.g. Groceries"
                  maxLength={160}
                />
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => void createList()}
                >
                  Create
                </button>
              </div>
            ) : (
              <select
                {...control}
                value={listId}
                onChange={(event) => {
                  if (event.target.value === "__new__") setCreatingList(true);
                  else setListId(event.target.value);
                }}
              >
                {lists.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.name}
                  </option>
                ))}
                <option value="__new__">+ New list…</option>
              </select>
            )
          }
        </FormField>

        <FormSection title="Ingredients">
          {!meal ? (
            <p role="status">Loading…</p>
          ) : (
            <div className="meal-ingredient-checklist">
              {meal.ingredients.map((ingredient) => (
                <label className="check-row" key={ingredient.id}>
                  <input
                    type="checkbox"
                    checked={selected.has(ingredient.id)}
                    onChange={(event) =>
                      setSelected((current) => {
                        const next = new Set(current);
                        if (event.target.checked) next.add(ingredient.id);
                        else next.delete(ingredient.id);
                        return next;
                      })
                    }
                  />
                  {ingredientLine(ingredient)}
                </label>
              ))}
            </div>
          )}
        </FormSection>
      </FormLayout>
    </FormSheet>
  );
}

// ---------------------------------------------------------------------------
// Meals library tab
// ---------------------------------------------------------------------------

function MealsLibraryTab({
  homeId,
  onError,
}: {
  homeId: string;
  onError: (message: string) => void;
}) {
  const [meals, setMeals] = useState<MealSummary[]>([]);
  const [recent, setRecent] = useState<RecentMeal[]>([]);
  const [favouritesOnly, setFavouritesOnly] = useState(false);
  const [query, setQuery] = useState("");
  // "" is the sentinel for "creating a new meal" — distinct from null
  // (sheet closed) and from any real meal id (editing that meal).
  const [editingMealId, setEditingMealId] = useState<string | null>(null);
  const [addMealChoiceOpen, setAddMealChoiceOpen] = useState(false);
  const [recipeImportOpen, setRecipeImportOpen] = useState(false);
  const [importedDraft, setImportedDraft] = useState<RecipeImportDraft | null>(null);
  const [viewingMealId, setViewingMealId] = useState<string | null>(null);
  const primaryAction = useMemo(() => ({
    label: "Add meal",
    onActivate: () => setAddMealChoiceOpen(true),
  }), []);
  useConsumerPrimaryAction(primaryAction);
  const [planning, setPlanning] = useState<PlannableMeal | null>(null);
  const [actionsFor, setActionsFor] = useState<MealSummary | null>(null);
  const [addingIngredientsFor, setAddingIngredientsFor] = useState<
    string | null
  >(null);

  async function load() {
    try {
      const result = await api.meals(homeId, {
        favourite: favouritesOnly || undefined,
        q: query || undefined,
      });
      setMeals(result.items);
    } catch (cause) {
      onError(loadErrorMessage(cause, "Could not load your meals."));
    }
  }

  async function loadRecent() {
    try {
      const result = await api.recentMeals(homeId, 5);
      setRecent(result.items);
    } catch {
      setRecent([]);
    }
  }

  useEffect(() => {
    const timeout = setTimeout(() => void load(), 200);
    return () => clearTimeout(timeout);
  }, [homeId, favouritesOnly, query]);

  useEffect(() => {
    void loadRecent();
  }, [homeId]);

  async function toggleFavourite(meal: MealSummary) {
    try {
      await api.setMealFavourite(homeId, meal.id, !meal.is_favourite);
      setActionsFor(null);
      await load();
    } catch (cause) {
      onError(
        cause instanceof ApiError
          ? cause.message
          : "Could not update that meal.",
      );
    }
  }

  async function removeMeal(meal: MealSummary) {
    if (
      !window.confirm(
        `Delete ${meal.name}? Any past or planned entries keep its name.`,
      )
    )
      return;
    try {
      await api.deleteMeal(homeId, meal.id);
      setActionsFor(null);
      await load();
      await loadRecent();
    } catch (cause) {
      onError(
        cause instanceof ApiError
          ? cause.message
          : "Could not delete that meal.",
      );
    }
  }

  return (
    <section className="meal-library-section">
      <div className="meal-library-toolbar">
        <input
          type="search"
          placeholder="Search your meals…"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          aria-label="Search meals"
        />
        <div
          className="meal-view-toggle meal-library-filter"
          role="tablist"
          aria-label="Filter meals"
        >
          <button
            type="button"
            role="tab"
            aria-selected={!favouritesOnly}
            className={!favouritesOnly ? "toggle-active" : "secondary"}
            onClick={() => setFavouritesOnly(false)}
          >
            All
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={favouritesOnly}
            className={favouritesOnly ? "toggle-active" : "secondary"}
            onClick={() => setFavouritesOnly(true)}
          >
            Favourites
          </button>
        </div>
      </div>
      {!query && !favouritesOnly && recent.length > 0 && (
        <div className="meal-recent-section">
          <span className="eyebrow">Recently used</span>
          <div className="meal-recent-list">
            {recent.map((row) => (
              <button
                type="button"
                className="meal-recent-row"
                key={row.meal.id}
                onClick={() => setViewingMealId(row.meal.id)}
              >
                <span>{row.meal.name}</span>
                <span className="quiet-state">
                  {recentPlannedLabel(row.last_planned, isoToday())}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {meals.length === 0 ? (
        query || favouritesOnly ? (
          <p className="empty-mini">No meals match.</p>
        ) : (
          <div className="meal-empty-state">
            <p>
              <strong>No saved meals yet</strong>
            </p>
            <p className="muted">
              Save family favourites so they're quick to plan again.
            </p>
            <button
              type="button"
              className="secondary"
              onClick={() => setAddMealChoiceOpen(true)}
            >
              <Plus size={16} aria-hidden="true" /> Add your first meal
            </button>
          </div>
        )
      ) : (
        <div className="meal-library-grid">
          {meals.map((meal) => (
            <article className="card meal-card" key={meal.id}>
              {meal.image_url && (
                <ProtectedImage className="meal-card-image" path={meal.image_url} alt="" />
              )}
              <div className="meal-card-content">
              <button
                type="button"
                className="meal-library-card-body"
                onClick={() => setViewingMealId(meal.id)}
              >
                <div className="meal-library-heading">
                  <h3>{meal.name}</h3>
                  {meal.is_favourite && (
                    <Star
                      size={15}
                      aria-hidden="true"
                      className="meal-favourite-star"
                    />
                  )}
                </div>
                <p className="quiet-state">
                  {MEAL_TYPES.find((row) => row.key === meal.meal_type)?.label}
                  {meal.servings ? ` · Serves ${meal.servings}` : ""}
                  {meal.cook_minutes ? ` · ${meal.cook_minutes} min` : ""}
                </p>
              </button>
              <div className="meal-library-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setPlanning(meal)}
                >
                  Plan meal
                </button>
                <button
                  type="button"
                  className="icon-button secondary"
                  aria-label={`More actions for ${meal.name}`}
                  onClick={() => setActionsFor(meal)}
                >
                  <MoreVertical size={16} aria-hidden="true" />
                </button>
              </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {actionsFor && (
        <MealActionsSheet
          meal={actionsFor}
          onClose={() => setActionsFor(null)}
          onEdit={() => {
            setEditingMealId(actionsFor.id);
            setActionsFor(null);
          }}
          onFavourite={() => void toggleFavourite(actionsFor)}
          onAddIngredients={() => {
            setAddingIngredientsFor(actionsFor.id);
            setActionsFor(null);
          }}
          onDelete={() => void removeMeal(actionsFor)}
        />
      )}
      {addMealChoiceOpen && (
        <MealAddChoiceSheet
          onClose={() => setAddMealChoiceOpen(false)}
          onCreate={() => {
            setAddMealChoiceOpen(false);
            setImportedDraft(null);
            setEditingMealId("");
          }}
          onImport={() => {
            setAddMealChoiceOpen(false);
            setRecipeImportOpen(true);
          }}
        />
      )}
      {recipeImportOpen && (
        <RecipeImportSheet
          homeId={homeId}
          onClose={() => setRecipeImportOpen(false)}
          onImported={(draft) => {
            setRecipeImportOpen(false);
            setImportedDraft(draft);
            setEditingMealId("");
          }}
          onManual={() => {
            setRecipeImportOpen(false);
            setImportedDraft(null);
            setEditingMealId("");
          }}
        />
      )}
      {viewingMealId && (
        <MealDetailSheet
          homeId={homeId}
          mealId={viewingMealId}
          onClose={() => setViewingMealId(null)}
          onPlan={(meal) => {
            setPlanning(meal);
            setViewingMealId(null);
          }}
          onEdit={(meal) => {
            setEditingMealId(meal.id);
            setViewingMealId(null);
          }}
          onAddIngredients={(meal) => {
            setAddingIngredientsFor(meal.id);
            setViewingMealId(null);
          }}
        />
      )}
      {editingMealId !== null && (
        <MealFormSheet
          homeId={homeId}
          mealId={editingMealId || null}
          onClose={() => setEditingMealId(null)}
          onSaved={async () => {
            setEditingMealId(null);
            setImportedDraft(null);
            await load();
            await loadRecent();
          }}
          initialDraft={importedDraft}
        />
      )}
      {planning && (
        <PlanFromMealSheet
          homeId={homeId}
          meal={planning}
          onClose={() => setPlanning(null)}
        />
      )}
      {addingIngredientsFor && (
        <AddIngredientsToListSheet
          homeId={homeId}
          mealId={addingIngredientsFor}
          onClose={() => setAddingIngredientsFor(null)}
        />
      )}
    </section>
  );
}

function MealAddChoiceSheet({
  onClose,
  onCreate,
  onImport,
}: {
  onClose: () => void;
  onCreate: () => void;
  onImport: () => void;
}) {
  return (
    <BottomSheet size="compact" title="Add meal" onDismiss={onClose}>
      <div className="meal-add-choice-list">
        <button type="button" className="meal-add-choice" onClick={onCreate}>
          <FilePlus2 size={22} aria-hidden="true" />
          <span><strong>Create a meal</strong><small>Add the details yourself</small></span>
          <ChevronRight size={18} aria-hidden="true" />
        </button>
        <button type="button" className="meal-add-choice" onClick={onImport}>
          <Link2 size={22} aria-hidden="true" />
          <span><strong>Import from a recipe</strong><small>Paste a link and we'll fill it in for you</small></span>
          <ChevronRight size={18} aria-hidden="true" />
        </button>
      </div>
    </BottomSheet>
  );
}

function RecipeImportSheet({
  homeId,
  onClose,
  onImported,
  onManual,
}: {
  homeId: string;
  onClose: () => void;
  onImported: (draft: RecipeImportDraft) => void;
  onManual: () => void;
}) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fields = useFormFieldErrors({ url: { missing: "Paste a recipe link." } });

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!fields.check()) {
      setError("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      onImported(await api.importRecipe(homeId, url.trim()));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "We couldn't automatically read this recipe.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormSheet
      size="compact"
      title="Import recipe"
      onDismiss={onClose}
      busy={busy}
      primaryAction={
        <button type="submit" form="meal-recipe-import-form" disabled={busy}>
          {busy ? "Importing…" : "Import recipe"}
        </button>
      }
    >
      <FormLayout id="meal-recipe-import-form" className="meal-recipe-import-form" ref={fields.formRef} onSubmit={submit}>
        <p className="muted">Paste a recipe link and we'll fill in as much as we can.</p>
        {error && <p className="notice error" role="alert">{error}</p>}
        <FormField label="Recipe URL" error={fields.errors.url}>
          {(control) => (
            <input
              {...control}
              name="url"
              type="url"
              value={url}
              onChange={(event) => {
                setUrl(event.target.value);
                fields.clear("url");
              }}
              placeholder="https://www.bbcgoodfood.com/recipes/..."
              required
            />
          )}
        </FormField>
        {error && <p className="muted">You can still add it manually.</p>}
        {error && <button type="button" className="secondary" onClick={onManual}>Add manually</button>}
        {error && <button type="button" className="tertiary" onClick={() => setError("")}>Try another link</button>}
      </FormLayout>
    </FormSheet>
  );
}

function MealActionsSheet({
  meal,
  onClose,
  onEdit,
  onFavourite,
  onAddIngredients,
  onDelete,
}: {
  meal: MealSummary;
  onClose: () => void;
  onEdit: () => void;
  onFavourite: () => void;
  onAddIngredients: () => void;
  onDelete: () => void;
}) {
  return (
    <BottomSheet size="compact" title={meal.name} onDismiss={onClose}>
      <div className="meal-actions-sheet">
        <button type="button" className="secondary" onClick={onEdit}>
          <Pencil size={16} aria-hidden="true" /> Edit
        </button>
        <button type="button" className="secondary" onClick={onFavourite}>
          <Star size={16} aria-hidden="true" />{" "}
          {meal.is_favourite ? "Unfavourite" : "Favourite"}
        </button>
        <button type="button" className="secondary" onClick={onAddIngredients}>
          <ListPlus size={16} aria-hidden="true" /> Add ingredients to list
        </button>
        <button type="button" className="secondary" onClick={onDelete}>
          <Trash2 size={16} aria-hidden="true" /> Delete
        </button>
      </div>
    </BottomSheet>
  );
}

function MealDetailSheet({
  homeId,
  mealId,
  onClose,
  onPlan,
  onEdit,
  onAddIngredients,
}: {
  homeId: string;
  mealId: string;
  onClose: () => void;
  onPlan: (meal: PlannableMeal) => void;
  onEdit: (meal: Meal) => void;
  onAddIngredients: (meal: Meal) => void;
}) {
  const [meal, setMeal] = useState<Meal | null>(null);

  useEffect(() => {
    api
      .meal(homeId, mealId)
      .then(setMeal)
      .catch(() => setMeal(null));
  }, [homeId, mealId]);

  if (!meal) {
    return (
      <BottomSheet size="wide" title="Meal" onDismiss={onClose}>
        <p role="status">Loading…</p>
      </BottomSheet>
    );
  }

  return (
    <BottomSheet
      size="wide"
      title={meal.name}
      onDismiss={onClose}
      headerAction={
        <button
          type="button"
          className="icon-button secondary"
          onClick={() => onEdit(meal)}
          aria-label="Edit meal"
        >
          <Pencil size={16} aria-hidden="true" />
        </button>
      }
      fullHeight
    >
      <div className="meal-view-details">
        {meal.image_url && (
          <ProtectedImage className="meal-view-image" path={meal.image_url} alt="" />
        )}
        <p className="quiet-state">
          {[
            meal.prep_minutes ? `${meal.prep_minutes} min prep` : null,
            meal.cook_minutes ? `${meal.cook_minutes} min cook` : null,
            meal.servings ? `Serves ${meal.servings}` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {meal.is_favourite && (
          <p className="quiet-state">
            <Star size={14} aria-hidden="true" /> Favourite
          </p>
        )}
        {meal.description && <p className="muted">{meal.description}</p>}
        {meal.source_url && (
          <div className="meal-recipe-source">
            <span className="eyebrow">Recipe source</span>
            <a href={meal.source_url} target="_blank" rel="noreferrer">
              {recipeSourceName(meal.source_url)} · View original recipe
            </a>
          </div>
        )}

        <div className="meal-view-columns">
          <div className="meal-view-column">
            <span className="eyebrow">Ingredients</span>
            {meal.ingredients.length === 0 ? (
              <p className="empty-mini">No ingredients added yet.</p>
            ) : (
              <ul className="meal-ingredient-view-list">
                {meal.ingredients.map((ingredient) => (
                  <li key={ingredient.id}>{ingredientLine(ingredient)}</li>
                ))}
              </ul>
            )}
          </div>
          {meal.instructions && (
            <div className="meal-view-column">
              <span className="eyebrow">Method</span>
              <p className="meal-instructions">{meal.instructions}</p>
            </div>
          )}
        </div>

        <button
          type="button"
          className="sheet-primary"
          onClick={() => onPlan(meal)}
        >
          Plan this meal
        </button>
        <button
          type="button"
          className="secondary"
          onClick={() => onAddIngredients(meal)}
        >
          <ListPlus size={16} aria-hidden="true" /> Add ingredients to list
        </button>
      </div>
    </BottomSheet>
  );
}

function MealFormSheet({
  homeId,
  mealId,
  onClose,
  onSaved,
  initialDraft = null,
}: {
  homeId: string;
  mealId: string | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
  initialDraft?: RecipeImportDraft | null;
}) {
  const [meal, setMeal] = useState<Meal | null>(null);
  const [loading, setLoading] = useState(Boolean(mealId));
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [imageUrl, setImageUrl] = useState("");
  const [imageBusy, setImageBusy] = useState(false);
  const [pendingImage, setPendingImage] = useState<File | null>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);
  const [mealType, setMealType] = useState<MealType>("dinner");
  const [prepMinutes, setPrepMinutes] = useState("");
  const [cookMinutes, setCookMinutes] = useState("");
  const [servings, setServings] = useState("");
  const [instructions, setInstructions] = useState("");
  const [tags, setTags] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [isFavourite, setIsFavourite] = useState(false);
  const [ingredients, setIngredients] = useState<MealIngredientInput[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fields = useFormFieldErrors({
    name: { missing: "Give this meal a name.", blank: "Give this meal a name." },
  });

  useEffect(() => {
    if (!mealId) {
      setLoading(false);
      return;
    }
    api
      .meal(homeId, mealId)
      .then((row) => {
        setMeal(row);
        setLoading(false);
      })
      .catch(() => setLoading(false));
  }, [homeId, mealId]);

  useEffect(() => {
    if (!meal) return;
    setName(meal.name);
    setDescription(meal.description ?? "");
    setImageUrl(meal.image_url ?? "");
    setMealType(meal.meal_type);
    setPrepMinutes(meal.prep_minutes?.toString() ?? "");
    setCookMinutes(meal.cook_minutes?.toString() ?? "");
    setServings(meal.servings?.toString() ?? "");
    setInstructions(meal.instructions ?? "");
    setTags(meal.tags.join(", "));
    setSourceUrl(meal.source_url ?? "");
    setIsFavourite(meal.is_favourite);
    setIngredients(
      meal.ingredients.map((row) => ({
        text: row.text,
        quantity: row.quantity,
        unit: row.unit,
      })),
    );
  }, [meal]);

  useEffect(() => {
    if (meal || !initialDraft) return;
    setName(initialDraft.name);
    setDescription(initialDraft.description ?? "");
    setImageUrl(initialDraft.image_url ?? "");
    setMealType(initialDraft.meal_type);
    setPrepMinutes(initialDraft.prep_minutes?.toString() ?? "");
    setCookMinutes(initialDraft.cook_minutes?.toString() ?? "");
    setServings(initialDraft.servings?.toString() ?? "");
    setInstructions(initialDraft.instructions ?? "");
    setSourceUrl(initialDraft.source_url);
    setIngredients(initialDraft.ingredients);
  }, [initialDraft, meal]);

  useEffect(() => {
    return () => {
      if (pendingImage && imageUrl.startsWith("blob:")) URL.revokeObjectURL(imageUrl);
    };
  }, [imageUrl, pendingImage]);

  function updateIngredient(
    index: number,
    patch: Partial<MealIngredientInput>,
  ) {
    setIngredients((current) =>
      current.map((row, rowIndex) =>
        rowIndex === index ? { ...row, ...patch } : row,
      ),
    );
  }

  async function selectImage(file: File | null) {
    if (!file) return;
    setPendingImage(file);
    setImageUrl(URL.createObjectURL(file));
  }

  async function uploadImage(event: React.ChangeEvent<HTMLInputElement>) {
    await selectImage(event.target.files?.[0] ?? null);
    event.target.value = "";
  }

  async function chooseImage() {
    if (!isNativeShell()) {
      imageInputRef.current?.click();
      return;
    }
    setImageBusy(true);
    try {
      await selectImage(await pickAvatarFromGallery());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not add that photo.");
    } finally {
      setImageBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!fields.check()) {
      setError("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      let savedImageUrl = pendingImage ? null : imageUrl.trim() || null;
      if (meal && pendingImage) {
        savedImageUrl = (await api.uploadMealImage(homeId, meal.id, pendingImage)).image_url;
      }
      const payload = {
        name: name.trim(),
        description: description.trim() || null,
        image_url: savedImageUrl,
        meal_type: mealType,
        prep_minutes: prepMinutes ? Number(prepMinutes) : null,
        cook_minutes: cookMinutes ? Number(cookMinutes) : null,
        servings: servings ? Number(servings) : null,
        instructions: instructions.trim() || null,
        is_favourite: isFavourite,
        tags: tags
          .split(",")
          .map((tag) => tag.trim())
          .filter(Boolean),
        source_url: sourceUrl.trim() || null,
        ingredients: ingredients.filter((row) => row.text.trim()),
      };
      if (meal) {
        await api.updateMeal(homeId, meal.id, {
          ...payload,
          expected_updated_at: meal.updated_at,
        });
      } else {
        const created = await api.createMeal(homeId, payload);
        if (pendingImage) await api.uploadMealImage(homeId, created.id, pendingImage);
      }
      await onSaved();
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : "Could not save this meal.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <BottomSheet size="wide" title="Meal" onDismiss={onClose}>
        <p role="status">Loading…</p>
      </BottomSheet>
    );
  }

  return (
    <FormSheet
      size="wide"
      title={meal ? "Edit meal" : "Add meal"}
      onDismiss={onClose}
      busy={busy}
      fullHeight
      primaryAction={
        <button type="submit" form="meal-form" disabled={busy}>
          {busy ? "Saving…" : "Save meal"}
        </button>
      }
    >
      <FormLayout id="meal-form" ref={fields.formRef} onSubmit={submit}>
        {error && <p className="notice error" role="alert">{error}</p>}
        <FormField label="Name" error={fields.errors.name}>
          {(control) => (
            <input
              {...control}
              name="name"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                fields.clear("name");
              }}
              maxLength={160}
              required
            />
          )}
        </FormField>
        {/* The photo picker (preview, native gallery, file input) is this
            form's own control, kept as it was. */}
        <div className="meal-image-field">
          {imageUrl ? (
            <>
              {pendingImage ? (
                <img className="meal-form-image-preview" src={imageUrl} alt="" />
              ) : (
                <ProtectedImage className="meal-form-image-preview" path={imageUrl} alt="" />
              )}
              <div className="meal-image-actions">
                <button type="button" className="secondary" onClick={() => void chooseImage()} disabled={imageBusy}>Change photo</button>
                <button type="button" className="tertiary" onClick={() => { setPendingImage(null); setImageUrl(""); }}>Remove photo</button>
              </div>
            </>
          ) : (
            <button type="button" className="meal-photo-placeholder" onClick={() => void chooseImage()} disabled={imageBusy}>
              <Plus size={18} aria-hidden="true" /> {imageBusy ? "Adding photo…" : "Add photo"}
            </button>
          )}
          <input ref={imageInputRef} className="visually-hidden" type="file" accept="image/*" onChange={uploadImage} />
        </div>
        <FormRow>
          <FormField label="Category">
            {(control) => (
              <select
                {...control}
                value={mealType}
                onChange={(event) => setMealType(event.target.value as MealType)}
              >
                {MEAL_TYPES.map((row) => (
                  <option key={row.key} value={row.key}>
                    {row.label}
                  </option>
                ))}
              </select>
            )}
          </FormField>
          <label className="check-row meal-favourite-field">
            <input
              type="checkbox"
              checked={isFavourite}
              onChange={(event) => setIsFavourite(event.target.checked)}
            />
            Favourite
          </label>
        </FormRow>
        <FormField label="Description (optional)">
          {(control) => (
            <input
              {...control}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              maxLength={2000}
            />
          )}
        </FormField>

        <details className="event-advanced" open>
          <summary>
            <span className="event-advanced-lead">Timing &amp; servings</span>
            <ChevronRight className="chevron" size={18} aria-hidden="true" />
          </summary>
          <FormLayout>
            <FormRow columns={3}>
              <FormField label="Prep (minutes)" error={fields.errors.prepMinutes}>
                {(control) => (
                  <input
                    {...control}
                    name="prepMinutes"
                    type="number"
                    min={0}
                    value={prepMinutes}
                    onChange={(event) => {
                      setPrepMinutes(event.target.value);
                      fields.clear("prepMinutes");
                    }}
                  />
                )}
              </FormField>
              <FormField label="Cook (minutes)" error={fields.errors.cookMinutes}>
                {(control) => (
                  <input
                    {...control}
                    name="cookMinutes"
                    type="number"
                    min={0}
                    value={cookMinutes}
                    onChange={(event) => {
                      setCookMinutes(event.target.value);
                      fields.clear("cookMinutes");
                    }}
                  />
                )}
              </FormField>
              <FormField label="Servings" error={fields.errors.servings}>
                {(control) => (
                  <input
                    {...control}
                    name="servings"
                    type="number"
                    min={1}
                    value={servings}
                    onChange={(event) => {
                      setServings(event.target.value);
                      fields.clear("servings");
                    }}
                  />
                )}
              </FormField>
            </FormRow>
          </FormLayout>
        </details>

        {/* Ingredient cards (quantity, unit and name, each removable) are
            this form's own repeatable control, kept as they were. */}
        <details className="event-advanced" open>
          <summary>
            <span className="event-advanced-lead">Ingredients</span>
            <ChevronRight className="chevron" size={18} aria-hidden="true" />
          </summary>
          <div className="meal-ingredient-list">
            {ingredients.map((row, index) => (
              <div className="meal-ingredient-card" key={index}>
                <button
                  type="button"
                  className="icon-button secondary meal-ingredient-remove"
                  aria-label="Remove ingredient"
                  onClick={() =>
                    setIngredients((current) =>
                      current.filter((_, i) => i !== index),
                    )
                  }
                >
                  <X size={14} aria-hidden="true" />
                </button>
                <div className="meal-ingredient-qty-row">
                  <label>
                    <span className="hint">Quantity</span>
                    <input
                      placeholder="e.g. 500"
                      value={row.quantity ?? ""}
                      onChange={(event) =>
                        updateIngredient(index, {
                          quantity: event.target.value,
                        })
                      }
                    />
                  </label>
                  <label>
                    <span className="hint">Unit</span>
                    <input
                      placeholder="e.g. g"
                      value={row.unit ?? ""}
                      onChange={(event) =>
                        updateIngredient(index, { unit: event.target.value })
                      }
                    />
                  </label>
                </div>
                <label>
                  <span className="hint">Ingredient</span>
                  <input
                    placeholder="e.g. Beef mince"
                    value={row.text}
                    onChange={(event) =>
                      updateIngredient(index, { text: event.target.value })
                    }
                  />
                </label>
              </div>
            ))}
          </div>
          <button
            type="button"
            className="tertiary"
            onClick={() =>
              setIngredients((current) => [
                ...current,
                { text: "", quantity: "", unit: "" },
              ])
            }
          >
            <Plus size={14} aria-hidden="true" /> Add ingredient
          </button>
        </details>

        <details className="event-advanced">
          <summary>
            <span className="event-advanced-lead">Method</span>
            <ChevronRight className="chevron" size={18} aria-hidden="true" />
          </summary>
          <FormLayout>
            <FormField label="Method (optional)">
              {(control) => (
                <textarea
                  {...control}
                  value={instructions}
                  onChange={(event) => setInstructions(event.target.value)}
                  maxLength={8000}
                />
              )}
            </FormField>
          </FormLayout>
        </details>

        <details className="event-advanced">
          <summary>
            <span className="event-advanced-lead">More details</span>
            <ChevronRight className="chevron" size={18} aria-hidden="true" />
          </summary>
          <FormLayout>
            <FormRow whenRoomy minColumnWidth="14rem">
              <FormField label="Photo URL (optional)">
                {(control) => (
                  <input
                    {...control}
                    value={imageUrl}
                    onChange={(event) => setImageUrl(event.target.value)}
                    placeholder="https://…"
                    maxLength={2000}
                  />
                )}
              </FormField>
              <FormField label="Tags (optional, comma separated)">
                {(control) => (
                  <input
                    {...control}
                    value={tags}
                    onChange={(event) => setTags(event.target.value)}
                    placeholder="midweek, kids' favourite"
                  />
                )}
              </FormField>
            </FormRow>
            <FormField label="Source URL (optional)">
              {(control) => (
                <input
                  {...control}
                  value={sourceUrl}
                  onChange={(event) => setSourceUrl(event.target.value)}
                  placeholder="https://…"
                  maxLength={2000}
                />
              )}
            </FormField>
          </FormLayout>
        </details>
      </FormLayout>
    </FormSheet>
  );
}

function PlanFromMealSheet({
  homeId,
  meal,
  onClose,
}: {
  homeId: string;
  meal: PlannableMeal;
  onClose: () => void;
}) {
  const [date, setDate] = useState(isoToday());
  const [slot, setSlot] = useState<MealSlot>(
    meal.meal_type === "breakfast" ||
      meal.meal_type === "lunch" ||
      meal.meal_type === "dinner"
      ? meal.meal_type
      : "dinner",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const fields = useFormFieldErrors({ date: { missing: "Choose a date." } });

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!fields.check()) {
      setError("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.createMealPlanEntry(homeId, {
        meal_id: meal.id,
        date,
        meal_slot: slot,
      });
      setDone(true);
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : "Could not add this to your plan.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <BottomSheet size="compact" title={`Plan ${meal.name}`} onDismiss={onClose}>
        <p className="notice success" role="status">
          {meal.name} was added to your plan.
        </p>
      </BottomSheet>
    );
  }

  // Date and Meal keep their icon-in-field look (.plan-meal-field), inside
  // the shared fields.
  return (
    <FormSheet
      size="compact"
      title={`Plan ${meal.name}`}
      onDismiss={onClose}
      busy={busy}
      primaryAction={
        <button type="submit" form="plan-meal-form" disabled={busy}>
          {busy ? "Adding…" : "Add to plan"}
        </button>
      }
    >
      <FormLayout id="plan-meal-form" className="plan-meal-form" ref={fields.formRef} onSubmit={submit}>
        {error && <p className="notice error" role="alert">{error}</p>}
        <FormRow minColumnWidth="10rem">
          <FormField label="Date" error={fields.errors.date}>
            {(control) => (
              <span className="plan-meal-field">
                <CalendarDays
                  className="plan-meal-field-icon"
                  size={18}
                  aria-hidden="true"
                />
                <input
                  {...control}
                  name="date"
                  className="plan-meal-field-input consumer-date-time-control"
                  type="date"
                  value={date}
                  onChange={(event) => {
                    setDate(event.target.value);
                    fields.clear("date");
                  }}
                  required
                />
              </span>
            )}
          </FormField>
          <FormField label="Meal">
            {(control) => (
              <span className="plan-meal-field">
                <select
                  {...control}
                  className="plan-meal-field-input"
                  value={slot}
                  onChange={(event) => setSlot(event.target.value as MealSlot)}
                >
                  {SLOTS.map((row) => (
                    <option key={row.key} value={row.key}>
                      {row.label}
                    </option>
                  ))}
                </select>
                <ChevronDown
                  className="plan-meal-field-chevron"
                  size={16}
                  aria-hidden="true"
                />
              </span>
            )}
          </FormField>
        </FormRow>
      </FormLayout>
    </FormSheet>
  );
}
