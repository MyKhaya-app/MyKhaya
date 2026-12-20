"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { Calendar, Home, Lock, MoreHorizontal, Users } from "lucide-react";
import type { Home as HomeRecord, PrincipalType, User } from "@mykhaya/shared-types";
import {
  primaryNavDestinationsFor,
  type FamilyAccessState,
  type PrimaryNavDestination,
  type ResolvedNavDestination,
} from "./primary-nav-destinations";
import { Logo } from "./logo";
import { Avatar } from "./avatar";
import { AccountMenu } from "./account-menu";
import { useThemePresentation } from "./themes/app-theme";
import { useWideDesktopShellActive } from "./use-desktop-shell";
import { useAroundHouseActions } from "./around-house-actions";
import { useDueNudgeCount } from "./use-due-nudge-count";
import { useSignOut } from "./use-sign-out";
import { relationshipLabels } from "./relationship-labels";

const ICONS: Record<PrimaryNavDestination["id"], typeof Home> = {
  home: Home,
  calendar: Calendar,
  family: Users,
  more: MoreHorizontal,
};

function isCurrent(path: string, href: string) {
  return path === href || path.startsWith(`${href}/`);
}

function NavLink({ item, path, current = isCurrent(path, item.href) }: { item: ResolvedNavDestination; path: string; current?: boolean }) {
  const { id, href, label, pending } = item;
  const Icon = ICONS[id];
  return (
    <Link
      href={href}
      className={`desktop-nav-link${current ? " active" : ""}${pending ? " nav-pending" : ""}`}
      aria-current={current ? "page" : undefined}
      aria-hidden={pending || undefined}
      tabIndex={pending ? -1 : undefined}
    >
      <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
      <span>{label}</span>
    </Link>
  );
}

/** The signed-in member at the foot of the desktop rail. Opens the same
 *  account menu as the header avatar does below 1280px. */
function MemberCard({ user, home }: { user: User | null; home: HomeRecord | null }) {
  const anchorRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const { signOut, signingOut, signOutError } = useSignOut();
  const role = home ? relationshipLabels[home.relationship] : null;
  return (
    <>
      <button
        ref={anchorRef}
        type="button"
        className="desktop-nav-member"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="true"
        aria-expanded={open}
        aria-label={`Open profile menu for ${user?.display_name ?? "your account"}`}
      >
        <Avatar id={user?.id ?? "?"} name={user?.display_name ?? "?"} avatarVersion={user?.avatar_version} size="sm" />
        <span className="desktop-nav-member-copy">
          <strong>{user?.display_name ?? "Your account"}</strong>
          {home && <small>{role ? `${role} · ${home.name}` : home.name}</small>}
        </span>
      </button>
      {open && (
        <AccountMenu
          anchorRef={anchorRef}
          placement="above"
          user={user}
          onClose={() => setOpen(false)}
          onSignOut={() => void signOut(() => setOpen(false))}
          signingOut={signingOut}
          signOutError={signOutError}
        />
      )}
    </>
  );
}

export function DesktopNav({
  principalType,
  familyAccess,
  user = null,
  activeHome = null,
}: {
  principalType?: PrincipalType;
  familyAccess?: FamilyAccessState;
  user?: User | null;
  activeHome?: HomeRecord | null;
}) {
  const items = primaryNavDestinationsFor(principalType, familyAccess);
  const path = usePathname();
  const { logoSrc } = useThemePresentation();
  // 1280px and wider in the browser: the rail also presents Around the house
  // (the dock is hidden there) and holds More and the signed-in member at
  // its foot. Below that, the rail is exactly the released one.
  const wide = useWideDesktopShellActive();
  const houseActions = useAroundHouseActions();
  const destinations = wide ? (houseActions ?? []).filter((action) => action.kind === "destination") : [];
  const nudges = destinations.find((action) => action.id === "nudges");
  const dueNudges = useDueNudgeCount(activeHome?.id, wide && Boolean(nudges) && !nudges?.locked);
  const more = items.find((item) => item.id === "more");
  // Nudges lives under /settings, which is More's page. In the rail, the
  // Around the house destination is the current one, never both.
  const houseCurrent = destinations.some((action) => isCurrent(path, action.href));

  return (
    <nav className={`desktop-nav${wide ? " desktop-nav-wide" : ""}`} aria-label="Primary navigation">
      <div className="desktop-nav-brand" aria-hidden="true">
        <span className="desktop-nav-brand-mark"><Logo compact src={logoSrc} /></span>
        <span>MyKhaya</span>
      </div>
      <div className="desktop-nav-links">
        {(wide ? items.filter((item) => item.id !== "more") : items).map((item) => (
          <NavLink key={item.href} item={item} path={path} />
        ))}
      </div>
      {destinations.length > 0 && (
        <div className="desktop-nav-group" role="group" aria-labelledby="desktop-nav-house-label">
          <p id="desktop-nav-house-label" className="desktop-nav-group-label">Around the house</p>
          <div className="desktop-nav-links">
            {destinations.map(({ id, href, label, Icon, locked }) => (
              <Link
                key={id}
                href={href}
                className={`desktop-nav-link${isCurrent(path, href) ? " active" : ""}`}
                aria-current={isCurrent(path, href) ? "page" : undefined}
              >
                <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
                <span>{label}</span>
                {locked && (
                  <span className="desktop-nav-lock">
                    <Lock size={13} aria-hidden="true" />
                    <span className="sr-only">, not in your plan</span>
                  </span>
                )}
                {id === "nudges" && dueNudges ? (
                  <span className="desktop-nav-count">
                    {dueNudges}
                    <span className="sr-only"> due today or tomorrow</span>
                  </span>
                ) : null}
              </Link>
            ))}
          </div>
        </div>
      )}
      {wide && (
        <div className="desktop-nav-foot">
          {more && (
            <div className="desktop-nav-links">
              <NavLink item={more} path={path} current={!houseCurrent && isCurrent(path, more.href)} />
            </div>
          )}
          <MemberCard user={user} home={activeHome} />
        </div>
      )}
    </nav>
  );
}
