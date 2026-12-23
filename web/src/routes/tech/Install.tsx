import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiError,
  api,
  type ClientSummaryOut,
  type InstallationReportIn,
  type Kind,
  type SiteOut,
} from "../../api/client";
import { Card, Loading, Note } from "../../components/bits";
import { SystemsPicker } from "../../components/Systems";

const NEW = "new";

function today() {
  // The technician's own calendar day, not UTC's.
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

/**
 * The installation report. Filing it enrols a new client (they get an email
 * and sign in by code) or adds to an existing one, and lists the systems.
 */
export function TechInstall() {
  const navigate = useNavigate();
  const [clients, setClients] = useState<ClientSummaryOut[] | null>(null);
  const [clientId, setClientId] = useState<string>(NEW);
  const [sites, setSites] = useState<SiteOut[]>([]);
  const [siteId, setSiteId] = useState<string>(NEW);

  const [person, setPerson] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organisation, setOrganisation] = useState("");
  const [siteName, setSiteName] = useState("");
  const [address, setAddress] = useState("");

  const [systems, setSystems] = useState<Kind[]>([]);
  const [installedOn, setInstalledOn] = useState(today());
  const [workDone, setWorkDone] = useState("");
  const [minutes, setMinutes] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    void api.installations.clients().then(setClients);
  }, []);

  useEffect(() => {
    setSiteId(NEW);
    setSites([]);
    if (clientId !== NEW) void api.sites.list(clientId).then(setSites);
  }, [clientId]);

  if (!clients) return <Loading what="Fetching clients" />;

  const site = sites.find((s) => s.id === siteId);
  // ZDS's own systems at the site cannot be installed twice; ones the client
  // listed themselves can, and become ZDS's.
  const installed = (site?.systems ?? []).filter((s) => s.source === "zds").map((s) => s.kind);
  const minutesNumber = Number(minutes);

  const ready =
    systems.length > 0 &&
    workDone.trim().length >= 3 &&
    minutes !== "" &&
    Number.isInteger(minutesNumber) &&
    minutesNumber >= 0 &&
    (clientId !== NEW || (person.trim().length >= 2 && email.includes("@"))) &&
    (siteId !== NEW || (siteName.trim().length >= 2 && address.trim().length >= 5));

  async function file() {
    setBusy(true);
    setProblem(null);
    const body: InstallationReportIn = {
      client_id: clientId === NEW ? null : clientId,
      new_client:
        clientId === NEW
          ? {
              name: person.trim(),
              email: email.trim(),
              phone: phone.trim() || null,
              organisation: organisation.trim() || null,
            }
          : null,
      site_id: siteId === NEW ? null : siteId,
      new_site: siteId === NEW ? { name: siteName.trim(), address: address.trim() } : null,
      systems,
      installed_on: installedOn,
      work_done: workDone.trim(),
      minutes_spent: minutesNumber,
    };
    try {
      const report = await api.installations.file(body);
      navigate(`/installations/${report.id}`);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h2>Installation report</h2>
      <p className="lede">
        File this when the installation is finished. A new client gets an email and can
        sign in straight away to rate the job.
      </p>

      <Card>
        <h3>Client</h3>
        <select value={clientId} onChange={(e) => setClientId(e.target.value)}>
          <option value={NEW}>A new client: enrol them</option>
          {clients.map((client) => (
            <option key={client.id} value={client.id}>
              {client.name}
              {client.contact_email ? ` · ${client.contact_email}` : ""}
            </option>
          ))}
        </select>
        {clientId === NEW ? (
          <>
            <label htmlFor="in-person">Name of the person who will use the app</label>
            <input id="in-person" value={person} onChange={(e) => setPerson(e.target.value)} />
            <label htmlFor="in-email">Their email address</label>
            <input
              id="in-email"
              type="email"
              inputMode="email"
              autoCapitalize="none"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <label htmlFor="in-phone">Phone (optional)</label>
            <input id="in-phone" type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
            <label htmlFor="in-org">Business or estate name (optional)</label>
            <input id="in-org" value={organisation} onChange={(e) => setOrganisation(e.target.value)} />
          </>
        ) : null}

        <h3>Site</h3>
        {clientId !== NEW ? (
          <select value={siteId} onChange={(e) => setSiteId(e.target.value)}>
            <option value={NEW}>A new site</option>
            {sites.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} · {s.address}
              </option>
            ))}
          </select>
        ) : null}
        {siteId === NEW ? (
          <>
            <label htmlFor="in-site">Site name</label>
            <input id="in-site" value={siteName} onChange={(e) => setSiteName(e.target.value)} placeholder="Home" />
            <label htmlFor="in-address">Address</label>
            <textarea id="in-address" rows={2} value={address} onChange={(e) => setAddress(e.target.value)} />
          </>
        ) : null}

        <h3>What you installed</h3>
        <SystemsPicker value={systems} onChange={setSystems} have={installed} disabled={busy} />
        <label htmlFor="in-date">Installed on</label>
        <input id="in-date" type="date" max={today()} value={installedOn} onChange={(e) => setInstalledOn(e.target.value)} />
        <label htmlFor="in-work">Work done</label>
        <textarea
          id="in-work"
          value={workDone}
          onChange={(e) => setWorkDone(e.target.value)}
          placeholder="Mounted 8 cameras and the NVR, ran cabling, set up remote viewing."
        />
        <label htmlFor="in-minutes">Time on site (minutes)</label>
        <input
          id="in-minutes"
          inputMode="numeric"
          value={minutes}
          onChange={(e) => setMinutes(e.target.value.replace(/\D/g, ""))}
        />

        <div className="actions">
          <button disabled={busy || !ready} onClick={() => void file()}>
            {busy ? <span className="spin" /> : null} File the report
          </button>
        </div>
        {problem ? <Note tone="bad">{problem}</Note> : null}
      </Card>
    </>
  );
}
