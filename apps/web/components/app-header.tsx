"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { ChevronDown, LogOut, Settings, Shield, User as UserIcon } from "lucide-react";
import type { Home, User } from "@mykhaya/shared-types";
import { AccountMenu, maskEmail } from "./account-menu";
import { Logo } from "./logo";
import { Avatar } from "./avatar";
import { BottomSheet } from "./bottom-sheet";
import { useThemePresentation } from "./themes/app-theme";
import { useDesktopShellActive, useWideDesktopShellActive } from "./use-desktop-shell";
import { useSignOut } from "./use-sign-out";
import { useAroundHouseActions } from "./around-house-actions";
import { HeaderAddMenu, headerAddItemsFor } from "./header-add-menu";
import { NotificationBell, NotificationTray } from "./notification-tray";

export function AppHeader({
  user,
  homes,
  activeHome,
  onSwitchHome,
  flush = false,
}: {
  user: User | null;
  homes: Home[];
  activeHome: Home | null;
  onSwitchHome: (homeId: string) => void;
  flush?: boolean;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const avatarRef = useRef<HTMLButtonElement>(null);
  const desktopShellActive = useDesktopShellActive();
  // 1280px and wider in the browser: the header gains the Add menu, and the
  // profile moves to the rail's member card (the avatar is hidden in CSS).
  const wideDesktopShell = useWideDesktopShellActive();
  const houseActions = useAroundHouseActions();
  const addItems = wideDesktopShell && houseActions && activeHome ? headerAddItemsFor(houseActions, activeHome) : [];
  const { signOut, signingOut, signOutError } = useSignOut();
  // Branding slots only (mark + decorative watermark). Classic draws the
  // original HeaderBotanical and MyKhaya mark exactly as before.
  // A theme may also give the header a decorative background class (First
  // Snow); Classic gives none.
  const { HeaderDecoration, logoSrc, greenFieldClass } = useThemePresentation();

  function logout() {
    void signOut(() => setMenuOpen(false));
  }

  return (
    <header className={`app-header${flush ? " app-header-flush" : ""}${greenFieldClass ? ` ${greenFieldClass}` : ""}`}>
      <HeaderDecoration />
      <Link className="app-header-logo" href="/home" aria-label="Go to Home">
        <Logo compact src={logoSrc} />
      </Link>
      <button
        type="button"
        className="app-header-home"
        onClick={() => homes.length > 1 && setSwitcherOpen(true)}
        aria-haspopup={homes.length > 1 ? "dialog" : undefined}
      >
        <span>{activeHome?.name ?? "Your Home"}</span>
        {homes.length > 1 && <ChevronDown size={17} aria-hidden="true" />}
      </button>
      <div className="app-header-actions">
        {addItems.length > 0 && <HeaderAddMenu items={addItems} />}
        {user ? <NotificationBell onOpen={() => setNotificationsOpen(true)} /> : null}
        <button
          ref={avatarRef}
          type="button"
          className="app-header-avatar"
          onClick={() => setMenuOpen((open) => !open)}
          aria-label="Open profile menu"
          aria-haspopup="true"
          aria-expanded={menuOpen}
        >
          <Avatar
            id={user?.id ?? "?"}
            name={user?.display_name ?? "?"}
            avatarVersion={user?.avatar_version}
            size="md"
          />
        </button>
      </div>

      {notificationsOpen && <NotificationTray onDismiss={() => setNotificationsOpen(false)} />}

      {menuOpen && desktopShellActive && (
        <AccountMenu
          anchorRef={avatarRef}
          user={user}
          onClose={() => setMenuOpen(false)}
          onSignOut={logout}
          signingOut={signingOut}
          signOutError={signOutError}
        />
      )}

      {menuOpen && !desktopShellActive && (
        <BottomSheet size="compact" title="Profile" onDismiss={() => setMenuOpen(false)}>
          <p className="muted" style={{ marginTop: 0 }}>
            {user?.display_name}
            {user?.email && (
              <>
                <br />
                <small>{maskEmail(user.email)}</small>
              </>
            )}
          </p>
          <nav className="sheet-menu">
            <Link href="/settings/profile" className="sheet-menu-item">
              <UserIcon size={20} aria-hidden="true" />
              Profile
            </Link>
            <Link href="/settings" className="sheet-menu-item">
              <Settings size={20} aria-hidden="true" />
              Settings
            </Link>
            <Link href="/settings/security" className="sheet-menu-item">
              <Shield size={20} aria-hidden="true" />
              Security
            </Link>
            <button type="button" className="sheet-menu-item danger" onClick={logout} disabled={signingOut}>
              <LogOut size={20} aria-hidden="true" />
              {signingOut ? "Signing out…" : "Sign out"}
            </button>
          </nav>
          {signOutError && (
            <p className="notice error" role="alert">
              {signOutError}
            </p>
          )}
        </BottomSheet>
      )}

      {switcherOpen && (
        <BottomSheet size="compact" title="Switch Home" onDismiss={() => setSwitcherOpen(false)}>
          <nav className="sheet-menu">
            {homes.map((home) => (
              <button
                key={home.id}
                type="button"
                className="sheet-menu-item"
                onClick={() => {
                  onSwitchHome(home.id);
                  setSwitcherOpen(false);
                }}
              >
                {home.name}
                {home.id === activeHome?.id && <span className="muted">Current</span>}
              </button>
            ))}
          </nav>
        </BottomSheet>
      )}
    </header>
  );
}
