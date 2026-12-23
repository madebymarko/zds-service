import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiError,
  api,
  streamChatReply,
  type ChargeNoticeOut,
  type ChatTurn,
  type InstallationOut,
} from "../../api/client";
import { Card, KIND_WORDS, Loading, Note } from "../../components/bits";


/**
 * Logging a fault, in three steps: which system, what is happening (with the
 * assistant's safe checks), and then the charge notice.
 *
 * Revision 2, rule 1: no fault is logged without the charge notice. The last
 * screen says a call-out fee may be charged plus any spare parts (no amount:
 * the technician sets it on the invoice) and "Log the fault" sends that exact text back, so the record shows
 * what the client was told. The server assigns a technician in the same
 * request and the admin sees it live.
 *
 * The assistant tries a few safe checks first. If it is unavailable (no API
 * key, or the API is down) the description goes through without it, which is a
 * supported path and not an error. The notice never depends on it: the server
 * builds it from the fee schedule.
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
  const [ready, setReady] = useState<{
    description: string;
    classification: string | null;
    notice: ChargeNoticeOut;
  } | null>(null);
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

  if (!chosen && installations.length === 0) {
    return (
      <>
        <h2>Report a fault</h2>
        <Card>
          <p className="muted" style={{ marginTop: 0 }}>
            You have no systems on your account yet. Add the CCTV, gate motor,
            intercom or alarm system at your site, then report the fault here.
          </p>
          <div className="actions">
            <button onClick={() => navigate("/account")}>Add my systems</button>
          </div>
        </Card>
      </>
    );
  }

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

  /** Step two to three: summarise what was said, and fetch the notice to show. */
  async function toNotice() {
    if (!chosen) return;
    setSubmitting(true);
    setProblem(null);
    try {
      const said = turns.filter((t) => t.role === "user").map((t) => t.content);
      const description = said.join("\n\n") || "No description given.";

      let classification: string | null = null;
      if (useAssistant) {
        classification = (await api.chat.classify(chosen.id, turns)).classification;
      }
      setReady({ description, classification, notice: await api.faults.chargeNotice() });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  async function logIt() {
    if (!chosen || !ready) return;
    setSubmitting(true);
    setProblem(null);
    try {
      const fault = await api.faults.report(
        chosen.id,
        ready.description,
        ready.classification,
        ready.notice.text,
      );
      navigate(`/faults/${fault.id}`);
    } catch (error) {
      if (error instanceof ApiError && error.detail.includes("charge notice has changed")) {
        // The fee changed while the screen was open. Show the new notice.
        setReady({ ...ready, notice: await api.faults.chargeNotice() });
        setProblem("The charge has just changed. Please read the notice again.");
      } else {
        setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
      }
      setSubmitting(false);
    }
  }

  // Step three: the notice. Nothing is logged until the client taps the button.
  if (ready) {
    return (
      <>
        <h2>Before you log it</h2>
        <p className="lede">
          {KIND_WORDS[chosen.kind] ?? chosen.kind} · {chosen.site_name}
        </p>

        <Card>
          <h3>What a visit may cost</h3>
          <Note tone="warn">{ready.notice.text}</Note>
          <div className="actions">
            <button className="good" disabled={submitting} onClick={() => void logIt()}>
              {submitting ? <span className="spin" /> : null} Log the fault
            </button>
            <button className="quiet" disabled={submitting} onClick={() => setReady(null)}>
              Back
            </button>
          </div>
          <p className="muted" style={{ marginTop: 12 }}>
            A technician is assigned as soon as you log it, and ZDS is told straight away.
          </p>
        </Card>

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
            <button className="quiet" onClick={() => void toNotice()} disabled={submitting}>
              {submitting ? <span className="spin" /> : null} Still not fixed — continue
            </button>
          ) : null}
        </div>
        <p className="muted" style={{ marginTop: 12 }}>
          If the checks do not fix it, the next screen shows what a visit may cost before
          you log the fault.
        </p>
      </Card>
      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
