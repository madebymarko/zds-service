import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  money,
  when,
  type FaultDetailOut,
  type PartOut,
  type WarrantyPreview,
} from "../../api/client";
import { Card, Loading, Note, Pill, STATE_WORDS } from "../../components/bits";

/**
 * The job screen: start, log parts, close.
 *
 * The technician closes the job, and the invoice is issued with it. Until
 * Phase 11 of Revision 2 the invoice is still computed (standard rate, parts,
 * the old warranty rule), so the screen still warns before a part is added;
 * Phase 11 replaces this with the resolution report and the invoice the
 * technician writes.
 */
export function TechJob() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [fault, setFault] = useState<FaultDetailOut | null>(null);
  const [parts, setParts] = useState<PartOut[]>([]);
  const [preview, setPreview] = useState<WarrantyPreview | null>(null);
  const [description, setDescription] = useState("");
  const [rands, setRands] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    setFault(await api.faults.get(id));
    setParts(await api.faults.parts(id));
    setPreview(await api.jobs.warrantyPreview(id));
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!fault) return <Loading what="Fetching the job" />;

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

  const cost = Math.round(Number.parseFloat(rands || "0") * 100);
  const wouldVoid =
    preview?.as_things_stand?.applied === true &&
    preview?.if_you_add_a_part?.applied === false;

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
        <h3>The fault</h3>
        <p style={{ whiteSpace: "pre-wrap", margin: "0 0 10px" }}>{fault.description}</p>
        <dl className="facts">
          <dt>Classification</dt>
          <dd>{fault.classification ?? "unclassified"}</dd>
          <dt>Installed</dt>
          <dd>{fault.installation?.installed_on ?? "—"}</dd>
          <dt>Address</dt>
          <dd style={{ textAlign: "right" }}>{fault.installation?.address}</dd>
        </dl>
      </Card>

      {preview?.available && preview.as_things_stand ? (
        <Note tone={preview.as_things_stand.applied ? "good" : "plain"} title="Warranty as things stand">
          {preview.as_things_stand.reason}
        </Note>
      ) : null}

      {fault.state === "assigned" ? (
        <Card>
          <h3>Starting work?</h3>
          <div className="actions">
            <button disabled={busy} onClick={() => void act(() => api.jobs.start(id))}>
              {busy ? <span className="spin" /> : null} Start this job
            </button>
          </div>
        </Card>
      ) : null}

      {fault.state === "in_progress" ? (
        <>
          <Card>
            <h3>Parts replaced</h3>

            {parts.length === 0 ? (
              <p className="muted">Nothing logged. The job is workmanship so far.</p>
            ) : (
              <dl className="facts">
                {parts.map((part) => (
                  <div key={part.id} style={{ display: "contents" }}>
                    <dt>{part.description}</dt>
                    <dd>
                      {money(part.part_cost)}{" "}
                      <button
                        className="quiet"
                        style={{ width: "auto", minHeight: 0, padding: "2px 8px", marginLeft: 6 }}
                        disabled={busy}
                        onClick={() => void act(() => api.jobs.removePart(id, part.id))}
                      >
                        remove
                      </button>
                    </dd>
                  </div>
                ))}
              </dl>
            )}

            {wouldVoid && !confirming ? (
              <Note tone="warn" title="Before you add a part">
                {preview?.warning}
              </Note>
            ) : null}

            <label htmlFor="part">What did you replace?</label>
            <input
              id="part"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Gate motor capacitor"
            />
            <label htmlFor="cost">Part cost (USD)</label>
            <input
              id="cost"
              inputMode="decimal"
              value={rands}
              onChange={(e) => setRands(e.target.value.replace(/[^0-9.]/g, ""))}
              placeholder="125.00"
            />

            <div className="actions">
              {wouldVoid && !confirming ? (
                <button
                  className="danger"
                  disabled={busy || description.trim().length < 2}
                  onClick={() => setConfirming(true)}
                >
                  Add this part — it ends the client's warranty
                </button>
              ) : (
                <button
                  disabled={busy || description.trim().length < 2}
                  onClick={() =>
                    void act(async () => {
                      await api.jobs.logPart(id, description.trim(), cost);
                      setDescription("");
                      setRands("");
                      setConfirming(false);
                    })
                  }
                >
                  {busy ? <span className="spin" /> : null}
                  {confirming ? "Yes — log the part" : "Log this part"}
                </button>
              )}
              {confirming ? (
                <button className="quiet" onClick={() => setConfirming(false)}>
                  Cancel — no part needed
                </button>
              ) : null}
            </div>

            {confirming && preview?.if_you_add_a_part ? (
              <Note tone="warn" title="This is what the client will be told">
                {preview.if_you_add_a_part.reason}
              </Note>
            ) : null}
          </Card>

          <Card>
            <h3>Finished?</h3>
            <p className="muted">
              Closing the job issues the invoice to the client and tells the admin.
            </p>
            <div className="actions">
              <button
                className="good"
                disabled={busy}
                onClick={() =>
                  void act(async () => {
                    await api.jobs.close(id);
                    navigate("/");
                  })
                }
              >
                {busy ? <span className="spin" /> : null} Close the job and issue the invoice
              </button>
            </div>
          </Card>
        </>
      ) : null}

      <Card>
        <h3>History</h3>
        <dl className="facts">
          {(fault.transitions ?? []).map((step, index) => (
            <div key={index} style={{ display: "contents" }}>
              <dt>{STATE_WORDS[step.to_state]}</dt>
              <dd>{when(step.occurred_at)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {problem ? <Note tone="bad">{problem}</Note> : null}
    </>
  );
}
