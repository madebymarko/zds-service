import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ApiError,
  api,
  when,
  type ClientDetailOut,
  type ClientOut,
  type FaultOut,
  type SiteOut,
} from "../../api/client";
import { Card, FaultRow, Loading, Note } from "../../components/bits";
import { ComposeEmail, SentEmails } from "../../components/Messages";
import { SystemList } from "../../components/Systems";

function why(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong.";
  // A field the server could not read comes back as a list, not a sentence.
  if (typeof error.detail !== "string") return "Check what you typed and try again.";
  return error.detail.charAt(0).toUpperCase() + error.detail.slice(1) + ".";
}

/** One client: contact details, sites, faults, and the emails written to them. */
export function OfficeClient() {
  const { id = "" } = useParams();
  const [detail, setDetail] = useState<ClientDetailOut | null>(null);
  const [faults, setFaults] = useState<FaultOut[]>([]);
  const [mode, setMode] = useState<"view" | "edit" | "email">("view");
  const [notice, setNotice] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [client, all] = await Promise.all([api.clients.get(id), api.faults.list()]);
      setDetail(client);
      setFaults(all.filter((fault) => fault.client_id === id));
    } catch (error) {
      setProblem(why(error));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (problem) return <Note tone="bad">{problem}</Note>;
  if (!detail) return <Loading what="Fetching the client" />;
  const { client, sites, messages } = detail;

  return (
    <>
      <p style={{ margin: "0 0 8px" }}>
        <Link to="/clients">All clients</Link>
      </p>
      <h2 style={{ overflowWrap: "anywhere" }}>{client.name}</h2>
      <p className="lede">Client since {when(client.created_at)}</p>
      {notice ? <Note tone="good">{notice}</Note> : null}

      {mode === "edit" ? (
        <EditClient
          client={client}
          onSaved={(saved) => {
            setDetail(saved);
            setMode("view");
            setNotice("Saved.");
          }}
          onCancel={() => setMode("view")}
        />
      ) : mode === "email" ? (
        <ComposeEmail
          title={`Email ${client.contact_name ?? client.name}`}
          hint={`Goes to ${client.email}. Replies come to your mailbox.`}
          sendLabel="Send"
          send={(body) => api.clients.email(client.id, body)}
          onSent={(sent) => {
            setDetail({ ...detail, messages: sent });
            setMode("view");
            setNotice("Your email is on its way.");
          }}
          onCancel={() => setMode("view")}
        />
      ) : (
        <Card>
          <h3>Contact details</h3>
          <p style={{ margin: 0, overflowWrap: "anywhere" }}>
            {client.contact_name ? <>{client.contact_name}<br /></> : null}
            {client.email ?? "No email"}
            <br />
            {client.phone ? <a href={`tel:${client.phone.replace(/[^+\d]/g, "")}`}>{client.phone}</a> : "No phone number"}
          </p>
          <p className="muted" style={{ margin: "8px 0 0" }}>
            {client.on_mailing_list ? "On the mailing list" : "Not on the mailing list"}
          </p>
          <div className="actions">
            <button
              disabled={!client.email}
              onClick={() => {
                setNotice(null);
                setMode("email");
              }}
            >
              Send an email
            </button>
            <button
              className="quiet"
              onClick={() => {
                setNotice(null);
                setMode("edit");
              }}
            >
              Edit details
            </button>
          </div>
        </Card>
      )}

      <Card>
        <h3>Sites and systems</h3>
        {sites.length === 0 ? <p className="muted">No sites yet.</p> : null}
        {sites.map((site) => (
          <Site key={site.id} site={site} onSaved={load} />
        ))}
      </Card>

      {faults.length ? (
        <>
          <h3>Faults</h3>
          <Card flush>
            {faults.map((fault) => (
              <FaultRow
                key={fault.id}
                id={fault.id}
                state={fault.state}
                title={fault.description}
                meta={when(fault.created_at)}
                to={`/faults/${fault.id}`}
              />
            ))}
          </Card>
        </>
      ) : null}

      <SentEmails title="Emails to this client" messages={messages} />
    </>
  );
}

function EditClient({
  client,
  onSaved,
  onCancel,
}: {
  client: ClientOut;
  onSaved: (detail: ClientDetailOut) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(client.name);
  const [person, setPerson] = useState(client.contact_name ?? "");
  const [email, setEmail] = useState(client.email ?? "");
  const [phone, setPhone] = useState(client.phone ?? "");
  const [listed, setListed] = useState(client.on_mailing_list);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      onSaved(
        await api.clients.update(client.id, {
          name: name.trim(),
          phone: phone.trim(),
          ...(person.trim() ? { contact_name: person.trim() } : {}),
          ...(email.trim() !== (client.email ?? "") ? { email: email.trim() } : {}),
          // Only if changed here: they may have unsubscribed while this was open.
          ...(listed !== client.on_mailing_list ? { on_mailing_list: listed } : {}),
        }),
      );
    } catch (error) {
      setProblem(why(error));
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit}>
        <h3>Edit details</h3>
        <label htmlFor="client-name">Client or business name</label>
        <input id="client-name" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />
        <label htmlFor="client-person">Contact person</label>
        <input id="client-person" minLength={2} value={person} onChange={(e) => setPerson(e.target.value)} />
        <label htmlFor="client-email">Email address</label>
        <input
          id="client-email"
          type="email"
          autoCapitalize="none"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <p className="muted" style={{ margin: "6px 0 0" }}>
          They sign in with this address. If you change it, tell them.
        </p>
        <label htmlFor="client-phone">Phone</label>
        <input id="client-phone" type="tel" maxLength={40} value={phone} onChange={(e) => setPhone(e.target.value)} />
        <label className="check">
          <input type="checkbox" checked={listed} onChange={(e) => setListed(e.target.checked)} />
          On the mailing list
        </label>
        {!client.on_mailing_list && listed ? (
          <Note tone="warn">Only add them back if they asked you to.</Note>
        ) : null}
        {problem ? <Note tone="bad">{problem}</Note> : null}
        <div className="actions">
          <button type="submit" disabled={busy}>
            {busy ? <span className="spin" /> : null} Save
          </button>
          <button type="button" className="quiet" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </Card>
  );
}

function Site({ site, onSaved }: { site: SiteOut; onSaved: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(site.name);
  const [address, setAddress] = useState(site.address);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await api.clients.updateSite(site.id, { name: name.trim(), address: address.trim() });
      await onSaved();
      setEditing(false);
    } catch (error) {
      setProblem(why(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="site">
      {editing ? (
        <form onSubmit={submit}>
          <label htmlFor={`site-name-${site.id}`}>Site name</label>
          <input id={`site-name-${site.id}`} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />
          <label htmlFor={`site-address-${site.id}`}>Address</label>
          <textarea id={`site-address-${site.id}`} rows={2} required minLength={5} value={address} onChange={(e) => setAddress(e.target.value)} />
          {problem ? <Note tone="bad">{problem}</Note> : null}
          <div className="actions">
            <button type="submit" disabled={busy}>
              Save site
            </button>
            <button type="button" className="quiet" disabled={busy} onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <>
          <strong>{site.name}</strong>
          <div className="muted">{site.address}</div>
          <SystemList systems={site.systems ?? []} addedBy="the client" />
          <button className="quiet" aria-label={`Edit ${site.name}`} onClick={() => setEditing(true)}>
            Edit site
          </button>
        </>
      )}
    </div>
  );
}
