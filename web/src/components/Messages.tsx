import { useRef, useState } from "react";
import { ApiError, when, type MessageIn, type MessageOut } from "../api/client";
import { Card, Note } from "./bits";

/** Write an email. `confirm` asks once more before it goes, for the whole list. */
export function ComposeEmail({
  title,
  hint,
  sendLabel,
  confirm,
  send,
  onSent,
  onCancel,
}: {
  title: string;
  hint: string;
  sendLabel: string;
  confirm?: string;
  send: (body: MessageIn) => Promise<MessageOut[]>;
  onSent: (messages: MessageOut[]) => void;
  onCancel: () => void;
}) {
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // Kept across retries, so trying again after a lost signal cannot send it twice.
  const id = useRef(crypto.randomUUID());

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (confirm && !asking) {
      setAsking(true);
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      onSent(await send({ id: id.current, subject: subject.trim(), body: body.trim() }));
    } catch (error) {
      setProblem(
        error instanceof ApiError && typeof error.detail === "string"
          ? error.detail.charAt(0).toUpperCase() + error.detail.slice(1) + "."
          : "It was not sent. Check your connection and try again.",
      );
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit}>
        <h3>{title}</h3>
        <p className="muted" style={{ margin: 0 }}>
          {hint}
        </p>
        <label htmlFor="mail-subject">Subject</label>
        <input
          id="mail-subject"
          required
          maxLength={200}
          disabled={busy || asking}
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
        />
        <label htmlFor="mail-body">Message</label>
        <textarea
          id="mail-body"
          required
          rows={8}
          maxLength={10000}
          disabled={busy || asking}
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
        {asking && confirm ? <Note tone="warn">{confirm}</Note> : null}
        {problem ? <Note tone="bad">{problem}</Note> : null}
        <div className="actions">
          <button type="submit" disabled={busy || !subject.trim() || !body.trim()}>
            {busy ? <span className="spin" /> : null}{" "}
            {confirm && !asking ? "Review and send" : sendLabel}
          </button>
          <button
            type="button"
            className="quiet"
            disabled={busy}
            onClick={() => (asking ? setAsking(false) : onCancel())}
          >
            {asking ? "Keep editing" : "Cancel"}
          </button>
        </div>
      </form>
    </Card>
  );
}

function progress(message: MessageOut): string {
  if (!message.to_all) {
    return message.failed ? "Could not be sent" : message.waiting ? "Sending" : "Sent";
  }
  const parts = [`${message.sent} sent`];
  if (message.waiting) parts.push(`${message.waiting} waiting`);
  if (message.failed) parts.push(`${message.failed} could not be sent`);
  return parts.join(", ");
}

export function SentEmails({ title, messages }: { title: string; messages: MessageOut[] }) {
  if (messages.length === 0) return null;
  return (
    <Card>
      <h3>{title}</h3>
      {messages.map((message) => (
        <details className="site" key={message.id}>
          <summary>
            <strong style={{ overflowWrap: "anywhere" }}>{message.subject}</strong>
            <div className="muted">
              {when(message.created_at)} · {message.sent_by} · {progress(message)}
            </div>
          </summary>
          <p className="card-text" style={{ overflowWrap: "anywhere" }}>
            {message.body}
          </p>
        </details>
      ))}
    </Card>
  );
}
