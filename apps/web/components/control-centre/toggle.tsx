import type { ChangeEvent } from "react";

/** Compact accessible switch for boolean PCC settings. */
export function CcToggle({
  label,
  name,
  defaultChecked,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  name: string;
  defaultChecked?: boolean;
  /** Controlled state, for pages that keep a draft; omit to stay uncontrolled. */
  checked?: boolean;
  disabled?: boolean;
  onChange?: (event: ChangeEvent<HTMLInputElement>) => void;
}) {
  return (
    <label className="cc-toggle">
      <span>{label}</span>
      <input
        type="checkbox"
        name={name}
        {...(checked === undefined ? { defaultChecked } : { checked })}
        disabled={disabled}
        onChange={onChange}
      />
      <span className="cc-toggle-track" aria-hidden="true"><span className="cc-toggle-thumb" /></span>
    </label>
  );
}
