import { useCallback, useEffect, useState } from "react";
import { api, when, type FaultOut, type State } from "../../api/client";
import { Card, Empty, FaultRow, Loading, STATE_WORDS } from "../../components/bits";
import { useLiveUpdates } from "../../live";

const COLUMNS: { heading: string; states: State[]; hint: string }[] = [
  { heading: "To quote", states: ["reported", "declined"], hint: "Nothing has been sent to the client yet." },
  { heading: "Awaiting the client", states: ["quoted"], hint: "Waiting on their approval. Nobody can be dispatched yet." },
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
