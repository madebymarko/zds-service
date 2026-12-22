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

  return (
    <>
      <h2>Your faults</h2>
      <p className="lede">Everything you have logged, newest first.</p>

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
              meta={`${CLIENT_WORDS[fault.state]} · logged ${when(fault.created_at)}`}
              to={`/faults/${fault.id}`}
            />
          ))}
        </Card>
      )}
    </>
  );
}
