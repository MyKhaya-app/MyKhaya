"use client";

import { FormEvent, ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  Bell,
  CalendarCheck2,
  Car,
  ClipboardCheck,
  ChevronDown,
  ChevronRight,
  Clock,
  Home as HomeIcon,
  Pencil,
  Repeat,
  Search,
  SlidersHorizontal,
  Tag,
  Trash2,
  User as UserIcon,
} from "lucide-react";
import type {
  Member,
  Reminder,
  ReminderCadence,
  ReminderRepeat,
  Routine,
  RoutineReminderTiming,
  RoutineRepeatUnit,
  RoutineScope,
  Todo,
  TodoCategory,
} from "@mykhaya/shared-types";
import { api } from "@mykhaya/api-client";
import { BottomSheet } from "@/components/bottom-sheet";
import { FamilyUpsell } from "@/components/family-upsell";
import { FormField, FormLayout, FormRow, FormSection, FormSheet } from "@/components/form-layout";
import { SettingsPage } from "@/components/settings-page";
import { useActiveHome } from "@/components/use-active-home";
import { dueCountdownSuffix, routineDueLabel } from "@/app/home/routine-utils";
import { syncWidgetSnapshot } from "@/components/widget-bridge";
import { Toast } from "@/components/toast";
import { useConsumerPrimaryAction } from "@/components/consumer-action-dock";
import { formatPlate, formatShortDate, vehicleName } from "@/app/driveway/vehicle-display";
import { useCreateIntent } from "@/components/use-create-intent";

// Routines and Reminders stay separate backend domains (separate models,
// APIs, completion semantics — see docs/architecture/notification-engine.md)
// but are presented as one "Routines & Reminders" module: users shouldn't
// have to know or care which API a given row happens to come from. Every
// action below still dispatches to the item's own source API rather than a
// generic one.

const TIMING_LABELS: Record<RoutineReminderTiming, string> = {
  evening_before: "The evening before",
  same_day: "The morning of",
  both: "Both",
};

const REPEAT_LABELS: Record<ReminderRepeat, string> = {
  never: "Never",
  daily: "Daily",
  weekly: "Weekly",
};

const CADENCE_LABELS: Record<ReminderCadence, string> = {
  once: "Once",
  hourly: "Hourly until completed",
  daily: "Daily until completed",
  weekly: "Weekly until completed",
};

const SCOPE_LABELS: Record<RoutineScope, string> = {
  personal: "Personal — only reminds you",
  household: "Household — reminds the home",
};

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

// Items due further out than this go in the collapsed "Later" section, so a
// reminder months away (an MOT nudge) is findable without crowding today.
const LATER_AFTER_DAYS = 60;

function addDaysIso(iso: string, days: number): string {
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

type TypeFilter = "all" | "routines" | "reminders" | "todos";
type Section = "overdue" | "today" | "upcoming" | "later" | "completed";

type UiItem =
  | { kind: "routine"; id: string; data: Routine }
  | { kind: "reminder"; id: string; data: Reminder }
  | { kind: "todo"; id: string; data: Todo };

function sectionFor(item: UiItem, today: string): Section | null {
  const completed = item.kind === "todo" ? item.data.completed_at !== null : item.data.completed_today;
  const dueDate = item.kind === "todo" ? item.data.due_date : item.data.next_occurrence_date;
  if (completed) return "completed";
  if (!dueDate) return null;
  if (dueDate < today) return "overdue";
  if (dueDate === today) return "today";
  if (dueDate > addDaysIso(today, LATER_AFTER_DAYS)) return "later";
  return "upcoming";
}

type MotPlanNudge = { kind: "reminder"; id: string; data: Reminder & { vehicle: NonNullable<Reminder["vehicle"]> } };

// A reminder that belongs to an MOT nudge plan (Driveway): edited on the MOT
// reminder screen, and deleted with a choice of one day or the whole plan.
function isMotPlanNudge(item: UiItem): item is MotPlanNudge {
  return item.kind === "reminder" && item.data.vehicle?.mot_plan_lead_days != null;
}

// "Reminder · Driveway · BMW i4 (AP22 OOJ) · 26 Jul 2027" for a vehicle
// reminder, with the vehicle linking to its page; the usual
// kind/category/scope line for everything else.
function MetaLine({ item }: { item: UiItem }) {
  if (item.kind === "reminder" && item.data.vehicle) {
    const vehicle = item.data.vehicle;
    const plate = formatPlate(vehicle.registration);
    const date = formatShortDate(item.data.next_occurrence_date ?? item.data.due_date);
    return (
      <>
        Reminder · {item.data.category?.name ?? "Driveway"} ·{" "}
        <Link className="rr-meta-link" href={`/driveway/${vehicle.vehicle_id}`}>
          {vehicleName(vehicle)}
          {plate ? ` (${plate})` : ""}
        </Link>
        {date ? ` · ${date}` : ""}
      </>
    );
  }
  return <>{kindScopeLabel(item)}</>;
}

function compareItems(a: UiItem, b: UiItem): number {
  const aDate = a.kind === "todo" ? a.data.due_date : a.data.next_occurrence_date ?? "";
  const bDate = b.kind === "todo" ? b.data.due_date : b.data.next_occurrence_date ?? "";
  if (aDate !== bDate) return aDate < bDate ? -1 : 1;
  const aTime = a.kind === "reminder" ? a.data.due_time : "";
  const bTime = b.kind === "reminder" ? b.data.due_time : "";
  if (aTime !== bTime) return aTime < bTime ? -1 : 1;
  return a.data.title.localeCompare(b.data.title);
}

function routineFrequencyLabel(routine: Routine): string {
  if (routine.repeat_unit === "daily") return "Daily";
  return `Every ${routine.interval_weeks === 1 ? "week" : `${routine.interval_weeks} weeks`}`;
}

// "Routine · Personal · Daily" / "Reminder · Household" — the kind/scope/
// frequency line every card shows, independent of *when* it's due (that's
// dueLine below, shown separately so a Today/Overdue card — whose section
// heading already says when — doesn't repeat itself).
function kindScopeLabel(item: UiItem): string {
  const kind = item.kind === "routine" ? "Routine" : item.kind === "reminder" ? "Reminder" : "To-do";
  const scopeLabel = item.data.scope === "household" ? "Household" : "Personal";
  const parts = [kind, scopeLabel];
  if (item.kind === "routine") parts.push(routineFrequencyLabel(item.data));
  if (item.kind === "reminder") parts.push(item.data.due_time.slice(0, 5));
  if (item.data.category) parts.splice(1, 0, item.data.category.name);
  return parts.join(" · ");
}

// "Tomorrow at 07:00" / "In 3 days" — reuses the same routineDueLabel this
// page already relied on for its due-date wording, never reimplementing the
// "how soon" calculation itself.
function dueLine(item: UiItem): string | null {
  const date = item.kind === "todo" ? item.data.due_date : item.data.next_occurrence_date;
  if (!date) return null;
  const dueLabel = routineDueLabel(date);
  const time = item.kind === "reminder" ? ` at ${item.data.due_time.slice(0, 5)}` : "";
  const suffix = dueCountdownSuffix(date);
  return `${dueLabel}${time}${suffix ? ` · ${suffix}` : ""}`;
}

function itemIcon(item: UiItem) {
  return item.kind === "routine" ? Repeat : item.kind === "reminder" ? Clock : ClipboardCheck;
}

function matchesSearch(item: UiItem, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return (
    item.data.title.toLowerCase().includes(needle) ||
    (item.data.description?.toLowerCase().includes(needle) ?? false) ||
    (item.data.category?.name.toLowerCase().includes(needle) ?? false)
  );
}

function categoryLabel(item: UiItem): string {
  return item.data.category?.name ?? "Uncategorised";
}

function categoryGroups(items: UiItem[]): Array<[string, UiItem[]]> {
  const groups = new Map<string, UiItem[]>();
  for (const item of items) {
    const label = categoryLabel(item);
    const group = groups.get(label) ?? [];
    group.push(item);
    groups.set(label, group);
  }
  return [...groups.entries()];
}

const NUDGE_CREATE_INTENTS = ["routine", "reminder", "todo"] as const;

export default function RoutinesRemindersPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { activeHome, activeHomeId } = useActiveHome();
  const canManageRoutines = activeHome?.capabilities.includes("household.manage_routines") ?? false;
  const canManageReminders = activeHome?.capabilities.includes("household.manage_reminders") ?? false;

  const initialType = searchParams?.get("type");
  const [typeTab, setTypeTab] = useState<TypeFilter>(
    initialType === "routines" || initialType === "reminders" || initialType === "todos" ? initialType : "all",
  );
  const [scopeTab, setScopeTab] = useState<RoutineScope>("personal");
  const [searchQuery, setSearchQuery] = useState("");
  const [filtersVisible, setFiltersVisible] = useState(true);
  const [selectedCategoryId, setSelectedCategoryId] = useState<string | null>(null);

  const [routines, setRoutines] = useState<Routine[]>([]);
  const [reminders, setReminders] = useState<Reminder[]>([]);
  const [todos, setTodos] = useState<Todo[]>([]);
  const [todoCategories, setTodoCategories] = useState<TodoCategory[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [householdRoutinesEnabled, setHouseholdRoutinesEnabled] = useState(false);
  const [nudgesEntitled, setNudgesEntitled] = useState<boolean | null>(null);
  const [moduleReleased, setModuleReleased] = useState<boolean | null>(null);

  const [showCreateMenu, setShowCreateMenu] = useState(false);
  const [formKind, setFormKind] = useState<"routine" | "reminder" | "todo" | null>(null);
  const [editingRoutine, setEditingRoutine] = useState<Routine | null>(null);
  const [editingReminder, setEditingReminder] = useState<Reminder | null>(null);
  const [editingTodo, setEditingTodo] = useState<Todo | null>(null);
  const [repeatUnit, setRepeatUnit] = useState<RoutineRepeatUnit>("weekly");
  const [weekInterval, setWeekInterval] = useState(1);

  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [categoryBusy, setCategoryBusy] = useState(false);
  const [showCategoryPicker, setShowCategoryPicker] = useState(false);
  const [showCategoryManager, setShowCategoryManager] = useState(false);
  const [editingCategoryId, setEditingCategoryId] = useState<string | null>(null);
  const [categoryDraft, setCategoryDraft] = useState("");
  const [planDeleteTarget, setPlanDeleteTarget] = useState<Reminder | null>(null);
  const [planDeleteBusy, setPlanDeleteBusy] = useState(false);

  const dismissMessage = useCallback(() => setMessage(""), []);

  const loadRoutines = useCallback(async () => {
    if (!activeHomeId) return;
    const response = await api.routines(activeHomeId);
    setRoutines(response.items);
    void syncWidgetSnapshot();
  }, [activeHomeId]);

  const loadReminders = useCallback(async () => {
    if (!activeHomeId) return;
    const response = await api.reminders(activeHomeId);
    setReminders(response.items);
    void syncWidgetSnapshot();
  }, [activeHomeId]);

  const loadTodos = useCallback(async () => {
    if (!activeHomeId) return;
    const [todoResponse, categoryResponse] = await Promise.all([
      api.todos(activeHomeId),
      api.todoCategories(activeHomeId),
    ]);
    setTodos(todoResponse.items);
    setTodoCategories(categoryResponse.items);
  }, [activeHomeId]);

  useEffect(() => {
    Promise.all([loadRoutines(), loadReminders(), loadTodos()]).catch((cause: Error) => setError(cause.message));
  }, [loadRoutines, loadReminders, loadTodos]);

  useEffect(() => {
    if (!activeHomeId) return;
    api
      .billingStatus(activeHomeId)
      .then((billing) => {
        setHouseholdRoutinesEnabled(billing.household_routines_enabled);
        setNudgesEntitled(billing.nudges_enabled);
      })
      .catch(() => {
        setHouseholdRoutinesEnabled(false);
        setNudgesEntitled(false);
      });
  }, [activeHomeId]);

  useEffect(() => {
    if (!activeHomeId) return;
    api
      .featureMatrix(activeHomeId)
      .then((matrix) =>
        setModuleReleased(matrix.features.some((row) => row.feature === "nudges" && row.enabled)),
      )
      .catch(() => setModuleReleased(false));
  }, [activeHomeId]);

  useEffect(() => {
    if (activeHomeId) api.members(activeHomeId).then(setMembers).catch(() => setMembers([]));
  }, [activeHomeId]);

  useEffect(() => {
    if (selectedCategoryId && !todoCategories.some((category) => category.id === selectedCategoryId)) {
      setSelectedCategoryId(null);
    }
  }, [selectedCategoryId, todoCategories]);

  function selectTypeTab(next: TypeFilter) {
    setTypeTab(next);
    const params = new URLSearchParams(searchParams?.toString());
    if (next === "all") params.delete("type");
    else params.set("type", next);
    const query = params.toString();
    router.replace(`/settings/routines-reminders${query ? `?${query}` : ""}`);
  }

  function closeForms() {
    setFormKind(null);
    setEditingRoutine(null);
    setEditingReminder(null);
    setEditingTodo(null);
    setShowCreateMenu(false);
    // A save error belongs to the editor it was shown in; dismissing the
    // editor discards the draft and the error with it.
    setError("");
  }

  function openNewRoutine() {
    setEditingRoutine(null);
    setEditingReminder(null);
    setRepeatUnit("weekly");
    setWeekInterval(1);
    setFormKind("routine");
    setShowCreateMenu(false);
    setError("");
  }

  function openNewReminder() {
    setEditingRoutine(null);
    setEditingReminder(null);
    setFormKind("reminder");
    setShowCreateMenu(false);
    setError("");
  }

  function openNewTodo() {
    setEditingRoutine(null);
    setEditingReminder(null);
    setEditingTodo(null);
    setFormKind("todo");
    setShowCreateMenu(false);
    setError("");
  }

  function openEditRoutine(routine: Routine) {
    setEditingRoutine(routine);
    setEditingReminder(null);
    setRepeatUnit(routine.repeat_unit);
    setWeekInterval(routine.interval_weeks);
    setFormKind("routine");
    setError("");
  }

  function openEditReminder(reminder: Reminder) {
    setEditingReminder(reminder);
    setEditingRoutine(null);
    setFormKind("reminder");
    setError("");
  }

  function openEditTodo(todo: Todo) {
    setEditingTodo(todo);
    setEditingRoutine(null);
    setEditingReminder(null);
    setFormKind("todo");
    setError("");
  }

  async function saveRoutine(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeHomeId) return;
    setBusy(true);
    setError("");
    setMessage("");
    const form = new FormData(event.currentTarget);
    const payload = {
      title: ((form.get("title") as string | null) ?? "").trim(),
      description: (form.get("description") as string) || null,
      scope: (form.get("scope") as RoutineScope | null) ?? "personal",
      interval_weeks: repeatUnit === "daily" ? 1 : Number(form.get("interval_weeks") ?? 1),
      repeat_unit: repeatUnit,
      week_anchor_date: (form.get("week_anchor_date") as string | null) ?? todayIso(),
      reminder_timing: (form.get("reminder_timing") as RoutineReminderTiming) ?? "evening_before",
      is_critical: form.get("is_critical") === "on",
      pinned: form.get("pinned") === "on",
      start_date: (form.get("start_date") as string | null) ?? todayIso(),
      end_date: (form.get("end_date") as string) || null,
      category_id: (form.get("category_id") as string) || null,
      member_ids: [],
    };
    try {
      if (editingRoutine) {
        await api.updateRoutine(activeHomeId, editingRoutine.id, {
          ...payload,
          enabled: editingRoutine.enabled,
          expected_updated_at: editingRoutine.updated_at,
        });
        setMessage("Routine updated.");
      } else {
        await api.createRoutine(activeHomeId, payload);
        setMessage("Routine created.");
      }
      closeForms();
      await loadRoutines();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveReminder(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeHomeId) return;
    setBusy(true);
    setError("");
    setMessage("");
    const form = new FormData(event.currentTarget);
    const scope = (form.get("scope") as RoutineScope | null) ?? "personal";
    const assignee = (form.get("assignee") as string) || "";
    const payload = {
      title: ((form.get("title") as string | null) ?? "").trim(),
      description: (form.get("description") as string) || null,
      scope,
      due_date: (form.get("due_date") as string | null) ?? todayIso(),
      due_time: ((form.get("due_time") as string | null) || "09:00") + ":00",
      repeat: (form.get("repeat") as ReminderRepeat | null) ?? "never",
      cadence: (form.get("cadence") as ReminderCadence | null) ?? "once",
      category_id: (form.get("category_id") as string) || null,
      member_ids: scope === "household" && assignee ? [assignee] : [],
    };
    try {
      if (editingReminder) {
        await api.updateReminder(activeHomeId, editingReminder.id, {
          ...payload,
          enabled: editingReminder.enabled,
          expected_updated_at: editingReminder.updated_at,
        });
        setMessage("Reminder updated.");
      } else {
        await api.createReminder(activeHomeId, payload);
        setMessage("Reminder created.");
      }
      closeForms();
      await loadReminders();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveTodo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeHomeId) return;
    setBusy(true);
    setError("");
    setMessage("");
    const form = new FormData(event.currentTarget);
    const scope = (form.get("scope") as RoutineScope | null) ?? "personal";
    const assignee = (form.get("assignee") as string) || "";
    const payload = {
      title: ((form.get("title") as string | null) ?? "").trim(),
      description: (form.get("description") as string) || null,
      scope,
      due_date: (form.get("due_date") as string | null) ?? todayIso(),
      category_id: (form.get("category_id") as string) || null,
      member_ids: scope === "household" && assignee ? [assignee] : [],
    };
    try {
      if (editingTodo) {
        await api.updateTodo(activeHomeId, editingTodo.id, {
          ...payload,
          expected_updated_at: editingTodo.updated_at,
        });
        setMessage("To-do updated.");
      } else {
        await api.createTodo(activeHomeId, payload);
        setMessage("To-do created.");
      }
      closeForms();
      await loadTodos();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function removeRoutine(routine: Routine) {
    if (!activeHomeId) return;
    if (!window.confirm(`Delete "${routine.title}"? This cannot be undone.`)) return;
    setError("");
    setMessage("");
    try {
      await api.deleteRoutine(activeHomeId, routine.id);
      setMessage("Routine deleted.");
      await loadRoutines();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  async function removeReminder(reminder: Reminder) {
    if (!activeHomeId) return;
    if (!window.confirm(`Delete "${reminder.title}"? This cannot be undone.`)) return;
    setError("");
    setMessage("");
    try {
      await api.deleteReminder(activeHomeId, reminder.id);
      setMessage("Reminder deleted.");
      await loadReminders();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  async function removeMotNudge(reminder: Reminder, whole: boolean) {
    if (!activeHomeId || !reminder.vehicle) return;
    setPlanDeleteBusy(true);
    setError("");
    setMessage("");
    try {
      if (whole) await api.deleteVehicleMotNudges(activeHomeId, reminder.vehicle.vehicle_id);
      else await api.deleteReminder(activeHomeId, reminder.id);
      setMessage(whole ? "MOT reminder plan removed." : "Reminder deleted.");
      setPlanDeleteTarget(null);
      await loadReminders();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setPlanDeleteBusy(false);
    }
  }

  async function removeTodo(todo: Todo) {
    if (!activeHomeId) return;
    if (!window.confirm(`Delete "${todo.title}"? This cannot be undone.`)) return;
    setMessage("");
    try {
      await api.deleteTodo(activeHomeId, todo.id);
      setMessage("To-do deleted.");
      await loadTodos();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  async function createTodoCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeHomeId || !categoryDraft.trim()) return;
    setCategoryBusy(true);
    setError("");
    setMessage("");
    try {
      await api.createTodoCategory(activeHomeId, categoryDraft.trim());
      setCategoryDraft("");
      setMessage("Category created.");
      await loadTodos();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setCategoryBusy(false);
    }
  }

  async function renameTodoCategory(category: TodoCategory) {
    if (!activeHomeId || !categoryDraft.trim() || categoryDraft.trim() === category.name) return;
    setCategoryBusy(true);
    setError("");
    setMessage("");
    try {
      await api.updateTodoCategory(activeHomeId, category.id, categoryDraft.trim(), category.updated_at);
      setEditingCategoryId(null);
      setCategoryDraft("");
      setMessage("Category updated.");
      await loadTodos();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setCategoryBusy(false);
    }
  }

  async function removeTodoCategory(category: TodoCategory) {
    if (!activeHomeId || !window.confirm(`Delete the "${category.name}" category? To-dos will be kept.`)) return;
    setMessage("");
    try {
      await api.deleteTodoCategory(activeHomeId, category.id);
      if (selectedCategoryId === category.id) setSelectedCategoryId(null);
      setMessage("Category deleted.");
      await loadTodos();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  // Completion dispatches to the correct source API by item kind — a Routine
  // occurrence-complete leaves future occurrences untouched, a one-off
  // Reminder complete stops it nagging for good, and a repeating Reminder
  // complete only closes the current occurrence. Nothing here reimplements
  // that semantics; it just calls the existing per-domain endpoint.
  async function toggleRoutine(routine: Routine) {
    if (!activeHomeId || !routine.next_occurrence_date) return;
    setError("");
    try {
      if (routine.completed_today) {
        await api.uncompleteRoutine(activeHomeId, routine.id, routine.next_occurrence_date);
      } else {
        await api.completeRoutine(activeHomeId, routine.id, routine.next_occurrence_date);
      }
      await loadRoutines();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  async function toggleReminder(reminder: Reminder) {
    if (!activeHomeId || !reminder.next_occurrence_date) return;
    const previous = reminders;
    setReminders((value) =>
      value.map((item) =>
        item.id === reminder.id ? { ...item, completed_today: !reminder.completed_today } : item,
      ),
    );
    setError("");
    try {
      if (reminder.completed_today) {
        await api.uncompleteReminder(activeHomeId, reminder.id, reminder.next_occurrence_date);
      } else {
        await api.completeReminder(activeHomeId, reminder.id, reminder.next_occurrence_date);
      }
      await loadReminders();
    } catch (cause) {
      setReminders(previous);
      setError((cause as Error).message);
    }
  }

  async function toggleTodo(todo: Todo) {
    if (!activeHomeId) return;
    try {
      await api.completeTodo(activeHomeId, todo.id, todo.completed_at === null);
      await loadTodos();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  function toggleItem(item: UiItem) {
    if (item.kind === "routine") void toggleRoutine(item.data);
    else if (item.kind === "reminder") void toggleReminder(item.data);
    else void toggleTodo(item.data);
  }

  const today = todayIso();

  const allItems: UiItem[] = useMemo(
    () => [
      ...routines.map((data): UiItem => ({ kind: "routine", id: `routine:${data.id}`, data })),
      ...reminders.map((data): UiItem => ({ kind: "reminder", id: `reminder:${data.id}`, data })),
      ...todos.map((data): UiItem => ({ kind: "todo", id: `todo:${data.id}`, data })),
    ],
    [routines, reminders, todos],
  );

  const scopeFiltered = useMemo(
    () => allItems.filter((item) => item.data.scope === scopeTab),
    [allItems, scopeTab],
  );

  const typeFiltered = useMemo(
    () =>
      scopeFiltered.filter((item) => {
        if (typeTab === "routines") return item.kind === "routine";
        if (typeTab === "reminders") return item.kind === "reminder";
        if (typeTab === "todos") return item.kind === "todo";
        return true;
      }),
    [scopeFiltered, typeTab],
  );

  const categoryFiltered = useMemo(
    () =>
      selectedCategoryId
        ? typeFiltered.filter((item) => item.data.category?.id === selectedCategoryId)
        : typeFiltered,
    [selectedCategoryId, typeFiltered],
  );

  // Desktop/tablet Categories panel (see rr-categories-panel below): a real
  // per-category count, derived from the same data already loaded for
  // filtering above — not a new endpoint, and not shown at all if it were
  // ever unavailable.
  const categoryCounts = useMemo(
    () =>
      new Map(
        todoCategories.map((category) => [
          category.id,
          allItems.filter((item) => item.data.category?.id === category.id).length,
        ]),
      ),
    [todoCategories, allItems],
  );

  // A system category (Driveway) is only listed once it holds something,
  // and is never offered when choosing a category by hand.
  const visibleCategories = useMemo(
    () => todoCategories.filter((category) => !category.system || (categoryCounts.get(category.id) ?? 0) > 0),
    [todoCategories, categoryCounts],
  );
  const assignableCategories = useMemo(() => todoCategories.filter((category) => !category.system), [todoCategories]);

  // Client-side only, on top of the type/scope filters above — the data is
  // already loaded in full for this Home, so there's no need for a backend
  // search endpoint here.
  const searchFiltered = useMemo(
    () => categoryFiltered.filter((item) => matchesSearch(item, searchQuery)),
    [categoryFiltered, searchQuery],
  );

  const sections = useMemo(() => {
    const groups: Record<Section, UiItem[]> = { overdue: [], today: [], upcoming: [], later: [], completed: [] };
    for (const item of searchFiltered) {
      const section = sectionFor(item, today);
      if (section) groups[section].push(item);
    }
    for (const key of Object.keys(groups) as Section[]) groups[key].sort(compareItems);
    return groups;
  }, [searchFiltered, today]);

  function openEditItem(item: UiItem) {
    if (isMotPlanNudge(item)) {
      router.push(`/driveway/${item.data.vehicle.vehicle_id}/mot/reminder?from=nudges`);
      return;
    }
    if (item.kind === "routine") openEditRoutine(item.data);
    else if (item.kind === "reminder") openEditReminder(item.data);
    else openEditTodo(item.data);
  }

  // Overdue / Today / Completed — the actionable cards: a completion
  // circle, an icon tile, title/meta, and (for anyone with manage rights)
  // a compact Edit/Delete strip along the bottom of the card.
  function renderCard(item: UiItem) {
    const canManage = item.kind === "routine" ? canManageRoutines : canManageReminders;
    const completed = item.kind === "todo" ? item.data.completed_at !== null : item.data.completed_today;
    const Icon = itemIcon(item);
    return (
      <article className="card rr-card" key={item.id}>
        <div className="rr-card-main">
          <button
            className="rr-row-check"
            type="button"
            aria-label={`${completed ? "Completed" : "Complete"} ${item.data.title}`}
            aria-pressed={completed}
            disabled={item.kind !== "todo" && !item.data.next_occurrence_date}
            onClick={() => toggleItem(item)}
          >
            <span className="rr-row-check-dot" aria-hidden="true" />
          </button>
          <span className="rr-card-icon" aria-hidden="true">
            <Icon size={20} />
          </span>
          <div className="rr-card-body">
            <strong className={`rr-card-title${completed ? " rr-row-done" : ""}`}>
              {item.data.title}
            </strong>
            {item.data.description && (
              <p className="text-wrap-anywhere">{item.data.description}</p>
            )}
            <small className="rr-card-meta">
              <MetaLine item={item} />
              {item.kind !== "todo" && !item.data.enabled ? " · Disabled" : ""}
            </small>
          </div>
        </div>
        {canManage && (
          <div className="rr-card-actions">
            <button type="button" className="rr-card-action" onClick={() => openEditItem(item)}>
              <Pencil size={14} aria-hidden="true" />
              Edit
            </button>
            <button
              type="button"
              className="rr-card-action rr-card-action-delete"
              onClick={() =>
                item.kind === "routine"
                  ? removeRoutine(item.data)
                  : isMotPlanNudge(item)
                    ? setPlanDeleteTarget(item.data)
                    : item.kind === "reminder"
                    ? removeReminder(item.data)
                    : removeTodo(item.data)
              }
            >
              <Trash2 size={14} aria-hidden="true" />
              Delete
            </button>
          </div>
        )}
      </article>
    );
  }

  // Upcoming — one visual step quieter: a single compact row, tap-to-edit
  // (same openEditItem the Edit button above uses, not a second flow)
  // rather than its own action strip, with a chevron affordance only when
  // there's actually something to tap into.
  // Called through Array.map by renderGroupedItems, so the eyebrow can't be
  // a second positional argument (map would pass the index there).
  function renderUpcomingCard(item: UiItem) {
    return renderCompactCard(item, "Upcoming");
  }

  function renderLaterCard(item: UiItem) {
    return renderCompactCard(item, "Later");
  }

  function renderCompactCard(item: UiItem, eyebrow: string) {
    const canManage = item.kind === "routine" ? canManageRoutines : canManageReminders;
    const Icon = itemIcon(item);
    const due = dueLine(item);
    const inner = (
      <>
        <span className="rr-upcoming-icon" aria-hidden="true">
          <Icon size={17} />
        </span>
        <span className="rr-upcoming-body">
          <span className="rr-upcoming-eyebrow">{eyebrow}</span>
          <strong className="rr-upcoming-title">{item.data.title}</strong>
          <small className="rr-upcoming-meta">
            <MetaLine item={item} />
            {item.kind !== "todo" && !item.data.enabled ? " · Disabled" : ""}
          </small>
          {due && (
            <span className="rr-upcoming-due">
              <Clock size={12} aria-hidden="true" />
              {due}
            </span>
          )}
        </span>
        {canManage && (
          <ChevronRight size={18} className="rr-upcoming-chevron" aria-hidden="true" />
        )}
      </>
    );
    if (!canManage) {
      return (
        <div className="rr-upcoming-card" key={item.id}>
          {inner}
        </div>
      );
    }
    if (item.kind === "reminder" && item.data.vehicle) {
      // The meta line links to the vehicle, and a link can not sit inside a
      // button, so this card edits through its own button instead.
      return (
        <div className="rr-upcoming-card rr-upcoming-card-split" key={item.id}>
          <span className="rr-upcoming-icon" aria-hidden="true">
            <Icon size={17} />
          </span>
          <span className="rr-upcoming-body">
            <span className="rr-upcoming-eyebrow">{eyebrow}</span>
            <strong className="rr-upcoming-title">{item.data.title}</strong>
            <small className="rr-upcoming-meta">
              <MetaLine item={item} />
              {!item.data.enabled ? " · Disabled" : ""}
            </small>
            {due && (
              <span className="rr-upcoming-due">
                <Clock size={12} aria-hidden="true" />
                {due}
              </span>
            )}
          </span>
          <button type="button" className="rr-upcoming-edit" aria-label={`Edit ${item.data.title}`} onClick={() => openEditItem(item)}>
            <ChevronRight size={18} className="rr-upcoming-chevron" aria-hidden="true" />
          </button>
        </div>
      );
    }
    return (
      <button
        type="button"
        className="rr-upcoming-card"
        key={item.id}
        onClick={() => openEditItem(item)}
      >
        {inner}
      </button>
    );
  }

  const sectionTitles: Record<Section, string> = {
    overdue: "Overdue",
    today: "Today",
    upcoming: "Upcoming",
    later: "Later",
    completed: "Completed",
  };

  function renderGroupedItems(items: UiItem[], renderItem: (item: UiItem) => ReactNode) {
    if (selectedCategoryId) return <div className="rr-card-list">{items.map(renderItem)}</div>;
    return (
      <div className="rr-category-groups">
        {categoryGroups(items).map(([name, group]) => (
          <div className="rr-category-group" key={name}>
            <div className="rr-category-heading">
              {group[0]?.data.category?.system ? <Car size={17} aria-hidden="true" /> : <Tag size={17} aria-hidden="true" />}
              <strong>{name}</strong>
              <span className="rr-category-heading-line" aria-hidden="true" />
              <span className="rr-category-heading-count">{group.length} {group.length === 1 ? "item" : "items"}</span>
            </div>
            <div className="rr-card-list">{group.sort(compareItems).map(renderItem)}</div>
          </div>
        ))}
      </div>
    );
  }

  const canManageAny = canManageRoutines || canManageReminders;
  useConsumerPrimaryAction(useMemo(() => ({
    label: "Add",
    enabled: moduleReleased === true && canManageAny && formKind === null,
    onActivate: () => setShowCreateMenu(true),
  }), [canManageAny, formKind, moduleReleased]));
  // The desktop header's Add menu (?create=routine|reminder|todo): opens the
  // same form as this page's own Quick add, under the same permissions.
  useCreateIntent(NUDGE_CREATE_INTENTS, moduleReleased === true && nudgesEntitled === true && formKind === null, (intent) => {
    if (intent === "routine" && canManageRoutines) openNewRoutine();
    else if (intent === "reminder" && canManageReminders) openNewReminder();
    else if (intent === "todo" && canManageReminders) openNewTodo();
  });
  const scopeWord = scopeTab === "household" ? "household" : "personal";
  const typeWord = typeTab === "all" ? "items" : typeTab === "todos" ? "to-dos" : typeTab;

  if (activeHomeId && moduleReleased === false) {
    return (
      <SettingsPage title="Nudges" hideHeading className="module-page">
        <div className="rr-page">
          <div className="page-heading">
            <div>
              <p className="eyebrow">Nudges</p>
              <h1>Nudges</h1>
            </div>
          </div>
          <p className="empty-mini">Nudges isn't available for this Home yet. Please check back soon.</p>
        </div>
      </SettingsPage>
    );
  }

  if (activeHomeId && nudgesEntitled === false) {
    return (
      <SettingsPage title="Nudges" hideHeading className="module-page">
        <div className="rr-page">
          <div className="page-heading">
            <div>
              <p className="eyebrow">Nudges</p>
              <h1>Nudges</h1>
            </div>
          </div>
          <FamilyUpsell
            title="Nudges"
            description="Keep track of routines, reminders and things to do — together. Included with Family."
          />
        </div>
      </SettingsPage>
    );
  }

  return (
    <SettingsPage title="Nudges" hideHeading className="module-page nudges-page">
      <div className="rr-page">
        <div className="rr-intro browser-module-header">
          <div className="rr-intro-text">
            <span className="rr-module-label">NUDGES</span>
            <h1>Nudges</h1>
            <p className="muted">Keep track without keeping it all in your head.</p>
          </div>
          <img
            className="rr-intro-art"
            src="/images/checklist_routine_loop_and_bell.png"
            alt=""
            aria-hidden="true"
            width={1280}
            height={1280}
          />
        </div>

        {/* While an editor is open its save error shows inside the sheet. */}
        {error && formKind === null && (
          <p className="notice error" role="alert">
            {error}
          </p>
        )}
        <Toast message={message} onDismiss={dismissMessage} />

      <div className="rr-layout">
        <div className="rr-main">
        <div className="rr-controls">
        <div className="rr-search-row">
          <div className="module-search calendar-search">
            <Search size={16} aria-hidden="true" />
            <input
              type="search"
              placeholder="Search nudges..."
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              aria-label="Search nudges"
            />
          </div>
          <button
            type="button"
            className="icon-button secondary"
            aria-pressed={filtersVisible}
            aria-label={filtersVisible ? "Hide filters" : "Show filters"}
            onClick={() => setFiltersVisible((value) => !value)}
          >
            <SlidersHorizontal size={17} aria-hidden="true" />
          </button>
        </div>

        {filtersVisible && (
          <>
            <div className="rr-segmented rr-segmented-type" role="group" aria-label="Filter by type">
              {(["all", "routines", "reminders", "todos"] as TypeFilter[]).map((value) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={typeTab === value}
                  className={`rr-segment${typeTab === value ? " rr-segment-active" : ""}`}
                  onClick={() => selectTypeTab(value)}
                >
                  {value === "all" ? "All" : value === "routines" ? "Routines" : value === "reminders" ? "Reminders" : "To-dos"}
                </button>
              ))}
            </div>

            <div className="rr-category-control-row" aria-label="To-do category filter">
              <button
                type="button"
                className="rr-category-filter-control"
                aria-haspopup="dialog"
                aria-expanded={showCategoryPicker}
                onClick={() => setShowCategoryPicker(true)}
              >
                <span>Category:</span>
                <strong>{todoCategories.find((category) => category.id === selectedCategoryId)?.name ?? "All categories"}</strong>
                <ChevronDown size={16} aria-hidden="true" />
              </button>
              {canManageReminders && (
                <button
                  type="button"
                  className="icon-button secondary rr-category-manage"
                  aria-label="Manage categories"
                  onClick={() => { setShowCategoryManager(true); setEditingCategoryId(null); setCategoryDraft(""); }}
                >
                  <Tag size={18} aria-hidden="true" />
                </button>
              )}
            </div>

            <div className="rr-segmented rr-segmented-scope" role="group" aria-label="Personal or household">
              <button
                type="button"
                aria-pressed={scopeTab === "personal"}
                className={`rr-segment${scopeTab === "personal" ? " rr-segment-active" : ""}`}
                onClick={() => setScopeTab("personal")}
              >
                <UserIcon size={16} aria-hidden="true" />
                Personal
              </button>
              <button
                type="button"
                aria-pressed={scopeTab === "household"}
                className={`rr-segment${scopeTab === "household" ? " rr-segment-active" : ""}`}
                onClick={() => setScopeTab("household")}
              >
                <HomeIcon size={16} aria-hidden="true" />
                Household
              </button>
            </div>
          </>
        )}
        </div>

        {(["overdue", "today"] as Section[]).map((section) =>
          sections[section].length > 0 ? (
            <section key={section}>
              <h2 className="rr-section-heading">{sectionTitles[section]}</h2>
              {renderGroupedItems(sections[section], renderCard)}
            </section>
          ) : null,
        )}

        {sections.upcoming.length > 0 && (
          <section>
            <h2 className="rr-section-heading">{sectionTitles.upcoming}</h2>
            {renderGroupedItems(sections.upcoming, renderUpcomingCard)}
          </section>
        )}

        {sections.completed.length > 0 && (
          <section>
            <h2 className="rr-section-heading">{sectionTitles.completed}</h2>
            {renderGroupedItems(sections.completed, renderCard)}
          </section>
        )}

        {sections.later.length > 0 && (
          <details className="rr-later" open={searchQuery.trim() ? true : undefined}>
            <summary className="rr-later-summary">
              <h2 className="rr-section-heading">{sectionTitles.later}</h2>
              <span className="rr-later-count">{sections.later.length}</span>
              <ChevronDown size={16} aria-hidden="true" />
            </summary>
            {renderGroupedItems(sections.later, renderLaterCard)}
          </details>
        )}

        {searchFiltered.length === 0 && allItems.length > 0 && (
          <div className="rr-empty">
            <span className="rr-empty-icon" aria-hidden="true">
              <CalendarCheck2 size={24} />
            </span>
            <h2>All caught up!</h2>
            <p>
              {searchQuery.trim()
                ? `No ${scopeWord} ${typeWord} match "${searchQuery.trim()}".`
                : `You have no more ${scopeWord} ${typeWord} scheduled.`}
            </p>
          </div>
        )}
        {allItems.length === 0 && (
          <div className="rr-empty">
            <span className="rr-empty-icon" aria-hidden="true">
              <CalendarCheck2 size={24} />
            </span>
            <h2>Nothing here yet</h2>
            <p>
              Create a Routine for something you do regularly, a Reminder for a timed prompt, or a To-do for a one-off action.
            </p>
          </div>
        )}
        </div>

        <aside className="rr-side" aria-label="Nudges tools">
          {canManageAny && (
            <section className="card details rr-side-card rr-quick-add">
              <h2>Quick add</h2>
              <div className="rr-quick-add-actions">
                {canManageRoutines && (
                  <button
                    type="button"
                    className="rr-quick-add-action rr-quick-add-action-routine"
                    onClick={openNewRoutine}
                  >
                    <span className="rr-quick-add-icon" aria-hidden="true"><Repeat size={17} /></span>
                    <span className="rr-quick-add-label">Add routine</span>
                    <ChevronRight size={16} aria-hidden="true" className="rr-quick-add-chevron" />
                  </button>
                )}
                {canManageReminders && (
                  <button
                    type="button"
                    className="rr-quick-add-action rr-quick-add-action-reminder"
                    onClick={openNewReminder}
                  >
                    <span className="rr-quick-add-icon" aria-hidden="true"><Clock size={17} /></span>
                    <span className="rr-quick-add-label">Add reminder</span>
                    <ChevronRight size={16} aria-hidden="true" className="rr-quick-add-chevron" />
                  </button>
                )}
                {canManageReminders && (
                  <button
                    type="button"
                    className="rr-quick-add-action rr-quick-add-action-todo"
                    onClick={openNewTodo}
                  >
                    <span className="rr-quick-add-icon" aria-hidden="true"><ClipboardCheck size={17} /></span>
                    <span className="rr-quick-add-label">Add to-do</span>
                    <ChevronRight size={16} aria-hidden="true" className="rr-quick-add-chevron" />
                  </button>
                )}
              </div>
            </section>
          )}

          <section className="card details rr-side-card rr-categories-panel">
            <div className="rr-categories-panel-heading">
              <h2>Categories</h2>
              {canManageReminders && (
                <button
                  type="button"
                  className="tertiary"
                  onClick={() => { setShowCategoryManager(true); setEditingCategoryId(null); setCategoryDraft(""); }}
                >
                  Manage
                </button>
              )}
            </div>
            {visibleCategories.length === 0 ? (
              <p className="quiet-state">No categories yet.</p>
            ) : (
              <ul className="rr-categories-panel-list">
                {visibleCategories.map((category) => (
                  <li key={category.id}>
                    <button
                      type="button"
                      className={`rr-categories-panel-row${selectedCategoryId === category.id ? " rr-category-option-active" : ""}`}
                      onClick={() =>
                        setSelectedCategoryId(selectedCategoryId === category.id ? null : category.id)
                      }
                    >
                      <span className="rr-category-name">
                        {category.system && <Car size={15} aria-hidden="true" />}
                        {category.name}
                      </span>
                      <span className="rr-categories-panel-count">{categoryCounts.get(category.id) ?? 0}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <Link
            className="card details rr-side-card rr-settings-panel rr-settings-link"
            href="/settings/notifications"
          >
            <span className="profile-settings-icon"><Bell size={19} aria-hidden="true" /></span>
            <span className="rr-settings-panel-copy">
              <strong>Nudge settings</strong>
              <small>Reminders, routines and your daily Nudge summary.</small>
            </span>
            <ChevronRight size={19} aria-hidden="true" />
          </Link>
        </aside>
      </div>

        {canManageAny && formKind === null && (
          <>
            {showCreateMenu && (
              <BottomSheet size="compact" title="Add" onDismiss={() => setShowCreateMenu(false)}>
                <nav className="sheet-menu" aria-label="Create">
                  {typeTab === "reminders" ? (
                    <>
                      {canManageReminders && (
                        <button
                          type="button"
                          className="sheet-menu-item"
                          onClick={openNewReminder}
                        >
                          New Reminder
                        </button>
                      )}
                      {canManageRoutines && (
                        <button type="button" className="sheet-menu-item" onClick={openNewRoutine}>
                          New Routine
                        </button>
                      )}
                    </>
                  ) : (
                    <>
                      {canManageRoutines && (
                        <button type="button" className="sheet-menu-item" onClick={openNewRoutine}>
                          New Routine
                        </button>
                      )}
                      {canManageReminders && (
                        <button
                          type="button"
                          className="sheet-menu-item"
                          onClick={openNewReminder}
                        >
                          New Reminder
                        </button>
                      )}
                      {canManageReminders && (
                        <button type="button" className="sheet-menu-item" onClick={openNewTodo}>
                          New To-do
                        </button>
                      )}
                    </>
                  )}
                </nav>
              </BottomSheet>
            )}
          </>
        )}
      </div>

      {planDeleteTarget && (
        <BottomSheet
          size="compact"
          title="Delete MOT reminder?"
          onDismiss={() => {
            if (!planDeleteBusy) setPlanDeleteTarget(null);
          }}
        >
          <p className="muted">
            “{planDeleteTarget.title}” is part of the MOT reminder plan for{" "}
            {planDeleteTarget.vehicle ? vehicleName(planDeleteTarget.vehicle) : "this vehicle"}.
          </p>
          <div className="sheet-actions sheet-actions-stacked">
            <button type="button" className="secondary" disabled={planDeleteBusy} onClick={() => void removeMotNudge(planDeleteTarget, false)}>
              Remove this reminder
            </button>
            <button type="button" className="danger" disabled={planDeleteBusy} onClick={() => void removeMotNudge(planDeleteTarget, true)}>
              Remove MOT reminder plan
            </button>
            <button type="button" className="tertiary" disabled={planDeleteBusy} onClick={() => setPlanDeleteTarget(null)}>
              Cancel
            </button>
          </div>
        </BottomSheet>
      )}

      {showCategoryPicker && (
        <BottomSheet size="compact" title="Choose category" onDismiss={() => setShowCategoryPicker(false)}>
          <div className="rr-category-picker" role="group" aria-label="Choose category">
            <button
              type="button"
              className={`rr-category-option${selectedCategoryId === null ? " rr-category-option-active" : ""}`}
              onClick={() => { setSelectedCategoryId(null); setShowCategoryPicker(false); }}
            >
              All categories
            </button>
            {visibleCategories.map((category) => (
              <button
                type="button"
                className={`rr-category-option${selectedCategoryId === category.id ? " rr-category-option-active" : ""}`}
                key={category.id}
                onClick={() => { setSelectedCategoryId(category.id); setShowCategoryPicker(false); }}
              >
                {category.system && <Car size={15} aria-hidden="true" />}
                {category.name}
              </button>
            ))}
          </div>
        </BottomSheet>
      )}

      {showCategoryManager && (
        <BottomSheet size="standard" title="Manage categories" onDismiss={() => setShowCategoryManager(false)}>
          <div className="rr-category-manager">
            <form className="rr-category-create" onSubmit={createTodoCategory}>
              <label>
                New category
                <input
                  value={editingCategoryId ? "" : categoryDraft}
                  disabled={Boolean(editingCategoryId) || categoryBusy}
                  onChange={(event) => setCategoryDraft(event.target.value)}
                  placeholder="Category name"
                  maxLength={80}
                />
              </label>
              <button type="submit" disabled={Boolean(editingCategoryId) || categoryBusy || !categoryDraft.trim()}>
                Add category
              </button>
            </form>
            <div className="rr-category-manager-list" aria-label="Existing categories">
              {visibleCategories.map((category) => category.system ? (
                <div className="rr-category-manager-row" key={category.id}>
                  <strong className="rr-category-name">
                    <Car size={15} aria-hidden="true" /> {category.name}
                  </strong>
                  <span className="muted rr-category-system-note">Managed by Driveway</span>
                </div>
              ) : (
                <div className="rr-category-manager-row" key={category.id}>
                  {editingCategoryId === category.id ? (
                    <input
                      aria-label={`Rename ${category.name}`}
                      value={categoryDraft}
                      disabled={categoryBusy}
                      onChange={(event) => setCategoryDraft(event.target.value)}
                      maxLength={80}
                    />
                  ) : (
                    <strong>{category.name}</strong>
                  )}
                  <div className="rr-category-manager-actions">
                    {editingCategoryId === category.id ? (
                      <>
                        <button type="button" disabled={categoryBusy || !categoryDraft.trim()} onClick={() => void renameTodoCategory(category)}>Save</button>
                        <button type="button" className="secondary" disabled={categoryBusy} onClick={() => { setEditingCategoryId(null); setCategoryDraft(""); }}>Cancel</button>
                      </>
                    ) : (
                      <>
                        <button type="button" className="secondary" onClick={() => { setEditingCategoryId(category.id); setCategoryDraft(category.name); }}>Rename</button>
                        <button type="button" className="secondary" onClick={() => void removeTodoCategory(category)}>Delete</button>
                      </>
                    )}
                  </div>
                </div>
              ))}
              {visibleCategories.length === 0 && <p className="muted">No categories yet.</p>}
            </div>
          </div>
        </BottomSheet>
      )}

      {formKind === "routine" && (
        (() => {
          const formId = `routine-form-${editingRoutine?.id ?? "new"}`;
          return (
        <FormSheet
          size="wide"
          title={editingRoutine ? "Edit routine" : "New routine"}
          onDismiss={closeForms}
          busy={busy}
          fullHeight="phone"
          primaryAction={<button type="submit" form={formId} disabled={busy}>{busy ? "Saving…" : "Save"}</button>}
        >
        <FormLayout id={formId} className="rr-form" key={editingRoutine?.id ?? "new-routine"} onSubmit={saveRoutine} noValidate={false}>
          {error && <p className="notice error" role="alert">{error}</p>}
          <FormSection title="Routine">
            <FormRow whenRoomy minColumnWidth="14rem">
              <FormField label="Title">
                {(control) => <input {...control} name="title" required maxLength={160} defaultValue={editingRoutine?.title ?? ""} />}
              </FormField>
              <FormField label="Description (optional)">
                {(control) => <input {...control} name="description" maxLength={1000} defaultValue={editingRoutine?.description ?? ""} />}
              </FormField>
            </FormRow>
          </FormSection>
          <FormSection title="Schedule" divider>
            <FormRow minColumnWidth="14rem">
              <FormField label="Who this is for">
                {(control) => (
                  <select
                    {...control}
                    name="scope"
                    defaultValue={editingRoutine?.scope ?? (householdRoutinesEnabled ? scopeTab : "personal")}
                  >
                    <option
                      value="household"
                      disabled={!householdRoutinesEnabled && editingRoutine?.scope !== "household"}
                    >
                      {SCOPE_LABELS.household}
                      {!householdRoutinesEnabled && editingRoutine?.scope !== "household" ? " (Family)" : ""}
                    </option>
                    <option value="personal">{SCOPE_LABELS.personal}</option>
                  </select>
                )}
              </FormField>
              <FormField label="Category (optional)">
                {(control) => (
                  <select {...control} name="category_id" defaultValue={editingRoutine?.category?.id ?? ""}>
                    <option value="">No category</option>
                    {assignableCategories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
                  </select>
                )}
              </FormField>
            </FormRow>
            {!householdRoutinesEnabled && (
              <FamilyUpsell
                title="Household routines"
                description="Available with MyKhaya Family — reminds everyone in the household, not just you."
              />
            )}
            <div className="routine-choice" role="group" aria-label="Repeat frequency">
              <span className="routine-choice-label">Repeat</span>
              {(["daily", "weekly"] as RoutineRepeatUnit[]).map((unit) => (
                <button
                  key={unit}
                  type="button"
                  aria-pressed={repeatUnit === unit}
                  className={repeatUnit === unit ? "toggle-active" : "secondary"}
                  onClick={() => setRepeatUnit(unit)}
                >
                  {unit === "daily" ? "Daily" : "Weekly"}
                </button>
              ))}
            </div>
            <FormRow minColumnWidth="10rem">
              {repeatUnit === "weekly" && (
                <FormField label="Every">
                  {(control) => (
                    <select
                      {...control}
                      name="interval_weeks"
                      value={weekInterval}
                      onChange={(event) => setWeekInterval(Number(event.target.value))}
                    >
                      <option value={1}>1 week</option>
                      <option value={2}>2 weeks</option>
                      <option value={3}>3 weeks</option>
                      <option value={4}>4 weeks</option>
                    </select>
                  )}
                </FormField>
              )}
              <FormField
                label={repeatUnit === "daily" ? "Start date" : "Anchor date"}
                hint={repeatUnit === "daily" ? "Repeats every day from this date." : "Choose a date when this routine occurs."}
              >
                {(control) => <input {...control} type="date" name="week_anchor_date" required defaultValue={editingRoutine?.week_anchor_date ?? todayIso()} />}
              </FormField>
            </FormRow>
            <FormRow whenRoomy minColumnWidth="17rem">
              <FormField label="Remind">
                {(control) => (
                  <select {...control} name="reminder_timing" defaultValue={editingRoutine?.reminder_timing ?? "evening_before"}>
                    <option value="evening_before">{TIMING_LABELS.evening_before}</option>
                    <option value="same_day">{TIMING_LABELS.same_day}</option>
                    <option value="both">{TIMING_LABELS.both}</option>
                  </select>
                )}
              </FormField>
              <FormRow minColumnWidth="10rem">
                <FormField label="Starts">
                  {(control) => <input {...control} type="date" name="start_date" required defaultValue={editingRoutine?.start_date ?? todayIso()} />}
                </FormField>
                <FormField label="Ends (optional)">
                  {(control) => <input {...control} type="date" name="end_date" defaultValue={editingRoutine?.end_date ?? ""} />}
                </FormField>
              </FormRow>
            </FormRow>
          </FormSection>
          <FormSection title="Notifications & Home" divider>
            <FormRow whenRoomy minColumnWidth="17rem">
              <label className="routine-setting">
                <input type="checkbox" name="is_critical" defaultChecked={editingRoutine?.is_critical ?? false} />
                <span>
                  <strong>Critical reminder</strong>
                  <small>Can bypass quiet hours for medication and other important routines.</small>
                </span>
              </label>
              <label className="routine-setting">
                <input type="checkbox" name="pinned" defaultChecked={editingRoutine?.pinned ?? false} />
                <span>
                  <strong>Pin to Home checklist</strong>
                  <small>Keep this routine visible on your Home screen.</small>
                </span>
              </label>
            </FormRow>
          </FormSection>
        </FormLayout>
        </FormSheet>
          );
        })()
      )}

      {formKind === "reminder" && (
        (() => {
          const formId = `reminder-form-${editingReminder?.id ?? "new"}`;
          return (
        <FormSheet
          size="wide"
          title={editingReminder ? "Edit reminder" : "New reminder"}
          onDismiss={closeForms}
          busy={busy}
          fullHeight="phone"
          primaryAction={<button type="submit" form={formId} disabled={busy}>{busy ? "Saving…" : "Save"}</button>}
        >
        <FormLayout id={formId} className="rr-form" key={editingReminder?.id ?? "new-reminder"} onSubmit={saveReminder} noValidate={false}>
          {error && <p className="notice error" role="alert">{error}</p>}
          <FormSection title="Reminder">
            <FormRow whenRoomy minColumnWidth="14rem">
              <FormField label="Title">
                {(control) => <input {...control} name="title" required maxLength={160} defaultValue={editingReminder?.title ?? ""} />}
              </FormField>
              <FormField label="Notes (optional)">
                {(control) => <input {...control} name="description" maxLength={1000} defaultValue={editingReminder?.description ?? ""} />}
              </FormField>
            </FormRow>
          </FormSection>
          <FormRow whenRoomy minColumnWidth="28rem" className="form-row-sections">
            <FormSection title="Who" divider>
              <FormField label="Scope">
                {(control) => (
                  <select {...control} name="scope" defaultValue={editingReminder?.scope ?? scopeTab}>
                    <option value="personal">Personal — only reminds you</option>
                    <option value="household">Household — reminds the home</option>
                  </select>
                )}
              </FormField>
              <FormRow minColumnWidth="14rem">
                <FormField label="Assign to (household only)">
                  {(control) => (
                    <select {...control} name="assignee" defaultValue={editingReminder?.member_ids[0] ?? ""}>
                      <option value="">Household / everyone</option>
                      {members.map((member) => (
                        <option key={member.user_id} value={member.user_id}>
                          {member.display_name}
                        </option>
                      ))}
                    </select>
                  )}
                </FormField>
                <FormField label="Category (optional)">
                  {(control) => (
                    <select
                      {...control}
                      name="category_id"
                      defaultValue={editingReminder?.category?.id ?? ""}
                      disabled={Boolean(editingReminder?.category?.system)}
                    >
                      {editingReminder?.category?.system && (
                        <option value={editingReminder.category.id}>{editingReminder.category.name}</option>
                      )}
                      <option value="">No category</option>
                      {assignableCategories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
                    </select>
                  )}
                </FormField>
              </FormRow>
            </FormSection>
            <FormSection title="When" divider>
              <FormRow minColumnWidth="10rem">
                <FormField label="Due date">
                  {(control) => <input {...control} type="date" name="due_date" required defaultValue={editingReminder?.due_date ?? today} />}
                </FormField>
                <FormField label="Due time">
                  {(control) => <input {...control} type="time" name="due_time" required defaultValue={editingReminder?.due_time.slice(0, 5) ?? "09:00"} />}
                </FormField>
              </FormRow>
              <FormRow minColumnWidth="14rem">
                <FormField label="Repeat">
                  {(control) => (
                    <select {...control} name="repeat" defaultValue={editingReminder?.repeat ?? "never"}>
                      <option value="never">{REPEAT_LABELS.never}</option>
                      <option value="daily">{REPEAT_LABELS.daily}</option>
                      <option value="weekly">{REPEAT_LABELS.weekly}</option>
                    </select>
                  )}
                </FormField>
                <FormField label="Remind">
                  {(control) => (
                    <select {...control} name="cadence" defaultValue={editingReminder?.cadence ?? "once"}>
                      <option value="once">{CADENCE_LABELS.once}</option>
                      <option value="hourly">{CADENCE_LABELS.hourly}</option>
                      <option value="daily">{CADENCE_LABELS.daily}</option>
                      <option value="weekly">{CADENCE_LABELS.weekly}</option>
                    </select>
                  )}
                </FormField>
              </FormRow>
            </FormSection>
          </FormRow>
        </FormLayout>
        </FormSheet>
          );
        })()
      )}

      {formKind === "todo" && (
        (() => {
          const formId = `todo-form-${editingTodo?.id ?? "new"}`;
          return (
        <FormSheet
          size="standard"
          title={editingTodo ? "Edit To-do" : "New To-do"}
          onDismiss={closeForms}
          busy={busy}
          primaryAction={<button type="submit" form={formId} disabled={busy}>{busy ? "Saving…" : "Save"}</button>}
        >
          <FormLayout id={formId} className="rr-form" key={editingTodo?.id ?? "new-todo"} onSubmit={saveTodo} noValidate={false}>
            {error && <p className="notice error" role="alert">{error}</p>}
            <FormSection title="To-do">
              <FormField label="Title">
                {(control) => <input {...control} name="title" required maxLength={160} defaultValue={editingTodo?.title ?? ""} />}
              </FormField>
              <FormField label="Notes (optional)">
                {(control) => <input {...control} name="description" maxLength={1000} defaultValue={editingTodo?.description ?? ""} />}
              </FormField>
            </FormSection>
            <FormSection title="When and who" divider>
              <FormRow minColumnWidth="14rem">
                <FormField label="Due date">
                  {(control) => <input {...control} type="date" name="due_date" required defaultValue={editingTodo?.due_date ?? today} />}
                </FormField>
                <FormField label="Scope">
                  {(control) => (
                    <select {...control} name="scope" defaultValue={editingTodo?.scope ?? scopeTab}>
                      <option value="personal">Personal — only you</option>
                      <option value="household">Household</option>
                    </select>
                  )}
                </FormField>
              </FormRow>
              <FormRow minColumnWidth="14rem">
                <FormField label="Category (optional)">
                  {(control) => (
                    <select {...control} name="category_id" defaultValue={editingTodo?.category?.id ?? ""}>
                      <option value="">No category</option>
                      {assignableCategories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
                    </select>
                  )}
                </FormField>
                <FormField label="Assign to (household only)">
                  {(control) => (
                    <select {...control} name="assignee" defaultValue={editingTodo?.member_ids[0] ?? ""}>
                      <option value="">Household / everyone</option>
                      {members.map((member) => <option key={member.user_id} value={member.user_id}>{member.display_name}</option>)}
                    </select>
                  )}
                </FormField>
              </FormRow>
            </FormSection>
          </FormLayout>
        </FormSheet>
          );
        })()
      )}
    </SettingsPage>
  );
}
