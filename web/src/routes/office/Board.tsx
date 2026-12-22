import { useCallback, useEffect, useState } from "react";
import { api, when, type FaultOut, type State } from "../../api/client";
import { Card, Empty, FaultRow, Loading, STATE_WORDS } from "../../components/bits";
import { useLiveUpdates } from "../../live";

// A logged fault is assigned as it arrives, so the first column is the
// exception: faults nobody with the skill was free to take.
const COLUMNS: { heading: string; states: State[]; hint: string }[] = [
  { heading: "Unassigned", states: ["reported"], hint: "No active technician had the skill. Assign one." },
  { heading: "Assigned", states: ["assigned"], hint: "Waiting for the technician to start. You can reassign." },
  { heading: "In progress", states: ["in_progress"], hint: "The technician is working. They close it with the invoice." },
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
