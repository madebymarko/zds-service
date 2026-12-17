import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiError,
  api,
  money,
  streamChatReply,
  type ChatTurn,
  type InstallationOut,
  type ReportedFaultOut,
} from "../../api/client";
import { Card, Loading, Note } from "../../components/bits";

const KIND_WORDS: Record<string, string> = {
  cctv: "CCTV",
  gate: "Gate",
  intercom: "Intercom",
  alarm: "Alarm",
};

/**
 * Reporting a fault, in three steps: which installation, what is happening,
 * and then the charge.
 *
 * The last step is the point. Invariant 1 — a fault is not reported until the
 * client has agreed the call-out charge — means the fee is not an errand for
 * later: describing the fault prices it, the client sees the amount and the
 * warranty condition here, and agreeing to it is what files the report.
 *
 * The assistant tries a few safe checks first. If it is unavailable — no API
 * key, or the API is down — the description goes through without it, which is
 * a supported path and not an error. The charge never depends on it: the fee
 * comes from the fee schedule, and the assistant only classifies.
 */
export function ReportFault() {
  const navigate = useNavigate();
  const [installations, setInstallations] = useState<InstallationOut[] | null>(null);
  const [chosen, setChosen] = useState<InstallationOut | null>(null);
  const [assistant, setAssistant] = useState<{ available: boolean; message: string } | null>(
    null,
  );
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [officeOnly, setOfficeOnly] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [reported, setReported] = useState<ReportedFaultOut | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void api.faults.installations().then(setInstallations);
    void api.chat.status().then(setAssistant);
  }, []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, streaming]);

  if (!installations) return <Loading what="Fetching your installations" />;

  if (!chosen) {
    return (
      <>
        <h2>Report a fault</h2>
        <p className="lede">Which installation is it?</p>
        <Card flush>
          {installations.map((installation) => (
            <button
              key={installation.id}
              className="row"
              style={{ textAlign: "left", borderRadius: 0, background: "transparent", color: "inherit" }}
              onClick={() => setChosen(installation)}
            >
              <span className="title">
                {KIND_WORDS[installation.kind] ?? installation.kind}
              </span>
              <span className="meta">{installation.site_name}</span>
            </button>
          ))}
        </Card>
      </>
    );
  }

  const useAssistant = assistant?.available && !officeOnly;

  async function send() {
    if (!draft.trim() || !chosen) return;
    const next: ChatTurn[] = [...turns, { role: "user", content: draft.trim() }];
    setTurns(next);
    setDraft("");

    if (!useAssistant) return;

    setStreaming(true);
    let reply = "";
    await streamChatReply(chosen.id, next, {
      onDelta: (text) => {
        reply += text;
        setTurns([...next, { role: "assistant", content: reply }]);
      },
      onDone: () => setStreaming(false),
      onUnavailable: (message) => {
        setStreaming(false);
        setOfficeOnly(message);
        setTurns(next);
      },
    });
  }

  async function submit() {
    if (!chosen) return;
    setSubmitting(true);
    setProblem(null);
    try {
      const said = turns.filter((t) => t.role === "user").map((t) => t.content);
      const description = said.join("\n\n") || "No description given.";

      let classification: string | null = null;
      if (useAssistant) {
        const result = await api.chat.classify(chosen.id, turns);
        classification = result.classification;
      }

      // The reply carries the quote. Nothing is filed yet: the next screen
      // shows the charge, and accepting it is what finishes the report.
      setReported(await api.faults.report(chosen.id, description, classification));
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  async function settle(decision: "accept" | "decline") {
    if (!reported) return;
    setSubmitting(true);
    setProblem(null);
    try {
      if (decision === "accept") await api.quotes.accept(reported.id);
      else await api.quotes.decline(reported.id);
      navigate(`/faults/${reported.id}`);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
      setSubmitting(false);
    }
  }

  // Step three — the charge. The report stands or falls here.
  if (reported) {
    const quote = reported.quote;
    return (
      <>
        <h2>One last thing</h2>
        <p className="lede">
          {KIND_WORDS[chosen.kind] ?? chosen.kind} · {chosen.site_name}
        </p>

        {quote ? (
          <Card>
            <h3>The call-out charge</h3>
            <div className="total">
              <span>Call-out</span>
              <span className="amount">{money(quote.call_out_fee, quote.currency)}</span>
            </div>
            <Note tone="warn" title="What this depends on">
              {quote.warranty_condition_text}
            </Note>
            <div className="actions">
              <button className="good" disabled={submitting} onClick={() => void settle("accept")}>
                {submitting ? <span className="spin" /> : null} I agree — report this fault
              </button>
              <button className="quiet" disabled={submitting} onClick={() => void settle("decline")}>
                {quote.call_out_fee > 0 ? "No, not at that price" : "Not now"}
              </button>
            </div>
            <p className="muted" style={{ marginTop: 12 }}>
              Nothing is scheduled until you agree. Nobody will be sent out before then.
            </p>
          </Card>
        ) : (
          <Card>
            <h3>The office will come back to you</h3>
            <p className="muted">
              We have your report, but we could not work out the call-out charge
              automatically. The ZDS office will send you the charge to approve. Nobody
              will be sent out until you have agreed it.
            </p>
            <div className="actions">
              <button onClick={() => navigate(`/faults/${reported.id}`)}>See the report</button>
            </div>
          </Card>
        )}

        {problem ? <Note tone="bad">{problem}</Note> : null}
      </>
    );
  }

  return (
    <>
      <h2>{KIND_WORDS[chosen.kind] ?? chosen.kind} fault</h2>
      <p className="lede">{chosen.site_name}</p>

      {officeOnly ? <Note tone="plain">{officeOnly}</Note> : null}
      {assistant && !assistant.available && !officeOnly ? (
        <Note tone="plain">{assistant.message}</Note>
      ) : null}

      {turns.length > 0 ? (
        <div className="chat">
          {turns.map((turn, index) => (
            <div key={index} className={`msg ${turn.role === "user" ? "me" : "bot"}`}>
              {turn.content}
            </div>
          ))}
          {streaming && turns[turns.length - 1]?.role === "user" ? (
            <div className="msg bot">
              <span className="spin" />
            </div>
          ) : null}
          <div ref={bottom} />
        </div>
      ) : null}

      <Card>
        <label htmlFor="say">
          {turns.length === 0 ? "What is happening?" : "Anything else?"}
        </label>
        <textarea
          id="say"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={
            turns.length === 0
              ? "The gate opens but will not close…"
              : "Type your answer…"
          }
        />
        <div className="actions">
          <button onClick={() => void send()} disabled={!draft.trim() || streaming}>
            {useAssistant ? "Send" : "Add"}
          </button>
          {turns.some((t) => t.role === "user") ? (
            <button className="quiet" onClick={() => void submit()} disabled={submitting}>
              {submitting ? <span className="spin" /> : null} Continue to the charge
            </button>
          ) : null}
        </div>
        <p className="muted" style={{ marginTop: 12 }}>
          The next screen shows the call-out charge. Your report is not filed until you
          agree to it.
        </p>
      </Card>
      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
