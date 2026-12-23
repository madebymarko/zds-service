import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, when, type FeedbackListOut } from "../../api/client";
import { Card, Empty, Loading } from "../../components/bits";
import { Stars } from "../../components/Feedback";

const KINDS = ["cctv", "gate", "intercom", "alarm"] as const;

/** Every client's feedback, newest first, by technician and system type. */
export function OfficeFeedback() {
  const [technician, setTechnician] = useState("");
  const [kind, setKind] = useState("");
  const [data, setData] = useState<FeedbackListOut | null>(null);
  // Technicians to filter by: everyone who has been rated, kept across filtering.
  const [known, setKnown] = useState<Record<string, string>>({});

  useEffect(() => {
    setData(null);
    void api.feedback.list({ technician_id: technician, system_kind: kind }).then((list) => {
      setData(list);
      setKnown((current) => {
        const next = { ...current };
        for (const item of list.items) {
          if (item.technician_id) next[item.technician_id] = item.technician_name ?? "—";
        }
        return next;
      });
    });
  }, [technician, kind]);

  const technicians = useMemo(
    () => Object.entries(known).sort((a, b) => a[1].localeCompare(b[1])),
    [known],
  );

  return (
    <>
      <h2>Feedback</h2>
      <p className="lede">
        {data
          ? data.count === 0
            ? "None yet."
            : `${data.count} answer${data.count === 1 ? "" : "s"}, average ${data.average_rating?.toFixed(1)} out of 5. ${data.not_resolved} said not fixed.`
          : " "}
      </p>

      <div className="filters">
        <select
          aria-label="Technician"
          value={technician}
          onChange={(e) => setTechnician(e.target.value)}
        >
          <option value="">All technicians</option>
          {technicians.map(([id, name]) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </select>
        <select aria-label="System" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">All systems</option>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {k === "cctv" ? "CCTV" : k.charAt(0).toUpperCase() + k.slice(1)}
            </option>
          ))}
        </select>
      </div>

      {!data ? (
        <Loading what="Fetching feedback" />
      ) : data.items.length === 0 ? (
        <Card>
          <Empty>No feedback matches.</Empty>
        </Card>
      ) : (
        <Card flush>
          {data.items.map((item) => (
            <Link
              className="row"
              key={item.id}
              to={
                item.subject_kind === "installation"
                  ? `/installations/${item.subject_id}`
                  : `/faults/${item.subject_id}`
              }
            >
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                <span className="title">{item.client_name}</span>
                <Stars rating={item.rating} />
              </div>
              <div className="meta">
                {item.subject_kind === "installation" ? "Installation · " : ""}
                {item.resolved === false ? "Not fixed · " : ""}
                {item.system_kind ?? "—"} · {item.technician_name ?? "no technician"} ·{" "}
                {when(item.submitted_at)}
              </div>
              {item.comment ? <div className="meta">“{item.comment}”</div> : null}
            </Link>
          ))}
        </Card>
      )}
    </>
  );
}
