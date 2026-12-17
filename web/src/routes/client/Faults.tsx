import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, when, type FaultOut } from "../../api/client";
import { Card, Empty, FaultRow, Loading, CLIENT_WORDS } from "../../components/bits";

export function ClientFaults() {
  const [faults, setFaults] = useState<FaultOut[] | null>(null);

  useEffect(() => {
    void api.faults.list().then(setFaults);
  }, []);

  if (!faults) return <Loading what="Fetching your faults" />;

  const waiting = faults.filter((f) => f.state === "quoted");

  return (
    <>
      <h2>Your faults</h2>
      <p className="lede">Everything you have reported, newest first.</p>

      {waiting.length > 0 ? (
        <Card>
          <h3>Waiting for your approval</h3>
          <p className="muted">
            {waiting.length === 1 ? "A quote needs" : `${waiting.length} quotes need`} your
            approval before we can send anyone out.
          </p>
          <div className="actions">
            <Link className="btn" to={`/faults/${waiting[0]!.id}`}>
              Review the charge
            </Link>
          </div>
        </Card>
      ) : null}

      {faults.length === 0 ? (
        <Card>
          <Empty>
            Nothing reported yet.
            <br />
            <Link to="/report">Report a fault</Link>
          </Empty>
        </Card>
      ) : (
        <Card flush>
          {faults.map((fault) => (
            <FaultRow
              key={fault.id}
              id={fault.id}
              state={fault.state}
              title={fault.description.slice(0, 70)}
              meta={`${CLIENT_WORDS[fault.state]} · reported ${when(fault.created_at)}`}
              to={`/faults/${fault.id}`}
            />
          ))}
        </Card>
      )}
    </>
  );
}
