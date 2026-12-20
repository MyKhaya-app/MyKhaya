"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { House, Lock } from "lucide-react";
import { useAroundHouseActions } from "./around-house-actions";

function QuickAction({
  href,
  label,
  icon,
  locked = false,
}: {
  href: string;
  label: string;
  icon: React.ReactNode;
  locked?: boolean;
}) {
  return (
    <Link className={`around-house-dock-action${locked ? " quick-action-locked" : ""}`} href={href}>
      {locked && (
        <span className="quick-action-lock" aria-hidden="true">
          <Lock size={11} />
        </span>
      )}
      {icon}
      {label}
    </Link>
  );
}

export function AroundHouseDock() {
  const [dockElement, setDockElement] = useState<HTMLElement | null>(null);
  const actions = useAroundHouseActions();

  // The dock floats over the page, which reserves its rendered height
  // (styles.css, .app-main) so the end of a page can scroll clear of it. Its
  // height depends on the entitled shortcuts and how they wrap, so it is
  // measured rather than assumed. Hidden (phone widths), it measures 0.
  useEffect(() => {
    const shell = dockElement?.parentElement;
    if (!dockElement || !shell) return;
    const update = () => shell.style.setProperty("--around-house-dock-height", `${dockElement.offsetHeight}px`);
    update();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(dockElement);
    return () => {
      observer?.disconnect();
      shell.style.removeProperty("--around-house-dock-height");
    };
  }, [dockElement]);

  // Unresolved or failed Home/feature state renders nothing: the dock never
  // shows dead shortcuts while the current Home's access loads. (It floats
  // above the page, so an absent dock reserves no layout.) The shortcuts and
  // their rules come from the one shared definition the desktop rail and
  // header Add menu also render (around-house-actions.ts).
  if (!actions) return null;
  if (actions.length === 0) return null;

  return (
    <aside ref={setDockElement} className="around-house-dock" aria-label="Around the house">
      <div className="around-house-dock-heading">
        <span className="around-house-dock-icon" aria-hidden="true">
          <House size={18} />
        </span>
        <h2>Around the house</h2>
      </div>
      <nav className="around-house-dock-actions" aria-label="Household shortcuts">
        {actions.map(({ id, href, label, Icon, locked }) => (
          <QuickAction key={id} href={href} label={label} locked={locked} icon={<Icon size={19} aria-hidden="true" />} />
        ))}
      </nav>
    </aside>
  );
}
