import { money, toAmountText, toCents, type InvoiceDraftIn } from "../api/client";

/**
 * The invoice as typed: amounts are text until they are checked, so a half-typed
 * "12." is not lost. `draftFrom` turns it into cents or says what is wrong.
 */
export interface InvoiceFields {
  callOut: string;
  parts: { description: string; amount: string }[];
  warranty: boolean;
  reason: string;
}

/** The technician sets the call-out: empty on a first visit, 0 on a return visit. */
export function startingFields(
  callOutCents: number | null,
  parts: { description: string; amount: number }[] = [],
): InvoiceFields {
  return {
    callOut: callOutCents === null ? "" : toAmountText(callOutCents),
    parts: parts.map((p) => ({ description: p.description, amount: toAmountText(p.amount) })),
    warranty: false,
    reason: "",
  };
}

/** The server checks all of this again. This only saves a round trip. */
export function draftFrom(
  fields: InvoiceFields,
  returnVisit: boolean,
): { draft: InvoiceDraftIn; total: number } | { problem: string } {
  if (!fields.callOut.trim()) return { problem: "Enter the call-out fee (0.00 if none)." };
  const callOut = toCents(fields.callOut);
  if (callOut === null) return { problem: "The call-out fee is not an amount." };

  const parts: { description: string; amount: number }[] = [];
  for (const [index, part] of fields.parts.entries()) {
    if (!part.description.trim() && !part.amount.trim()) continue;
    const amount = toCents(part.amount);
    if (part.description.trim().length < 2) {
      return { problem: `Part ${index + 1} needs a description.` };
    }
    if (amount === null) return { problem: `The cost of "${part.description}" is not an amount.` };
    parts.push({ description: part.description.trim(), amount });
  }

  const reason = fields.reason.trim();
  if (fields.warranty && !reason) return { problem: "Say why warranty applies." };
  if (returnVisit && callOut > 0 && !reason) {
    return {
      problem: "This is a return visit, where no second call-out is normally charged. Say why.",
    };
  }

  return {
    draft: { call_out: callOut, parts, warranty_applied: fields.warranty, reason: reason || null },
    total: callOut + parts.reduce((sum, p) => sum + p.amount, 0),
  };
}

export function InvoiceForm({
  fields,
  onChange,
  returnVisit,
  currency,
  disabled,
}: {
  fields: InvoiceFields;
  onChange: (fields: InvoiceFields) => void;
  returnVisit: boolean;
  currency: string;
  disabled?: boolean;
}) {
  const set = (patch: Partial<InvoiceFields>) => onChange({ ...fields, ...patch });
  const setPart = (index: number, patch: Partial<InvoiceFields["parts"][number]>) =>
    set({ parts: fields.parts.map((p, i) => (i === index ? { ...p, ...patch } : p)) });

  const callOut = toCents(fields.callOut);
  const reasonNeeded = fields.warranty || (returnVisit && callOut !== null && callOut > 0);
  // The total is shown as soon as the amounts make sense, reason or not.
  const amounts = [fields.callOut.trim() ? callOut : 0, ...fields.parts.map((p) => (p.amount.trim() ? toCents(p.amount) : 0))];
  const total = amounts.every((a) => a !== null)
    ? amounts.reduce<number>((sum, a) => sum + (a ?? 0), 0)
    : null;

  return (
    <>
      <label htmlFor="call-out">Call-out fee ({currency})</label>
      <input
        id="call-out"
        inputMode="decimal"
        placeholder="0.00"
        value={fields.callOut}
        disabled={disabled}
        onChange={(e) => set({ callOut: e.target.value.replace(/[^0-9.]/g, "") })}
      />
      <p className="muted" style={{ margin: "4px 0 0" }}>
        {returnVisit
          ? "Return visit: no second call-out is normally charged."
          : "You set the call-out fee for this job."}
      </p>

      <label>Spare parts installed</label>
      {fields.parts.length === 0 ? <p className="muted" style={{ margin: 0 }}>None.</p> : null}
      {fields.parts.map((part, index) => (
        <div className="part-row" key={index}>
          <input
            aria-label={`Part ${index + 1}`}
            placeholder="Gate motor capacitor"
            value={part.description}
            disabled={disabled}
            onChange={(e) => setPart(index, { description: e.target.value })}
          />
          <input
            aria-label={`Part ${index + 1} cost`}
            inputMode="decimal"
            placeholder="125.00"
            value={part.amount}
            disabled={disabled}
            onChange={(e) => setPart(index, { amount: e.target.value.replace(/[^0-9.]/g, "") })}
          />
          <button
            type="button"
            className="quiet"
            aria-label={`Remove part ${index + 1}`}
            disabled={disabled}
            onClick={() => set({ parts: fields.parts.filter((_, i) => i !== index) })}
          >
            ✕
          </button>
        </div>
      ))}
      <div className="actions">
        <button
          type="button"
          className="quiet"
          disabled={disabled}
          onClick={() => set({ parts: [...fields.parts, { description: "", amount: "" }] })}
        >
          Add a part
        </button>
      </div>

      <label className="check">
        <input
          type="checkbox"
          checked={fields.warranty}
          disabled={disabled}
          onChange={(e) =>
            set({
              warranty: e.target.checked,
              // Warranty usually means no call-out; the technician can still change it.
              ...(e.target.checked && !fields.callOut.trim() ? { callOut: "0.00" } : {}),
            })
          }
        />
        Warranty applies
      </label>

      <label htmlFor="reason">
        Reason {reasonNeeded ? "(required)" : "(optional)"}
      </label>
      <textarea
        id="reason"
        style={{ minHeight: 70 }}
        value={fields.reason}
        disabled={disabled}
        placeholder={
          fields.warranty
            ? "Why warranty covers this"
            : reasonNeeded
              ? "Why a call-out is charged on this return visit"
              : "Shown to the client on the invoice"
        }
        onChange={(e) => set({ reason: e.target.value })}
      />

      <div className="total" style={{ marginTop: 14 }}>
        <span className="muted">Total</span>
        <span className="amount">{total === null ? "—" : money(total, currency)}</span>
      </div>
    </>
  );
}
