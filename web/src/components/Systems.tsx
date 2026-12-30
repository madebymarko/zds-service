import type { Kind, SystemOut } from "../api/client";
import { KIND_WORDS, KINDS } from "./bits";

/** Tick the systems at a site. Kinds the site already has are shown, not offered. */
export function SystemsPicker({
  value,
  onChange,
  have = [],
  disabled,
}: {
  value: Kind[];
  onChange: (next: Kind[]) => void;
  have?: Kind[];
  disabled?: boolean;
}) {
  return (
    <div className="systems">
      {KINDS.map((kind) => {
        const owned = have.includes(kind);
        return (
          <label className="check" key={kind}>
            <input
              type="checkbox"
              disabled={disabled || owned}
              checked={owned || value.includes(kind)}
              onChange={(e) =>
                onChange(e.target.checked ? [...value, kind] : value.filter((k) => k !== kind))
              }
            />
            {KIND_WORDS[kind]}
            {owned ? <span className="muted"> · already listed</span> : null}
          </label>
        );
      })}
    </div>
  );
}

export function SystemList({
  systems,
  addedBy = "you",
}: {
  systems: SystemOut[];
  /** Who added a system ZDS did not install, as the reader would say it. */
  addedBy?: string;
}) {
  if (systems.length === 0) return <p className="muted">No systems yet.</p>;
  return (
    <ul className="plain">
      {systems.map((system) => (
        <li key={system.id}>
          <strong>{KIND_WORDS[system.kind] ?? system.kind}</strong>
          <span className="muted">
            {" · "}
            {system.source === "zds"
              ? `installed by ZDS${system.installed_on ? ` on ${system.installed_on}` : ""}`
              : `added by ${addedBy}`}
          </span>
        </li>
      ))}
    </ul>
  );
}
