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

  const outstanding = invoices.filter((i) => !i.paid_at);

  return (
    <>
      <h2>Invoices</h2>
      <p className="lede">
        {outstanding.length} outstanding of {invoices.length}.
      </p>

      {invoices.length === 0 ? (
        <Card>
          <Empty>No invoices yet. They are issued when a job is closed.</Empty>
        </Card>
      ) : (
        <Card flush>
          {invoices.map((invoice) => (
            <Link className="row" key={invoice.id} to={`/faults/${invoice.fault_id}`}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                <span className="title">{money(invoice.total, invoice.currency)}</span>
                <span className={`pill ${invoice.paid_at ? "closed" : "quoted"}`}>
                  {invoice.paid_at ? "paid" : "outstanding"}
                </span>
              </div>
              <div className="meta">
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
