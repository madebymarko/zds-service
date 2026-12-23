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

export function startingFields(
  callOutCents: number,
  parts: { description: string; amount: number }[] = [],
): InvoiceFields {
  return {
    callOut: toAmountText(callOutCents),
    parts: parts.map((p) => ({ description: p.description, amount: toAmountText(p.amount) })),
    warranty: false,
    reason: "",
  };
}

/** The server checks all of this again. This only saves a round trip. */
export function draftFrom(
  fields: InvoiceFields,
  expectedCallOut: number,
  currency: string,
): { draft: InvoiceDraftIn; total: number } | { problem: string } {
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
  if (callOut !== expectedCallOut && !reason) {
    return {
      problem: `The call-out differs from the expected ${money(expectedCallOut, currency)}. Say why.`,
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
  expectedCallOut,
  currency,
  disabled,
}: {
  fields: InvoiceFields;
  onChange: (fields: InvoiceFields) => void;
  expectedCallOut: number;
  currency: string;
  disabled?: boolean;
}) {
  const set = (patch: Partial<InvoiceFields>) => onChange({ ...fields, ...patch });
  const setPart = (index: number, patch: Partial<InvoiceFields["parts"][number]>) =>
    set({ parts: fields.parts.map((p, i) => (i === index ? { ...p, ...patch } : p)) });

  const callOut = toCents(fields.callOut);
  const reasonNeeded = fields.warranty || (callOut !== null && callOut !== expectedCallOut);
  // The total is shown as soon as the amounts make sense, reason or not.
  const amounts = [callOut, ...fields.parts.map((p) => (p.amount.trim() ? toCents(p.amount) : 0))];
  const total = amounts.every((a) => a !== null)
    ? amounts.reduce<number>((sum, a) => sum + (a ?? 0), 0)
    : null;

  return (
    <>
      <label htmlFor="call-out">Call-out fee ({currency})</label>
      <input
        id="call-out"
        inputMode="decimal"
        value={fields.callOut}
        disabled={disabled}
        onChange={(e) => set({ callOut: e.target.value.replace(/[^0-9.]/g, "") })}
      />
      <p className="muted" style={{ margin: "4px 0 0" }}>
        {expectedCallOut === 0
          ? "Return visit: no second call-out is normally charged."
          : `Standard rate ${money(expectedCallOut, currency)}.`}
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
              ...(e.target.checked && callOut === expectedCallOut ? { callOut: "0.00" } : {}),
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
              ? "Why the call-out differs from the standard rate"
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
