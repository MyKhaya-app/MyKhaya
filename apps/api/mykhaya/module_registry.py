from dataclasses import dataclass
from enum import StrEnum

from mykhaya.models import FeatureKey


class ReleaseState(StrEnum):
    core = "core"
    released = "released"
    beta = "beta"
    early_access = "early_access"
    internal = "internal"
    deprecated = "deprecated"
    hidden = "hidden"


@dataclass(frozen=True)
class ModuleDefinition:
    id: str
    name: str
    description: str
    category: str
    release_state: ReleaseState
    default_enabled: bool
    introduced_version: str | None
    dependencies: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    route: str | None = None
    # False for a module that is real, released infrastructure but is not a
    # Home-Admin-toggleable "module" in product terms — Notifications
    # (platform delivery infrastructure, never user-disableable) and External
    # sharing (a Calendar capability, not a standalone Home module). Their
    # FeatureFlag/FeatureOverride rows and is_feature_enabled() evaluation are
    # completely unaffected by this flag — it only controls whether the Home
    # Admin Module Management screen offers them as a toggle. Platform
    # Control Centre's global module/feature-flag controls are unaffected
    # (mykhaya.module_registry.feature_modules() is not filtered by this).
    home_admin_manageable: bool = True
    # False for a capability that belongs to individual people rather than to
    # a Home (personal app themes, ADR 0015): no per-Home FeatureOverride may
    # be written for it, by a Home Admin or by PCC's per-Home controls. It is
    # gated by the global FeatureFlag alone (features.platform_feature_enabled).
    home_override_allowed: bool = True

    @property
    def household_toggleable(self) -> bool:
        return self.release_state in {
            ReleaseState.released,
            ReleaseState.beta,
            ReleaseState.early_access,
        }


MODULES: tuple[ModuleDefinition, ...] = (
    ModuleDefinition(
        "dashboard",
        "Dashboard",
        "The starting point for each Home.",
        "Core",
        ReleaseState.core,
        True,
        "0.1.0",
        permissions=("members.view",),
        route="/home",
    ),
    ModuleDefinition(
        "household_members",
        "Household members",
        "Profiles, relationships, invitations and permissions.",
        "Core",
        ReleaseState.core,
        True,
        "0.1.0",
        permissions=("members.view", "members.invite", "members.manage_relationships"),
        route="/people",
    ),
    ModuleDefinition(
        "security",
        "Security",
        "Authentication, sessions, recovery and audit protection.",
        "Core",
        ReleaseState.core,
        True,
        "0.1.0",
        route="/settings/security",
    ),
    ModuleDefinition(
        FeatureKey.calendar.value,
        "Calendar",
        "Shared household events, appointments and schedules.",
        "Family",
        ReleaseState.released,
        False,
        "0.1.0",
        dependencies=("household_members",),
        permissions=(
            "calendar.view",
            "calendar.create",
            "calendar.edit_own",
            "calendar.edit_all",
        ),
        route="/calendar",
    ),
    ModuleDefinition(
        FeatureKey.tasks.value,
        "Tasks",
        "Shared household tasks.",
        "Family",
        ReleaseState.hidden,
        False,
        None,
        dependencies=("household_members",),
        route="/tasks",
    ),
    ModuleDefinition(
        FeatureKey.shopping.value,
        "Lists",
        "Shared household lists — groceries, packing, to-dos and more.",
        "Family",
        ReleaseState.released,
        False,
        "0.2.0",
        dependencies=("household_members",),
        permissions=("lists.view", "lists.manage"),
        route="/lists",
    ),
    ModuleDefinition(
        FeatureKey.meals.value,
        "Meal Plans",
        "Plan meals together, save family favourites and turn ingredients into shopping lists.",
        "Family",
        ReleaseState.released,
        False,
        "0.1.0",
        dependencies=("household_members",),
        permissions=("meals.view", "meals.manage"),
        route="/meal-plans",
    ),
    ModuleDefinition(
        FeatureKey.plans.value,
        "Plans",
        "Longer-term family plans.",
        "Family",
        ReleaseState.hidden,
        False,
        None,
        route="/plans",
    ),
    ModuleDefinition(
        FeatureKey.wish_lists.value,
        "Wishlists",
        "Gift ideas for birthdays and Christmas, shared with selected people without spoiling"
        " the surprise.",
        "Family",
        ReleaseState.released,
        False,
        "0.3.0",
        dependencies=("household_members",),
        permissions=("wishlists.view", "wishlists.manage"),
        route="/wish-lists",
    ),
    ModuleDefinition(
        FeatureKey.nudges.value,
        "Nudges",
        "Routines, reminders and things to do for the household.",
        "Family",
        ReleaseState.released,
        True,
        "0.5.0",
        dependencies=("household_members",),
        route="/settings/routines-reminders",
    ),
    ModuleDefinition(
        FeatureKey.budget.value,
        "Budget",
        "Plan personal spending, income and optional partner sharing.",
        "Personal",
        ReleaseState.released,
        False,
        "0.9.0",
        dependencies=(),
        permissions=(),
        route="/budget",
    ),
    ModuleDefinition(
        FeatureKey.driveway.value,
        "Driveway",
        "Vehicle management — tax/registration renewal, MOT/inspection, "
        "service history, insurance and documents.",
        "Family",
        ReleaseState.released,
        False,
        "0.10.0",
        dependencies=(),
        permissions=(),
        route="/driveway",
    ),
    ModuleDefinition(
        FeatureKey.notifications.value,
        "Notifications",
        "Push, email and in-app reminders — event reminders, daily briefings and "
        "household routines.",
        "Communication",
        ReleaseState.released,
        True,
        "0.1.0",
        route="/notifications",
        # Core platform delivery infrastructure, not a user-disableable
        # module — see docs/architecture/feature-flags.md. Home Admins
        # manage notification preferences at /settings/notifications
        # instead of toggling this off wholesale.
        home_admin_manageable=False,
    ),
    ModuleDefinition(
        FeatureKey.external_sharing.value,
        "External sharing",
        "Share a calendar with people outside the Home — grandparents, "
        "friends, other families — without adding them as a Home member.",
        "Experimental",
        ReleaseState.beta,
        False,
        "0.4.0",
        dependencies=("household_members", "calendar"),
        permissions=("sharing.external",),
        route="/calendar/calendars",
        # A Calendar capability, not a standalone Home module — reached via
        # Home calendars (/calendar/calendars), not a Module Management
        # toggle. Platform Control Centre's Beta rollout control is
        # unaffected (feature_modules() below).
        home_admin_manageable=False,
    ),
    ModuleDefinition(
        FeatureKey.support.value,
        "Support",
        "Report a bug, request support, or share feedback — MyKhaya's own "
        "lightweight support-ticket capability.",
        "Communication",
        ReleaseState.beta,
        False,
        "1.0.0",
        route="/help-support",
        # A per-user capability, not a Home module — a ticket belongs to its
        # requester, not a Home (Phase 2A decision 5), so there is nothing
        # for a Home Admin to toggle per-Home. Gated globally only, via
        # features.platform_feature_enabled(db, FeatureKey.support) — see
        # routers.support — rather than the per-Home
        # is_feature_enabled/require_feature path every other module uses.
        home_admin_manageable=False,
    ),
    ModuleDefinition(
        FeatureKey.app_themes.value,
        "App themes",
        "Optional personal seasonal themes. Classic MyKhaya is always the default; "
        "each registered theme also has its own switch and schedule.",
        "Personal",
        # Internal while the framework is built: Home Admins can never toggle
        # it (household_toggleable is False) and it is seeded disabled.
        ReleaseState.internal,
        False,
        # Not yet in a release; set when it first ships.
        None,
        # Belongs to each person, not to a Home (ADR 0015): never offered to
        # Home Admins and never overridden per Home.
        home_admin_manageable=False,
        home_override_allowed=False,
    ),
    ModuleDefinition(
        FeatureKey.location_search.value,
        "Location search",
        "Search for places and addresses in the Calendar location field. Manual "
        "location entry always remains available.",
        "Calendar",
        # Seeded disabled; the Owner enables it in PCC once the deployment and
        # private search provider are verified (docs/architecture/location-services.md).
        ReleaseState.internal,
        False,
        None,
        dependencies=("calendar",),
        route="/calendar",
        # A Calendar capability available on every Calendar-eligible plan
        # (decision D-4), not a separate Home module.
        home_admin_manageable=False,
    ),
)

MODULE_BY_ID = {module.id: module for module in MODULES}


def module_definition(module_id: str) -> ModuleDefinition:
    return MODULE_BY_ID[module_id]


def household_modules() -> tuple[ModuleDefinition, ...]:
    return tuple(module for module in MODULES if module.release_state != ReleaseState.hidden)


def feature_modules() -> tuple[ModuleDefinition, ...]:
    """Every FeatureKey-backed module Platform Control Centre's *global*
    catalogue may operate on — Notifications and External sharing are
    deliberately included here even though `home_admin_manageable=False`
    keeps them off the Home Admin screen (see that flag's own docstring):
    PCC's global rollout controls are a different, higher-authority surface
    than a Home Admin's per-Home module toggle.

    Hidden modules (Tasks, Plans — retired/not-yet-built, see ReleaseState)
    are deliberately EXCLUDED (Phase 3A): a hidden module already fails
    closed everywhere a customer could reach it (`is_feature_enabled`
    checks `release_state == hidden` first, before even consulting the
    platform FeatureFlag), so exposing it here as an ordinary editable
    catalogue entry could never actually enable it for a customer — it
    would only invite an operator to mistake a no-op toggle for a real
    release control. See `routers.platform.update_module`'s matching
    write-side guard, and household_modules()'s identical hidden exclusion
    for the Home Admin/consumer side of the registry."""
    return tuple(
        module
        for module in MODULES
        if module.id in {key.value for key in FeatureKey}
        and module.release_state != ReleaseState.hidden
    )
