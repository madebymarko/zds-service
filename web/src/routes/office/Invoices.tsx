import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, money, when, type InvoiceOut } from "../../api/client";
import { Card, Empty, Loading } from "../../components/bits";

export function OfficeInvoices() {
  const [invoices, setInvoices] = useState<InvoiceOut[] | null>(null);

  useEffect(() => {
    void api.invoices.list().then(setInvoices);
  }, []);

  if (!invoices) return <Loading what="Fetching invoices" />;

  const outstanding = invoices.filter((i) => !i.paid_at && !i.voided_at);
  const live = invoices.filter((i) => !i.voided_at);

  return (
    <>
      <h2>Invoices</h2>
      <p className="lede">
        {outstanding.length} outstanding of {live.length}.
      </p>

      {invoices.length === 0 ? (
        <Card>
          <Empty>No invoices yet. They are issued when a technician resolves a fault.</Empty>
        </Card>
      ) : (
        <Card flush>
          {invoices.map((invoice) => (
            <Link className="row" key={invoice.id} to={`/invoices/${invoice.id}`}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                <span className="title">{money(invoice.total, invoice.currency)}</span>
                <span
                  className={`pill ${invoice.voided_at ? "cancelled" : invoice.paid_at ? "closed" : "assigned"}`}
                >
                  {invoice.voided_at ? "void" : invoice.paid_at ? "paid" : "outstanding"}
                </span>
              </div>
              <div className="meta">
                {invoice.replaces_id ? "Reissued · " : ""}
                {invoice.warranty_applied ? "Under warranty · " : ""}
                issued {when(invoice.issued_at)}
              </div>
            </Link>
          ))}
        </Card>
      )}
    </>
  );
}
