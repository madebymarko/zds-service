import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, money, type JobCardOut, type WeekOut } from "../api/client";
import { Card, Empty, Loading } from "../components/bits";
import { useLiveUpdates } from "../live";
import { useSession } from "../session";

function hours(minutes: number) {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}

function shift(isoDate: string, days: number) {
  const d = new Date(`${isoDate}T12:00:00`);
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

/**
 * Job cards, a week at a time: per-technician totals, then every card.
 * The worker writes each card when a fault is resolved or an installation filed.
 */
export function JobCards() {
  const { me } = useSession();
  const [of, setOf] = useState<string | undefined>(undefined);
  const [week, setWeek] = useState<WeekOut | null>(null);

  const load = useCallback(async () => setWeek(await api.jobCards.week(of)), [of]);
  useEffect(() => {
    void load();
  }, [load]);
  useLiveUpdates(load);

  if (!week) return <Loading what="Fetching job cards" />;

  return (
    <>
      <h2>Job cards</h2>
      <p className="lede">
        Week of {week.week_of}.{" "}
        {me?.role === "technician" ? "Your work." : "What each technician did, and for how long."}
      </p>
      <div className="segmented">
        <button className="quiet" onClick={() => setOf(shift(week.week_of, -7))}>
          ← Previous week
        </button>
        <button className="quiet" onClick={() => setOf(shift(week.week_of, 7))}>
          Next week →
        </button>
      </div>

      {week.technicians.length > 0 ? (
        <Card>
          <table className="week">
            <thead>
              <tr>
                <th>Technician</th>
                <th className="n">Faults</th>
                <th className="n">Installs</th>
                <th className="n">Time</th>
              </tr>
            </thead>
            <tbody>
              {week.technicians.map((row) => (
                <tr key={row.technician_id}>
                  <td>{row.technician_name}</td>
                  <td className="n">{row.faults}</td>
                  <td className="n">{row.installations}</td>
                  <td className="n">{hours(row.minutes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ) : null}

      {week.cards.length === 0 ? (
        <Card>
          <Empty>No job cards this week.</Empty>
        </Card>
      ) : (
        week.cards.map((card) => <JobCardView key={card.id} card={card} />)
      )}
    </>
  );
}

function JobCardView({ card }: { card: JobCardOut }) {
  const to =
    card.subject_kind === "installation"
      ? `/installations/${card.subject_id}`
      : `/faults/${card.subject_id}`;
  return (
    <Card>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
        <strong>
          {card.subject_kind === "installation" ? "Installation" : "Fault resolved"} ·{" "}
          {card.client_name}
        </strong>
        <span className="muted">{card.work_date}</span>
      </div>
      <div className="muted">
        {card.technician_name} · {hours(card.minutes_spent)}
      </div>
      <p className="card-text">{card.summary}</p>
      {card.parts.length > 0 ? (
        <ul className="plain">
          {card.parts.map((part, i) => (
            <li key={i}>
              {part.description} <span className="muted">· {money(part.amount, part.currency)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="muted" style={{ fontSize: 13 }}>
        {card.generator === "model" ? "Summarised by Claude" : "Written from the report"} ·{" "}
        <Link to={to}>Open the {card.subject_kind === "installation" ? "installation" : "fault"}</Link>
      </div>
    </Card>
  );
}
