import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, when, type InstallationReportOut } from "../api/client";
import { Card, Empty, KIND_WORDS, Loading } from "../components/bits";
import { Stars } from "../components/Feedback";
import { useLiveUpdates } from "../live";
import { useSession } from "../session";

/** Installation reports: every one for the admin, their own for a technician. */
export function Installations() {
  const { me } = useSession();
  const navigate = useNavigate();
  const [reports, setReports] = useState<InstallationReportOut[] | null>(null);
  const load = useCallback(async () => setReports(await api.installations.list()), []);

  useEffect(() => {
    void load();
  }, [load]);
  useLiveUpdates(load);

  if (!reports) return <Loading what="Fetching installations" />;

  return (
    <>
      <h2>Installations</h2>
      <p className="lede">
        {me?.role === "technician"
          ? "The installation reports you have filed."
          : "Every installation report, newest first, with the client's rating."}
      </p>
      {me?.role === "technician" ? (
        <div className="actions" style={{ marginBottom: 12 }}>
          <button onClick={() => navigate("/install")}>File an installation report</button>
        </div>
      ) : null}
      {reports.length === 0 ? (
        <Card>
          <Empty>No installation reports yet.</Empty>
        </Card>
      ) : (
        <Card flush>
          {reports.map((report) => (
            <Link className="row" key={report.id} to={`/installations/${report.id}`}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                <span className="title">
                  {report.client_name} ·{" "}
                  {(report.systems ?? []).map((s) => KIND_WORDS[s.kind] ?? s.kind).join(", ")}
                </span>
                {report.rating ? <Stars rating={report.rating} /> : <span className="meta">Not rated</span>}
              </div>
              <div className="meta">
                {report.site_name} · {report.technician_name} · {report.installed_on}
                {report.enrolled_client ? " · new client" : ""} · filed {when(report.filed_at)}
              </div>
            </Link>
          ))}
        </Card>
      )}
    </>
  );
}
