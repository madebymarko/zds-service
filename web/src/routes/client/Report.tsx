import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  api,
  streamChatReply,
  type ChatTurn,
  type InstallationOut,
} from "../../api/client";
import { Card, Loading, Note } from "../../components/bits";

const KIND_WORDS: Record<string, string> = {
  cctv: "CCTV",
  gate: "Gate",
  intercom: "Intercom",
  alarm: "Alarm",
};

/**
 * Reporting a fault.
 *
 * The assistant tries a few safe checks first. If it is unavailable — no API
 * key, or the API is down — the report goes straight to the office, which is a
 * supported path and not an error.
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
    try {
      const said = turns.filter((t) => t.role === "user").map((t) => t.content);
      const description = said.join("\n\n") || "No description given.";

      let classification: string | null = null;
      if (useAssistant) {
        const result = await api.chat.classify(chosen.id, turns);
        classification = result.classification;
      }

      const fault = await api.faults.report(chosen.id, description, classification);
      navigate(`/faults/${fault.id}`);
    } finally {
      setSubmitting(false);
    }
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
              {submitting ? <span className="spin" /> : null} Log this fault with ZDS
            </button>
          ) : null}
        </div>
        <p className="muted" style={{ marginTop: 12 }}>
          We will confirm the call-out charge before anyone is sent out.
        </p>
      </Card>
    </>
  );
}
