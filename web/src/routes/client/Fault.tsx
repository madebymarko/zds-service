import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  when,
  type FaultDetailOut,
} from "../../api/client";
import {
  Card,
  Loading,
  Note,
  Pill,
  CLIENT_EVENT_WORDS,
  CLIENT_WORDS,
} from "../../components/bits";
import { JobOutcome } from "../../components/JobOutcome";

export function ClientFault() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const [returnNotice, setReturnNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [reopening, setReopening] = useState("");

  const load = useCallback(async () => {
    const detail = await api.faults.get(id);
    setFault(detail);
    if (detail.state === "closed") {
      setReturnNotice((await api.faults.chargeNotice(true)).text);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!fault) return <Loading what="Fetching the fault" />;

  async function act(what: () => Promise<unknown>) {
    setBusy(true);
    setProblem(null);
    try {
      await what();
      await load();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ flex: 1 }}>{CLIENT_WORDS[fault.state]}</h2>
        <Pill state={fault.state} />
      </div>
      <p className="lede">
        {fault.installation?.site_name} · logged {when(fault.created_at)}
      </p>

      <Card>
        <h3>What you told us</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{fault.description}</p>
      </Card>

      {fault.assigned_to_name && ["assigned", "in_progress"].includes(fault.state) ? (
        <Card>
          <h3>Your technician</h3>
          <p style={{ margin: 0 }}>{fault.assigned_to_name}</p>
        </Card>
      ) : null}

      {fault.charge_notice_text && fault.state !== "closed" ? (
        <Note tone="plain" title="What a visit may cost">
          {fault.charge_notice_text}
        </Note>
      ) : null}

      <JobOutcome faultId={id} state={fault.state} />

      {fault.state === "closed" ? (
        <Card>
          <h3>Still not right?</h3>
          {returnNotice ? (
            <Note tone="warn" title="Before you reopen it">
              {returnNotice}
            </Note>
          ) : null}
          <textarea
            value={reopening}
            onChange={(e) => setReopening(e.target.value)}
            placeholder="What is it doing now?"
          />
          <div className="actions">
            <button
              className="quiet"
              disabled={busy || reopening.trim().length < 3 || !returnNotice}
              onClick={() =>
                void act(async () => {
                  // Reopening logs a *new* fault, assigned at once, with the
                  // return-visit notice the client has just been shown.
                  const child = await api.faults.reopen(id, reopening.trim(), returnNotice!);
                  navigate(`/faults/${child.id}`);
                })
              }
            >
              It is not fixed — reopen it
            </button>
          </div>
        </Card>
      ) : null}

      <Card>
        <h3>History</h3>
        <dl className="facts">
          {(fault.transitions ?? []).map((step, index) => (
            <div key={index} style={{ display: "contents" }}>
              <dt>{CLIENT_EVENT_WORDS[step.to_state]}</dt>
              <dd>{when(step.occurred_at)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
