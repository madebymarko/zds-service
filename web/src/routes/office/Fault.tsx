import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import {
  ApiError,
  api,
  money,
  when,
  type FaultDetailOut,
  type InvoiceOut,
  type PartOut,
  type QuoteOut,
} from "../../api/client";
import { Card, Loading, Note, Pill, STATE_WORDS } from "../../components/bits";

export function OfficeFault() {
  const { id = "" } = useParams();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const [quote, setQuote] = useState<QuoteOut | null>(null);
  const [invoice, setInvoice] = useState<InvoiceOut | null>(null);
  const [parts, setParts] = useState<PartOut[]>([]);
  const [technicians, setTechnicians] = useState<
    { id: string; name: string; open_jobs: number }[]
  >([]);
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    const detail = await api.faults.get(id);
    setFault(detail);
    setParts(await api.faults.parts(id));
    try {
      setQuote(await api.quotes.get(id));
    } catch {
      setQuote(null);
    }
    try {
      setInvoice(await api.invoices.forFault(id));
    } catch {
      setInvoice(null);
    }
    if (detail.state === "accepted" || detail.state === "reopened") {
      setTechnicians(await api.faults.technicians(id));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!fault) return <Loading what="Fetching the fault" />;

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

  const canQuote = fault.state === "reported" || fault.state === "declined";
  const canAssign = fault.state === "accepted" || fault.state === "reopened";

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
        <h3>Reported fault</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: "0 0 10px" }}>{fault.description}</p>
        <dl className="facts">
          <dt>Classification</dt>
          <dd>{fault.classification ?? "unclassified — quote by hand"}</dd>
          <dt>Commissioned</dt>
          <dd>{fault.installation?.installed_on ?? "—"}</dd>
          <dt>Technician</dt>
          <dd>{fault.assigned_to_name ?? "—"}</dd>
          {fault.parent_call_out_waived ? (
            <>
              <dt>Reopened</dt>
              <dd>no second call-out</dd>
            </>
          ) : null}
        </dl>
      </Card>

      {canQuote ? (
        <Card>
          <h3>Quote the call-out by hand</h3>
          <p className="muted">
            Reports normally price themselves, so a fault waiting here either failed
            automatic pricing or was declined by the client.
            The fee schedule version in force today is pinned to this quote, so a later
            fee change will not alter it.
          </p>
          <div className="actions">
            <button disabled={busy} onClick={() => void act(() => api.quotes.issue(id))}>
              {busy ? <span className="spin" /> : null} Send the quote to the client
            </button>
          </div>
        </Card>
      ) : null}

      {quote ? (
        <Card>
          <h3>Quote</h3>
          <dl className="facts">
            <dt>Call-out</dt>
            <dd>{money(quote.call_out_fee, quote.currency)}</dd>
            <dt>Fee version</dt>
            <dd>v{quote.fee_schedule_version} (pinned)</dd>
            <dt>Issued</dt>
            <dd>{when(quote.issued_at)}</dd>
            <dt>Accepted</dt>
            <dd>{quote.accepted_at ? when(quote.accepted_at) : "not yet"}</dd>
          </dl>
        </Card>
      ) : null}

      {canAssign ? (
        <Card>
          <h3>Assign a technician</h3>
          <select value={picked} onChange={(e) => setPicked(e.target.value)}>
            <option value="">Least loaded with the right skill</option>
            {technicians.map((tech) => (
              <option key={tech.id} value={tech.id}>
                {tech.name} — {tech.open_jobs} open
              </option>
            ))}
          </select>
          <div className="actions">
            <button
              disabled={busy}
              onClick={() => void act(() => api.faults.assign(id, picked || null))}
            >
              {busy ? <span className="spin" /> : null} Assign
            </button>
          </div>
        </Card>
      ) : null}

      {parts.length > 0 ? (
        <Card>
          <h3>Parts replaced</h3>
          <dl className="facts">
            {parts.map((part) => (
              <div key={part.id} style={{ display: "contents" }}>
                <dt>{part.description}</dt>
                <dd>{money(part.part_cost)}</dd>
              </div>
            ))}
          </dl>
          <Note tone="warn">
            A part was replaced, so this is equipment failure rather than workmanship. The
            warranty will not cover it.
          </Note>
        </Card>
      ) : null}

      {fault.state === "resolved" ? (
        <Card>
          <h3>Close and invoice</h3>
          <p className="muted">
            Closing settles the warranty from the parts logged and issues the invoice,
            with the reason recorded in full.
          </p>
          <div className="actions">
            <button
              className="good"
              disabled={busy}
              onClick={() => void act(() => api.jobs.close(id))}
            >
              {busy ? <span className="spin" /> : null} Close the job
            </button>
          </div>
        </Card>
      ) : null}

      {invoice ? (
        <Card>
          <h3>Invoice</h3>
          <div className="total">
            <strong>Total</strong>
            <span className="amount">{money(invoice.total, invoice.currency)}</span>
          </div>
          <Note tone={invoice.warranty_applied ? "good" : "plain"}>
            {invoice.reason_text}
          </Note>
          {!invoice.paid_at ? (
            <div className="actions">
              <button
                className="quiet"
                disabled={busy}
                onClick={() => void act(() => api.invoices.markPaid(invoice.id))}
              >
                Mark as paid
              </button>
            </div>
          ) : (
            <p className="muted">Paid {when(invoice.paid_at)}.</p>
          )}
        </Card>
      ) : null}

      {!["closed", "cancelled"].includes(fault.state) ? (
        <Card>
          <div className="actions">
            <button
              className="danger"
              disabled={busy}
              onClick={() => void act(() => api.faults.cancel(id))}
            >
              Cancel this fault
            </button>
          </div>
        </Card>
      ) : null}

      <Card>
        <h3>Audit</h3>
        <dl className="facts">
          {(fault.transitions ?? []).map((step, index) => (
            <div key={index} style={{ display: "contents" }}>
              <dt>
                {step.from_state ?? "new"} → {STATE_WORDS[step.to_state]}
              </dt>
              <dd>{when(step.occurred_at)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
