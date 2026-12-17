import { useCallback, useEffect, useState } from "react";
import { api, when, type FaultOut, type State } from "../../api/client";
import { Card, Empty, FaultRow, Loading, STATE_WORDS } from "../../components/bits";
import { useLiveUpdates } from "../../live";

// A report prices itself and ends with the client agreeing the charge, so the
// first two columns are reports that never finished — not a queue of work. The
// office only has to touch them when pricing failed or the client said no.
const COLUMNS: { heading: string; states: State[]; hint: string }[] = [
  { heading: "To price by hand", states: ["reported", "declined"], hint: "Automatic pricing failed, or the client declined the charge." },
  { heading: "Unfinished reports", states: ["quoted"], hint: "The client saw the charge and has not agreed it. Nobody can be dispatched." },
  { heading: "To assign", states: ["accepted"], hint: "Approved. Pick a technician." },
  { heading: "On the job", states: ["assigned", "triaged", "reopened"], hint: "With a technician." },
  { heading: "To close", states: ["resolved"], hint: "Resolved on site. Closing issues the invoice." },
];

export function OfficeBoard() {
  const [faults, setFaults] = useState<FaultOut[] | null>(null);

  const load = useCallback(async () => {
    setFaults(await api.faults.list());
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // A transition made anywhere shows up here within a second.
  useLiveUpdates(load);

  if (!faults) return <Loading what="Fetching the board" />;

  return (
    <>
      <h2>Board</h2>
      <p className="lede">Live. Updates as technicians and clients act.</p>

      {COLUMNS.map((column) => {
        const rows = faults.filter((f) => column.states.includes(f.state));
        return (
          <div key={column.heading}>
            <h3 style={{ marginTop: 20 }}>
              {column.heading} {rows.length ? `(${rows.length})` : ""}
            </h3>
            {rows.length === 0 ? (
              <Card>
                <Empty>{column.hint}</Empty>
              </Card>
            ) : (
              <Card flush>
                {rows.map((fault) => (
                  <FaultRow
                    key={fault.id}
                    id={fault.id}
                    state={fault.state}
                    title={fault.description.slice(0, 70)}
                    meta={`${STATE_WORDS[fault.state]} · ${when(fault.created_at)}`}
                    to={`/faults/${fault.id}`}
                  />
                ))}
              </Card>
            )}
          </div>
        );
      })}
    </>
  );
}
