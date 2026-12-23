import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import {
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
import { FeedbackAsk, FeedbackShown, useFaultFeedback } from "../../components/Feedback";
import { JobOutcome } from "../../components/JobOutcome";

export function ClientFault() {
  const { id = "" } = useParams();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const { feedback, loaded, reload } = useFaultFeedback(id, fault?.state ?? "");

  const load = useCallback(async () => {
    const detail = await api.faults.get(id);
    setFault(detail);
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!fault) return <Loading what="Fetching the fault" />;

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

      {feedback ? (
        <FeedbackShown feedback={feedback} />
      ) : fault.state === "closed" && loaded ? (
        <FeedbackAsk faultId={id} onGiven={() => void reload()} />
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
    </>
  );
}
