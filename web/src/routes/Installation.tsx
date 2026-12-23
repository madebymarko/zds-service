import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, api, when, type InstallationReportOut } from "../api/client";
import { Card, KIND_WORDS, Loading, Note } from "../components/bits";
import { RateInput, Stars } from "../components/Feedback";
import { useLiveUpdates } from "../live";
import { useSession } from "../session";

function minutes(m: number) {
  const h = Math.floor(m / 60);
  return h ? `${h} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`;
}

/** One installation report: what was installed, and the client's rating of it. */
export function InstallationPage() {
  const { id = "" } = useParams();
  const { me } = useSession();
  const [report, setReport] = useState<InstallationReportOut | null>(null);
  const [missing, setMissing] = useState(false);

  const load = useCallback(async () => {
    try {
      setReport(await api.installations.get(id));
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) setMissing(true);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);
  useLiveUpdates(load);

  if (missing) return <Note tone="bad">There is no such installation report.</Note>;
  if (!report) return <Loading what="Fetching the installation" />;

  const systems = (report.systems ?? []).map((s) => KIND_WORDS[s.kind] ?? s.kind).join(", ");

  return (
    <>
      <h2>Installation · {systems}</h2>
      <p className="lede">
        {report.site_name} · {report.client_name}
      </p>

      <Card>
        <dl className="facts">
          <dt>Installed</dt>
          <dd>{report.installed_on}</dd>
          <dt>Technician</dt>
          <dd>{report.technician_name}</dd>
          <dt>Address</dt>
          <dd>{report.address}</dd>
          <dt>Time on site</dt>
          <dd>{minutes(report.minutes_spent)}</dd>
          <dt>Filed</dt>
          <dd>{when(report.filed_at)}</dd>
          {me?.role !== "client" ? (
            <>
              <dt>Enrolled</dt>
              <dd>{report.enrolled_client ? "A new client, invited by email" : "An existing client"}</dd>
            </>
          ) : null}
        </dl>
        <h3>Work done</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{report.work_done}</p>
      </Card>

      {report.rating ? (
        <Card>
          <h3>{me?.role === "client" ? "Your rating" : "The client's rating"}</h3>
          <Stars rating={report.rating} />
          {report.comment ? (
            <p style={{ whiteSpace: "pre-wrap", margin: "10px 0 0" }}>{report.comment}</p>
          ) : null}
        </Card>
      ) : me?.role === "client" ? (
        <RateInstallation id={report.id} onGiven={load} />
      ) : (
        <Card>
          <p className="muted" style={{ margin: 0 }}>The client has not rated it yet.</p>
        </Card>
      )}

      {me?.role === "client" ? (
        <p className="muted">
          Something not working? <Link to="/report">Report a fault</Link>.
        </p>
      ) : null}
    </>
  );
}

function RateInstallation({ id, onGiven }: { id: string; onGiven: () => void }) {
  const [rating, setRating] = useState(0);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function send() {
    setBusy(true);
    setProblem(null);
    try {
      await api.installations.rate(id, rating, comment.trim() || null);
      onGiven();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <h3>How did the installation go?</h3>
      <RateInput rating={rating} onChange={setRating} />
      <label htmlFor="install-comment">Anything to add? (optional)</label>
      <textarea
        id="install-comment"
        style={{ minHeight: 70 }}
        value={comment}
        onChange={(e) => setComment(e.target.value)}
      />
      <div className="actions">
        <button disabled={busy || rating === 0} onClick={() => void send()}>
          {busy ? <span className="spin" /> : null} Send my rating
        </button>
      </div>
      {problem ? <Note tone="bad">{problem}</Note> : null}
    </Card>
  );
}
