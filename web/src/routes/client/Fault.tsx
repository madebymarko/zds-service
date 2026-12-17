import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  money,
  when,
  type FaultDetailOut,
  type InvoiceOut,
  type QuoteOut,
} from "../../api/client";
import {
  Card,
  Loading,
  Note,
  Pill,
  CLIENT_EVENT_WORDS,
  CLIENT_WORDS,
} from "../../components/bits";

export function ClientFault() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const [quote, setQuote] = useState<QuoteOut | null>(null);
  const [invoice, setInvoice] = useState<InvoiceOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [reopening, setReopening] = useState("");

  const load = useCallback(async () => {
    const detail = await api.faults.get(id);
    setFault(detail);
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

  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ flex: 1 }}>{CLIENT_WORDS[fault.state]}</h2>
        <Pill state={fault.state} />
      </div>
      <p className="lede">
        {fault.installation?.site_name} · reported {when(fault.created_at)}
      </p>

      <Card>
        <h3>What you told us</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{fault.description}</p>
      </Card>

      {fault.state === "quoted" && quote ? (
        <Card>
          {/*
            A fault sitting at `quoted` is an unfinished report: the client saw
            the charge during reporting and closed the app without answering.
            Same decision, same two buttons, said plainly.
          */}
          <h3>This report is not filed yet</h3>
          <p className="muted">
            We need you to agree the call-out charge first. Nobody is sent out before
            then.
          </p>
          <div className="total">
            <span>Call-out charge</span>
            <span className="amount">{money(quote.call_out_fee, quote.currency)}</span>
          </div>
          <Note tone="warn" title="What this depends on">
            {quote.warranty_condition_text}
          </Note>
          <div className="actions">
            <button
              className="good"
              disabled={busy}
              onClick={() => void act(() => api.quotes.accept(id))}
            >
              {busy ? <span className="spin" /> : null} I agree — report this fault
            </button>
            <button
              className="quiet"
              disabled={busy}
              onClick={() => void act(() => api.quotes.decline(id))}
            >
              {quote.call_out_fee > 0 ? "No, not at that price" : "Not now"}
            </button>
          </div>
        </Card>
      ) : null}

      {quote && fault.state !== "quoted" ? (
        <Card>
          <h3>Agreed charge</h3>
          <dl className="facts">
            <dt>Call-out</dt>
            <dd>{money(quote.call_out_fee, quote.currency)}</dd>
            <dt>Approved</dt>
            <dd>{when(quote.accepted_at)}</dd>
          </dl>
        </Card>
      ) : null}

      {invoice ? (
        <Card>
          <h3>Invoice</h3>
          <dl className="facts">
            <dt>Call-out</dt>
            <dd>{money(invoice.call_out_amount, invoice.currency)}</dd>
            <dt>Parts</dt>
            <dd>{money(invoice.parts_amount, invoice.currency)}</dd>
          </dl>
          <hr style={{ border: 0, borderTop: "1px solid var(--line)", margin: "12px 0" }} />
          <div className="total">
            <strong>Total</strong>
            <span className="amount">{money(invoice.total, invoice.currency)}</span>
          </div>
          <Note tone={invoice.warranty_applied ? "good" : "plain"} title="How this was reached">
            {invoice.reason_text}
          </Note>
        </Card>
      ) : null}

      {fault.state === "closed" ? (
        <Card>
          <h3>Still not right?</h3>
          <p className="muted">
            Reopening carries no second call-out charge. Any parts replaced are still
            charged.
          </p>
          <textarea
            value={reopening}
            onChange={(e) => setReopening(e.target.value)}
            placeholder="What is it doing now?"
          />
          <div className="actions">
            <button
              className="quiet"
              disabled={busy || reopening.trim().length < 3}
              onClick={() =>
                void act(async () => {
                  // Reopening files a *new* fault, and reporting ends with the
                  // charge — nil here, bar any part — so send the client to the
                  // child to agree it.
                  const child = await api.faults.reopen(id, reopening.trim());
                  navigate(`/faults/${child.id}`);
                })
              }
            >
              Reopen this fault
            </button>
          </div>
        </Card>
      ) : null}

      <Card>
        <h3>History</h3>
        <dl className="facts">
          {(fault.transitions ?? []).map((step, index) => (
            <div key={index} style={{ display: "contents" }}>
              <dt>{CLIENT_EVENT_WORDS[step.to_state]}</dt>
              <dd>{when(step.occurred_at)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
