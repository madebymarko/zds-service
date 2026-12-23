import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { State } from "../api/client";

/**
 * Neutral wording, for the admin board and the technician's list. The retired
 * states (quoted, accepted, declined, resolved) appear only in the history of
 * faults logged before Revision 2.
 */
export const STATE_WORDS: Record<State, string> = {
  reported: "Unassigned",
  assigned: "Assigned",
  in_progress: "In progress",
  // Stored as `closed`; the workflow calls it resolved, so that is what people read.
  closed: "Resolved",
  reopened: "Reopened",
  cancelled: "Cancelled",
  quoted: "Quoted",
  accepted: "Accepted",
  declined: "Declined",
  resolved: "Resolved",
};

/** The same states said to the client, in their terms. */
export const CLIENT_WORDS: Record<State, string> = {
  ...STATE_WORDS,
  reported: "Logged — finding a technician",
  assigned: "Technician assigned",
  in_progress: "Technician at work",
  closed: "Resolved — invoice issued",
  reopened: "Reopened — see the new report",
};

/**
 * The same states again, as things that *happened*, for the client's history
 * list. A heading says where a fault stands now; a history line says what was
 * done and by whom.
 */
export const CLIENT_EVENT_WORDS: Record<State, string> = {
  ...STATE_WORDS,
  reported: "You logged the fault",
  quoted: "We worked out the charge",
  accepted: "You agreed the charge",
  declined: "You declined the charge",
  assigned: "Technician assigned",
  in_progress: "Technician started work",
  resolved: "Fixed on site",
  closed: "Resolved — invoice issued",
  reopened: "You reopened it",
  cancelled: "Cancelled",
};

/** The four systems ZDS installs, in the order the app lists them. */
export const KINDS = ["cctv", "gate", "intercom", "alarm"] as const;

export const KIND_WORDS: Record<string, string> = {
  cctv: "CCTV",
  gate: "Gate motor",
  intercom: "Intercom",
  alarm: "Alarm system",
};

export function Pill({ state }: { state: State }) {
  return <span className={`pill ${state}`}>{STATE_WORDS[state].toLowerCase()}</span>;
}

export function Card({ children, flush }: { children: ReactNode; flush?: boolean }) {
  return <div className={flush ? "card flush" : "card"}>{children}</div>;
}

export function Note({
  tone = "plain",
  title,
  children,
}: {
  tone?: "plain" | "warn" | "good" | "bad";
  title?: string;
  children: ReactNode;
}) {
  return (
    <div className={`note ${tone}`}>
      {title ? <strong>{title}</strong> : null}
      {children}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="center">{children}</p>;
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <p className="center">
      <span className="spin" /> {what}…
    </p>
  );
}

export function FaultRow({
  id,
  state,
  title,
  meta,
  to,
}: {
  id: string;
  state: State;
  title: string;
  meta: string;
  to: string;
}) {
  return (
    <Link className="row" to={to} key={id}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
        <span className="title">{title}</span>
        <Pill state={state} />
      </div>
      <div className="meta">{meta}</div>
    </Link>
  );
}
