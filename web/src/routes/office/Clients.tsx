import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type ClientOut, type MessageOut } from "../../api/client";
import { Card, Empty, Loading, Note } from "../../components/bits";
import { ComposeEmail, SentEmails } from "../../components/Messages";

/** Every client, to search, open, or email all at once. */
export function OfficeClients() {
  const [clients, setClients] = useState<ClientOut[] | null>(null);
  const [mailings, setMailings] = useState<MessageOut[]>([]);
  const [search, setSearch] = useState("");
  const [writing, setWriting] = useState(false);
  const [queued, setQueued] = useState(false);
  const [problem, setProblem] = useState(false);

  useEffect(() => {
    Promise.all([api.clients.list(), api.mailing.list()])
      .then(([list, sent]) => {
        setClients(list);
        setMailings(sent);
      })
      .catch(() => setProblem(true));
  }, []);

  if (problem) return <Note tone="bad">Clients could not be loaded. Go back and try again.</Note>;
  if (!clients) return <Loading what="Fetching clients" />;

  const wanted = search.trim().toLowerCase();
  const shown = clients.filter((c) =>
    [c.name, c.contact_name, c.email, c.phone].some((v) => v?.toLowerCase().includes(wanted)),
  );
  const listed = clients.filter((c) => c.on_mailing_list && c.email).length;
  const people = listed === 1 ? "1 client" : `${listed} clients`;

  return (
    <>
      <h2>Clients</h2>
      <p className="lede">
        {clients.length} in total, {listed} on the mailing list.
      </p>

      {queued ? (
        <Note tone="good" title="Your email is on its way">
          Each client gets their own copy, one every 30 seconds.
        </Note>
      ) : null}

      {writing ? (
        <ComposeEmail
          title={`Email ${people}`}
          hint="Each gets their own copy and cannot see the others. An unsubscribe link is added at the end. Replies come to your mailbox."
          sendLabel={`Send to ${people}`}
          confirm={`This goes to ${people} and cannot be taken back.`}
          send={api.mailing.send}
          onSent={(messages) => {
            setMailings(messages);
            setWriting(false);
            setQueued(true);
          }}
          onCancel={() => setWriting(false)}
        />
      ) : (
        <div className="actions" style={{ marginBottom: 12 }}>
          <button
            disabled={listed === 0}
            onClick={() => {
              setQueued(false);
              setWriting(true);
            }}
          >
            Email all clients
          </button>
        </div>
      )}

      <input
        type="search"
        aria-label="Search clients"
        placeholder="Search name, email or phone"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        style={{ marginBottom: 12 }}
      />
      {shown.length === 0 ? (
        <Card>
          <Empty>
            {clients.length === 0
              ? "No clients yet. They appear here when they sign up or a technician enrols them."
              : "No client matches that."}
          </Empty>
        </Card>
      ) : (
        <Card flush>
          {shown.map((client) => (
            <Link className="row" key={client.id} to={`/clients/${client.id}`}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
                <span className="title">{client.name}</span>
                {client.open_faults ? (
                  <span className="pill assigned">{client.open_faults} open</span>
                ) : null}
              </div>
              <div className="meta" style={{ overflowWrap: "anywhere" }}>
                {[
                  client.contact_name === client.name ? null : client.contact_name,
                  client.email,
                  client.phone,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </Link>
          ))}
        </Card>
      )}

      <SentEmails title="Emails sent to all clients" messages={mailings} />
    </>
  );
}
