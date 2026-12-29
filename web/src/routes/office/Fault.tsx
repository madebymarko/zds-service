import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  money,
  when,
  type FaultDetailOut,
  type PartOut,
} from "../../api/client";
import { Card, Loading, Note, Pill, STATE_WORDS } from "../../components/bits";
import { FeedbackShown, useFaultFeedback } from "../../components/Feedback";
import { JobOutcome } from "../../components/JobOutcome";

export function OfficeFault() {
  const { id = "" } = useParams();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const { feedback } = useFaultFeedback(id, fault?.state ?? "");
  const [parts, setParts] = useState<PartOut[]>([]);
  const [technicians, setTechnicians] = useState<
    { id: string; name: string; open_jobs: number }[]
  >([]);
  const [picked, setPicked] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    const detail = await api.faults.get(id);
    setFault(detail);
    setParts(await api.faults.parts(id));
    if (detail.state === "reported" || detail.state === "assigned") {
      setTechnicians(await api.faults.technicians(id));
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

  // Unassigned, or the admin overriding the system's choice before work starts.
  const canAssign = fault.state === "reported" || fault.state === "assigned";
  const overriding = fault.state === "assigned";
  const others = technicians.filter((tech) => tech.id !== fault.assigned_to);

  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <h2 style={{ flex: 1 }}>{fault.client_name}</h2>
        <Pill state={fault.state} />
      </div>
      <p className="lede">
        {fault.installation?.kind} · {fault.installation?.site_name}
      </p>

      <Card>
        <h3>Logged fault</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: "0 0 10px" }}>{fault.description}</p>
        <dl className="facts">
          <dt>Classification</dt>
          <dd>{fault.classification ?? "unclassified"}</dd>
          <dt>Installed</dt>
          <dd>{fault.installation?.installed_on ?? "—"}</dd>
          <dt>Logged</dt>
          <dd>{when(fault.created_at)}</dd>
          <dt>Technician</dt>
          <dd>{fault.assigned_to_name ?? "—"}</dd>
          {fault.parent_call_out_waived ? (
            <>
              <dt>Reopened</dt>
              <dd>return visit, no second call-out</dd>
            </>
          ) : null}
        </dl>
        {fault.charge_notice_text ? (
          <Note tone="plain" title="The client was told">
            {fault.charge_notice_text}
          </Note>
        ) : null}
      </Card>

      {canAssign ? (
        <Card>
          <h3>{overriding ? "Reassign" : "Assign a technician"}</h3>
          {overriding ? (
            <p className="muted">
              Assigned to {fault.assigned_to_name}. Both technicians are told if you move it.
            </p>
          ) : (
            <p className="muted">
              Nobody with the skill was free when this was logged.
            </p>
          )}
          {overriding && others.length === 0 ? (
            <Note tone="plain">
              Nobody else can take this one: {fault.assigned_to_name} is the only technician
              with the {fault.installation?.kind} skill. <Link to="/technicians">Add the skill to
              another technician</Link> first.
            </Note>
          ) : null}
          <select
            value={picked}
            onChange={(e) => setPicked(e.target.value)}
            hidden={overriding && others.length === 0}
          >
            {overriding ? (
              <option value="">Choose a technician</option>
            ) : (
              <option value="">Least loaded with the right skill</option>
            )}
            {others.map((tech) => (
              <option key={tech.id} value={tech.id}>
                {tech.name} — {tech.open_jobs} open
              </option>
            ))}
          </select>
          {overriding ? (
            <>
              <label htmlFor="why">Why (kept on the record)</label>
              <input id="why" value={why} onChange={(e) => setWhy(e.target.value)} />
            </>
          ) : null}
          <div className="actions">
            <button
              disabled={busy || (overriding && !picked)}
              onClick={() =>
                void act(() => api.faults.assign(id, picked || null, why.trim() || undefined))
              }
            >
              {busy ? <span className="spin" /> : null} {overriding ? "Reassign" : "Assign"}
            </button>
          </div>
        </Card>
      ) : null}

      <JobOutcome faultId={id} state={fault.state} />
      {feedback ? <FeedbackShown feedback={feedback} /> : null}

      {parts.length > 0 ? (
        <Card>
          <h3>Parts logged under the old system</h3>
          <dl className="facts">
            {parts.map((part) => (
              <div key={part.id} style={{ display: "contents" }}>
                <dt>{part.description}</dt>
                <dd>{money(part.part_cost)}</dd>
              </div>
            ))}
          </dl>
        </Card>
      ) : null}

      {["reported", "assigned", "in_progress"].includes(fault.state) ? (
        <Card>
          <div className="actions">
            <button
              className="danger"
              disabled={busy}
              onClick={() => void act(() => api.faults.cancel(id))}
            >
              Cancel this fault
            </button>
          </div>
        </Card>
      ) : null}

      <Card>
        <h3>Audit</h3>
        <dl className="facts">
          {(fault.transitions ?? []).map((step, index) => (
            <div key={index} style={{ display: "contents" }}>
              <dt>
                {step.from_state ? STATE_WORDS[step.from_state] : "new"} →{" "}
                {STATE_WORDS[step.to_state]}
              </dt>
              <dd>
                {when(step.occurred_at)} · {step.actor_role === "office" ? "admin" : step.actor_role}
                {step.reason ? ` · ${step.reason}` : ""}
              </dd>
            </div>
          ))}
        </dl>
      </Card>

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
