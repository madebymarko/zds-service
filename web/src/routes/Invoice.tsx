import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  day,
  money,
  when,
  type InvoiceDocumentOut,
} from "../api/client";
import { Card, Loading, Note } from "../components/bits";
import {
  InvoiceForm,
  draftFrom,
  startingFields,
  type InvoiceFields,
} from "../components/InvoiceForm";
import { useSession } from "../session";

/** A short, readable invoice number. The id is what the server knows it by. */
export function invoiceNumber(id: string): string {
  return id.replace(/-/g, "").slice(0, 8).toUpperCase();
}

function hoursAndMinutes(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}

/**
 * The invoice as a document. "Download PDF" is the browser's own print to PDF:
 * the print stylesheet drops the app's chrome and the buttons, so what prints
 * is the invoice and nothing else. No PDF library, here or on the server.
 *
 * The client, the technician who wrote it and the admin can all open it; the
 * server scopes who sees which. The admin also voids and reissues from here.
 */
export function InvoicePage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { me } = useSession();
  const [invoice, setInvoice] = useState<InvoiceDocumentOut | null>(null);
  const [missing, setMissing] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reissuing, setReissuing] = useState(false);
  const [voidReason, setVoidReason] = useState("");
  const [fields, setFields] = useState<InvoiceFields | null>(null);

  const load = useCallback(async () => {
    try {
      setInvoice(await api.invoices.document(id));
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) setMissing(true);
      else throw error;
    }
  }, [id]);

  useEffect(() => {
    setInvoice(null);
    setReissuing(false);
    void load();
  }, [load]);

  if (missing) {
    return (
      <Card>
        <p className="muted">There is no such invoice.</p>
      </Card>
    );
  }
  if (!invoice) return <Loading what="Fetching the invoice" />;

  const isOffice = me?.role === "office";
  const parts = (invoice.lines ?? []).filter((line) => line.kind === "part");
  const expectedCallOut = invoice.expected_call_out ?? invoice.call_out_amount;

  function startReissue() {
    if (!invoice) return;
    setFields({
      ...startingFields(invoice.call_out_amount, parts),
      warranty: invoice.warranty_applied,
      // The old reason explained the old amounts; the replacement needs its own.
      reason: "",
    });
    setVoidReason("");
    setReissuing(true);
  }

  async function reissue() {
    if (!invoice || !fields) return;
    if (voidReason.trim().length < 3) {
      setProblem("Say why the invoice is being voided.");
      return;
    }
    const checked = draftFrom(fields, expectedCallOut, invoice.currency);
    if ("problem" in checked) {
      setProblem(checked.problem);
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      const replacement = await api.invoices.reissue(invoice.id, voidReason.trim(), checked.draft);
      navigate(`/invoices/${replacement.id}`);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  async function markPaid() {
    if (!invoice) return;
    setBusy(true);
    setProblem(null);
    try {
      await api.invoices.markPaid(invoice.id);
      await load();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="no-print actions" style={{ gridTemplateColumns: "1fr 1fr", marginTop: 0 }}>
        <button className="quiet" onClick={() => navigate(`/faults/${invoice.fault_id}`)}>
          Back to the job
        </button>
        <button onClick={() => window.print()}>Download PDF</button>
      </div>

      {invoice.voided_at ? (
        <Note tone="bad" title="Void">
          Voided {when(invoice.voided_at)}
          {invoice.voided_by_name ? ` by ${invoice.voided_by_name}` : ""}: {invoice.void_reason}
          {invoice.replaced_by_id ? (
            <>
              {" "}
              <Link to={`/invoices/${invoice.replaced_by_id}`}>
                See invoice {invoiceNumber(invoice.replaced_by_id)}
              </Link>
              .
            </>
          ) : null}
        </Note>
      ) : null}

      <article className="card invoice-doc">
        <header className="invoice-head">
          <div>
            <div className="brand">ZDS</div>
            <div className="muted">Security installations and service</div>
          </div>
          <div style={{ textAlign: "right" }}>
            <div className="doc-title">Invoice</div>
            <div className="muted">No. {invoiceNumber(invoice.id)}</div>
            <div className="muted">{day(invoice.issued_at)}</div>
          </div>
        </header>

        <section className="invoice-parties">
          <div>
            <h4>Billed to</h4>
            <div>{invoice.client_name}</div>
            <div className="muted">{invoice.site_name}</div>
            <div className="muted" style={{ whiteSpace: "pre-wrap" }}>
              {invoice.address}
            </div>
          </div>
          <div>
            <h4>Job</h4>
            <div style={{ textTransform: "capitalize" }}>{invoice.installation_kind}</div>
            {invoice.report ? (
              <div className="muted">
                {invoice.report.technician_name} · {hoursAndMinutes(invoice.report.minutes_spent)}
              </div>
            ) : null}
            {invoice.replaces_id ? (
              <div className="muted">
                Replaces invoice{" "}
                <Link to={`/invoices/${invoice.replaces_id}`}>
                  {invoiceNumber(invoice.replaces_id)}
                </Link>
              </div>
            ) : null}
          </div>
        </section>

        {invoice.report ? (
          <section>
            <h4>Fault as found</h4>
            <p style={{ whiteSpace: "pre-wrap" }}>{invoice.report.found}</p>
            <h4>How it was resolved</h4>
            <p style={{ whiteSpace: "pre-wrap" }}>{invoice.report.resolution}</p>
          </section>
        ) : (
          <section>
            <h4>Fault reported</h4>
            <p style={{ whiteSpace: "pre-wrap" }}>{invoice.fault_description}</p>
          </section>
        )}

        <table className="invoice-lines">
          <thead>
            <tr>
              <th>Item</th>
              <th>Amount</th>
            </tr>
          </thead>
          <tbody>
            {(invoice.lines ?? []).map((line, index) => (
              <tr key={index}>
                <td>{line.kind === "call_out" ? "Call-out" : line.description}</td>
                <td>{money(line.amount, invoice.currency)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th>Total</th>
              <th>{money(invoice.total, invoice.currency)}</th>
            </tr>
          </tfoot>
        </table>

        <p className="invoice-reason">
          {invoice.warranty_applied ? <strong>Warranty applied. </strong> : null}
          {invoice.reason_text}
        </p>
        <p className="muted">
          {invoice.voided_at
            ? "Void: nothing is owed on this invoice."
            : invoice.paid_at
              ? `Paid ${day(invoice.paid_at)}.`
              : "Payment outstanding."}
          {invoice.written_by_name ? ` Issued by ${invoice.written_by_name}.` : ""}
        </p>
      </article>

      {isOffice && !invoice.voided_at ? (
        <div className="no-print">
          {!invoice.paid_at && !reissuing ? (
            <Card>
              <div className="actions" style={{ marginTop: 0 }}>
                <button className="good" disabled={busy} onClick={() => void markPaid()}>
                  Mark paid
                </button>
                <button className="quiet" disabled={busy} onClick={startReissue}>
                  Void and reissue
                </button>
              </div>
            </Card>
          ) : null}

          {reissuing && fields ? (
            <Card>
              <h3>Void and reissue</h3>
              <p className="muted">
                This invoice is kept, marked void. The client is sent the replacement.
              </p>
              <label htmlFor="void-reason">Why it is being voided</label>
              <textarea
                id="void-reason"
                style={{ minHeight: 70 }}
                value={voidReason}
                disabled={busy}
                onChange={(e) => setVoidReason(e.target.value)}
              />
              <InvoiceForm
                fields={fields}
                onChange={setFields}
                expectedCallOut={expectedCallOut}
                currency={invoice.currency}
                disabled={busy}
              />
              <div className="actions">
                <button className="danger" disabled={busy} onClick={() => void reissue()}>
                  {busy ? <span className="spin" /> : null} Void this invoice and issue the new one
                </button>
                <button className="quiet" disabled={busy} onClick={() => setReissuing(false)}>
                  Keep it as it is
                </button>
              </div>
            </Card>
          ) : null}
        </div>
      ) : null}

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
