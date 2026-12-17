import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { State } from "../api/client";

/** Neutral wording, for the office board and the technician's list. */
export const STATE_WORDS: Record<State, string> = {
  reported: "Reported",
  quoted: "Quoted",
  accepted: "Accepted",
  declined: "Declined",
  assigned: "Assigned",
  triaged: "On site",
  resolved: "Resolved",
  closed: "Closed",
  reopened: "Reopened",
  cancelled: "Cancelled",
};

/**
 * The same states said to the client, in their terms. "Awaiting your approval"
 * is true for them and wrong for the office, so the two are kept apart.
 */
export const CLIENT_WORDS: Record<State, string> = {
  ...STATE_WORDS,
  quoted: "Awaiting your approval",
  accepted: "Approved — technician to be sent",
  assigned: "Technician assigned",
  triaged: "Technician on site",
  closed: "Closed — invoice issued",
};

export function Pill({ state }: { state: State }) {
  return <span className={`pill ${state}`}>{state}</span>;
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
