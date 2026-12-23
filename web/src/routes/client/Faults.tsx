import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, when, type FaultOut, type InstallationReportOut } from "../../api/client";
import { Card, Empty, FaultRow, KIND_WORDS, Loading, CLIENT_WORDS } from "../../components/bits";

export function ClientFaults() {
  const [faults, setFaults] = useState<FaultOut[] | null>(null);
  const [installs, setInstalls] = useState<InstallationReportOut[]>([]);

  useEffect(() => {
    void api.faults.list().then(setFaults);
    void api.installations.list().then(setInstalls);
  }, []);

  const toRate = installs.filter((report) => !report.rating);

  if (!faults) return <Loading what="Fetching your faults" />;

  return (
    <>
      <h2>Your faults</h2>
      <p className="lede">Everything you have logged, newest first.</p>

      {toRate.length > 0 ? (
        <Card flush>
          {toRate.map((report) => (
            <Link key={report.id} className="row" to={`/installations/${report.id}`}>
              <span className="title">
                Rate your installation:{" "}
                {(report.systems ?? []).map((s) => KIND_WORDS[s.kind] ?? s.kind).join(", ")}
              </span>
              <span className="meta">
                {report.site_name} · installed {report.installed_on} by {report.technician_name}
              </span>
            </Link>
          ))}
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
              meta={`${CLIENT_WORDS[fault.state]} · logged ${when(fault.created_at)}`}
              to={`/faults/${fault.id}`}
            />
          ))}
        </Card>
      )}
    </>
  );
}
