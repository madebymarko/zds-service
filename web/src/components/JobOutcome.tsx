import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, money, type FaultReportOut, type InvoiceOut } from "../api/client";
import { Card, Note } from "./bits";

/**
 * How a closed job ended: the technician's report and the live invoice, with
 * the way into the printable invoice. The same on every role's fault page;
 * the server decides who may see it.
 */
export function JobOutcome({ faultId, state }: { faultId: string; state: string }) {
  const navigate = useNavigate();
  const [report, setReport] = useState<FaultReportOut | null>(null);
  const [invoice, setInvoice] = useState<InvoiceOut | null>(null);

  useEffect(() => {
    // Refetched when the state changes, so a job closed while the page is open shows up.
    void api.faults.resolution(faultId).then(setReport, () => setReport(null));
    void api.invoices.forFault(faultId).then(setInvoice, () => setInvoice(null));
  }, [faultId, state]);

  if (!report && !invoice) return null;

  return (
    <Card>
      {report ? (
        <>
          <h3>What the technician did</h3>
          <dl className="facts" style={{ marginBottom: 10 }}>
            <dt>Technician</dt>
            <dd>{report.technician_name}</dd>
            <dt>Time spent</dt>
            <dd>{report.minutes_spent} min</dd>
          </dl>
          <p className="muted" style={{ margin: "0 0 4px" }}>Found</p>
          <p style={{ whiteSpace: "pre-wrap", margin: "0 0 10px" }}>{report.found}</p>
          <p className="muted" style={{ margin: "0 0 4px" }}>Resolved</p>
          <p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{report.resolution}</p>
        </>
      ) : null}

      {invoice ? (
        <>
          <hr style={{ border: 0, borderTop: "1px solid var(--line)", margin: "14px 0" }} />
          <div className="total">
            <strong>Invoice</strong>
            <span className="amount">{money(invoice.total, invoice.currency)}</span>
          </div>
          <Note tone={invoice.warranty_applied ? "good" : "plain"}>
            {invoice.warranty_applied ? "Warranty applied. " : ""}
            {invoice.reason_text}
          </Note>
          <p className="muted" style={{ margin: 0 }}>
            {invoice.paid_at ? "Paid." : "Payment outstanding."}
          </p>
          <div className="actions">
            <button className="quiet" onClick={() => navigate(`/invoices/${invoice.id}`)}>
              Open the invoice
            </button>
          </div>
        </>
      ) : null}
    </Card>
  );
}
