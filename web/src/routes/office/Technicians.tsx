import { useCallback, useEffect, useState } from "react";
import { ApiError, api, type Kind, type TechnicianOut } from "../../api/client";
import { Card, Empty, KIND_WORDS, Loading, Note } from "../../components/bits";
import { SystemsPicker } from "../../components/Systems";

function why(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong.";
  // A field the server could not read comes back as a list, not a sentence.
  if (typeof error.detail !== "string") return "Check the name, the email address and the skills.";
  return error.detail.charAt(0).toUpperCase() + error.detail.slice(1) + ".";
}

/** The admin adds technicians, says what they can work on, and deactivates them. */
export function OfficeTechnicians() {
  const [technicians, setTechnicians] = useState<TechnicianOut[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [added, setAdded] = useState<TechnicianOut | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setTechnicians(await api.technicians.list());
      setProblem(null);
    } catch (error) {
      setProblem(why(error));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <h2>Technicians</h2>
      <p className="lede">New faults go to whoever has the skill and the fewest open jobs.</p>

      {added ? (
        <Note tone="good" title={`${added.name} has been added`}>
          We are emailing an invitation to {added.email}. They sign in with that address.
        </Note>
      ) : null}

      {adding ? (
        <AddForm
          onAdded={(technician) => {
            setAdded(technician);
            setAdding(false);
            void load();
          }}
          onCancel={() => setAdding(false)}
        />
      ) : (
        <div className="actions" style={{ marginBottom: 12 }}>
          <button
            onClick={() => {
              setAdded(null);
              setAdding(true);
            }}
          >
            Add a technician
          </button>
        </div>
      )}

      {problem ? <Note tone="bad">{problem}</Note> : null}
      {!technicians ? (
        problem ? null : <Loading what="Fetching technicians" />
      ) : technicians.length === 0 ? (
        <Card>
          <Empty>No technicians yet. Faults stay unassigned until you add one.</Empty>
        </Card>
      ) : (
        technicians.map((technician) => (
          <Card key={technician.id}>
            {editing === technician.id ? (
              <EditForm
                technician={technician}
                onDone={() => {
                  setEditing(null);
                  void load();
                }}
                onCancel={() => setEditing(null)}
              />
            ) : (
              <>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                  <h3 style={{ margin: 0 }}>{technician.name}</h3>
                  {technician.is_active ? (
                    <span className="muted">{technician.open_jobs} open</span>
                  ) : (
                    <span className="pill">Deactivated</span>
                  )}
                </div>
                <p className="muted" style={{ margin: "2px 0 0", overflowWrap: "anywhere" }}>
                  {technician.email}
                </p>
                <p className="muted" style={{ margin: "2px 0 0" }}>
                  {technician.skills.map((kind) => KIND_WORDS[kind] ?? kind).join(", ") ||
                    "No skills, so no jobs"}
                </p>
                <div className="actions">
                  <button
                    className="quiet"
                    aria-label={`Edit ${technician.name}`}
                    onClick={() => setEditing(technician.id)}
                  >
                    Edit
                  </button>
                </div>
              </>
            )}
          </Card>
        ))
      )}
    </>
  );
}

function AddForm({
  onAdded,
  onCancel,
}: {
  onAdded: (technician: TechnicianOut) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [skills, setSkills] = useState<Kind[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      onAdded(await api.technicians.add({ name: name.trim(), email: email.trim(), skills }));
    } catch (error) {
      setProblem(why(error));
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit}>
        <h3>Add a technician</h3>
        <label htmlFor="tech-name">Name</label>
        <input id="tech-name" required value={name} onChange={(e) => setName(e.target.value)} />
        <label htmlFor="tech-email">Email address</label>
        <input
          id="tech-email"
          type="email"
          autoCapitalize="none"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <p className="muted" style={{ margin: "6px 0 0" }}>
          Check it carefully. They sign in with it, and it cannot be changed later.
        </p>
        <label>What can they work on?</label>
        <SystemsPicker value={skills} onChange={setSkills} disabled={busy} />
        {problem ? <Note tone="bad">{problem}</Note> : null}
        <div className="actions">
          <button
            type="submit"
            disabled={busy || name.trim().length < 2 || !email.trim() || skills.length === 0}
          >
            {busy ? <span className="spin" /> : null} Add and send invitation
          </button>
          <button type="button" className="quiet" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </Card>
  );
}

function EditForm({
  technician,
  onDone,
  onCancel,
}: {
  technician: TechnicianOut;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(technician.name);
  const [skills, setSkills] = useState<Kind[]>(technician.skills);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function save(change: Parameters<typeof api.technicians.update>[1]) {
    setBusy(true);
    setProblem(null);
    try {
      await api.technicians.update(technician.id, change);
      onDone();
    } catch (error) {
      setProblem(why(error));
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void save({ name: name.trim(), skills });
      }}
    >
      <h3>{technician.email}</h3>
      <label htmlFor={`name-${technician.id}`}>Name</label>
      <input
        id={`name-${technician.id}`}
        required
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <label>What can they work on?</label>
      <SystemsPicker value={skills} onChange={setSkills} disabled={busy} />
      {problem ? <Note tone="bad">{problem}</Note> : null}
      <div className="actions">
        <button type="submit" disabled={busy || name.trim().length < 2 || skills.length === 0}>
          {busy ? <span className="spin" /> : null} Save
        </button>
        {technician.is_active ? (
          <button
            type="button"
            className="danger"
            disabled={busy}
            onClick={() => void save({ is_active: false })}
          >
            Deactivate
          </button>
        ) : (
          <button
            type="button"
            className="good"
            disabled={busy}
            onClick={() => void save({ is_active: true })}
          >
            Reactivate
          </button>
        )}
        <button type="button" className="quiet" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
      <p className="muted" style={{ margin: "12px 0 0" }}>
        {technician.is_active
          ? "Deactivating signs them out and stops new jobs. Their past work is kept."
          : "Reactivating lets them sign in and receive jobs again."}
      </p>
    </form>
  );
}
