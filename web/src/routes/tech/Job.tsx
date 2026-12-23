import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  when,
  type CloseDraftOut,
  type FaultDetailOut,
} from "../../api/client";
import { Card, Loading, Note, Pill, STATE_WORDS } from "../../components/bits";
import {
  InvoiceForm,
  draftFrom,
  startingFields,
  type InvoiceFields,
} from "../../components/InvoiceForm";
import { JobOutcome } from "../../components/JobOutcome";

/**
 * The job screen: start, then close with the resolution report and the invoice.
 *
 * Closing is one request (Revision 2, rule 2): what was found, how it was
 * resolved, the time spent, and the invoice the technician writes. The
 * technician sets the call-out (it starts at 0 on a return visit), and the time
 * spent starts at the minutes since Start. Both are editable.
 */
export function TechJob() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const [draft, setDraft] = useState<CloseDraftOut | null>(null);
  const [found, setFound] = useState("");
  const [resolution, setResolution] = useState("");
  const [minutes, setMinutes] = useState("");
  const [invoice, setInvoice] = useState<InvoiceFields | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    const loaded = await api.faults.get(id);
    setFault(loaded);
    if (loaded.state === "in_progress") {
      const starting = await api.jobs.closeDraft(id);
      setDraft(starting);
      setInvoice((current) => current ?? startingFields(starting.call_out));
      setMinutes((current) => current || String(starting.minutes_since_start ?? ""));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!fault) return <Loading what="Fetching the job" />;

  async function act(what: () => Promise<unknown>) {
    setBusy(true);
    setProblem(null);
    try {
      await what();
      await load();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  async function close() {
    if (!draft || !invoice) return;
    const minutesSpent = Number.parseInt(minutes, 10);
    if (found.trim().length < 3 || resolution.trim().length < 3) {
      setProblem("Say what you found and how you resolved it.");
      return;
    }
    if (!Number.isFinite(minutesSpent) || minutesSpent < 0) {
      setProblem("Time spent should be a number of minutes.");
      return;
    }
    const checked = draftFrom(invoice, draft.reopened);
    if ("problem" in checked) {
      setProblem(checked.problem);
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      const issued = await api.jobs.close(id, {
        found: found.trim(),
        resolution: resolution.trim(),
        minutes_spent: minutesSpent,
        invoice: checked.draft,
      });
      navigate(`/invoices/${issued.id}`);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ flex: 1 }}>{fault.client_name}</h2>
        <Pill state={fault.state} />
      </div>
      <p className="lede">
        {fault.installation?.kind} · {fault.installation?.site_name}
      </p>

      <Card>
        <h3>The fault</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: "0 0 10px" }}>{fault.description}</p>
        <dl className="facts">
          <dt>Classification</dt>
          <dd>{fault.classification ?? "unclassified"}</dd>
          <dt>Installed</dt>
          <dd>{fault.installation?.installed_on ?? "—"}</dd>
          <dt>Address</dt>
          <dd style={{ textAlign: "right" }}>{fault.installation?.address}</dd>
        </dl>
      </Card>

      {fault.state === "assigned" ? (
        <Card>
          <h3>Starting work?</h3>
          <div className="actions">
            <button disabled={busy} onClick={() => void act(() => api.jobs.start(id))}>
              {busy ? <span className="spin" /> : null} Start this job
            </button>
          </div>
        </Card>
      ) : null}

      {fault.state === "in_progress" && draft && invoice ? (
        <>
          <Card>
            <h3>Resolution report</h3>
            <label htmlFor="found">What you found</label>
            <textarea
              id="found"
              value={found}
              disabled={busy}
              placeholder="The gate motor hummed but did not move; the capacitor had failed."
              onChange={(e) => setFound(e.target.value)}
            />
            <label htmlFor="resolution">How you resolved it</label>
            <textarea
              id="resolution"
              value={resolution}
              disabled={busy}
              placeholder="Replaced the capacitor and tested ten open-close cycles."
              onChange={(e) => setResolution(e.target.value)}
            />
            <label htmlFor="minutes">Time spent (minutes)</label>
            <input
              id="minutes"
              inputMode="numeric"
              value={minutes}
              disabled={busy}
              onChange={(e) => setMinutes(e.target.value.replace(/[^0-9]/g, ""))}
            />
          </Card>

          <Card>
            <h3>Invoice</h3>
            <InvoiceForm
              fields={invoice}
              onChange={setInvoice}
              returnVisit={draft.reopened}
              currency={draft.currency}
              disabled={busy}
            />
            <p className="muted">
              This marks the fault resolved and sends the invoice to the client and the
              admin. It cannot be edited afterwards; the admin can void and reissue it.
            </p>
            <div className="actions">
              <button className="good" disabled={busy} onClick={() => void close()}>
                {busy ? <span className="spin" /> : null} Mark resolved and send the invoice
              </button>
            </div>
          </Card>
        </>
      ) : null}

      {fault.state !== "in_progress" ? <JobOutcome faultId={id} state={fault.state} /> : null}

      <Card>
        <h3>History</h3>
        <dl className="facts">
          {(fault.transitions ?? []).map((step, index) => (
            <div key={index} style={{ display: "contents" }}>
              <dt>{STATE_WORDS[step.to_state]}</dt>
              <dd>{when(step.occurred_at)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
