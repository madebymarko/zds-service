import { useCallback, useEffect, useState } from "react";
import { ApiError, api, type AdminOut, type AdminUpdateIn } from "../../api/client";
import { Card, Loading, Note } from "../../components/bits";
import { useSession } from "../../session";

function why(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong.";
  // A field the server could not read comes back as a list, not a sentence.
  if (typeof error.detail !== "string") return "Check the name and the email address.";
  return error.detail.charAt(0).toUpperCase() + error.detail.slice(1) + ".";
}

/** An admin adds other admins, renames them and deactivates them. */
export function OfficeAdmins() {
  const { me } = useSession();
  const [admins, setAdmins] = useState<AdminOut[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [added, setAdded] = useState<AdminOut | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setAdmins(await api.admins.list());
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
      <h2>Admins</h2>
      <p className="lede">Admins see everything, and can add technicians and other admins.</p>

      {added ? (
        <Note tone="good" title={`${added.name} has been added`}>
          We are emailing an invitation to {added.email}. They sign in with that address.
        </Note>
      ) : null}

      {adding ? (
        <AddForm
          onAdded={(admin) => {
            setAdded(admin);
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
            Add an admin
          </button>
        </div>
      )}

      {problem ? <Note tone="bad">{problem}</Note> : null}
      {!admins && !problem ? <Loading what="Fetching admins" /> : null}
      {admins?.map((admin) => (
        <Card key={admin.id}>
          {editing === admin.id ? (
            <EditForm
              admin={admin}
              isMe={admin.id === me?.id}
              onDone={() => {
                setEditing(null);
                void load();
              }}
              onCancel={() => setEditing(null)}
            />
          ) : (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                <h3 style={{ margin: 0 }}>{admin.name}</h3>
                {admin.id === me?.id ? <span className="muted">You</span> : null}
                {admin.is_active ? null : <span className="pill">Deactivated</span>}
              </div>
              <p className="muted" style={{ margin: "2px 0 0", overflowWrap: "anywhere" }}>
                {admin.email}
              </p>
              <div className="actions">
                <button
                  className="quiet"
                  aria-label={`Edit ${admin.name}`}
                  onClick={() => setEditing(admin.id)}
                >
                  Edit
                </button>
              </div>
            </>
          )}
        </Card>
      ))}
    </>
  );
}

function AddForm({
  onAdded,
  onCancel,
}: {
  onAdded: (admin: AdminOut) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      onAdded(await api.admins.add({ name: name.trim(), email: email.trim() }));
    } catch (error) {
      setProblem(why(error));
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit}>
        <h3>Add an admin</h3>
        <label htmlFor="admin-name">Name</label>
        <input id="admin-name" required value={name} onChange={(e) => setName(e.target.value)} />
        <label htmlFor="admin-email">Email address</label>
        <input
          id="admin-email"
          type="email"
          autoCapitalize="none"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <p className="muted" style={{ margin: "6px 0 0" }}>
          Check it carefully. Whoever owns this address gets full access, and it cannot be
          changed later.
        </p>
        {problem ? <Note tone="bad">{problem}</Note> : null}
        <div className="actions">
          <button type="submit" disabled={busy || name.trim().length < 2 || !email.trim()}>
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
  admin,
  isMe,
  onDone,
  onCancel,
}: {
  admin: AdminOut;
  isMe: boolean;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(admin.name);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function save(change: AdminUpdateIn) {
    setBusy(true);
    setProblem(null);
    try {
      await api.admins.update(admin.id, change);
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
        void save({ name: name.trim() });
      }}
    >
      <h3>{admin.email}</h3>
      <label htmlFor={`name-${admin.id}`}>Name</label>
      <input
        id={`name-${admin.id}`}
        required
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      {problem ? <Note tone="bad">{problem}</Note> : null}
      <div className="actions">
        <button type="submit" disabled={busy || name.trim().length < 2}>
          {busy ? <span className="spin" /> : null} Save
        </button>
        {isMe ? null : (
          <button
            type="button"
            className={admin.is_active ? "danger" : "good"}
            disabled={busy}
            onClick={() => void save({ is_active: !admin.is_active })}
          >
            {admin.is_active ? "Deactivate" : "Reactivate"}
          </button>
        )}
        <button type="button" className="quiet" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
      <p className="muted" style={{ margin: "12px 0 0" }}>
        {isMe
          ? "You cannot deactivate yourself. Another admin can."
          : admin.is_active
            ? "Deactivating signs them out. Their past work is kept."
            : "Reactivating lets them sign in again."}
      </p>
    </form>
  );
}
