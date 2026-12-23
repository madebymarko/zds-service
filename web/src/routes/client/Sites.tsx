import { useCallback, useEffect, useState } from "react";
import { ApiError, api, type Kind, type SiteOut } from "../../api/client";
import { Card, Loading, Note } from "../../components/bits";
import { SystemList, SystemsPicker } from "../../components/Systems";

/** The client's sites and systems: add a system to a site, or another site. */
export function ClientSites() {
  const [sites, setSites] = useState<SiteOut[] | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => setSites(await api.sites.list()), []);
  useEffect(() => {
    void load();
  }, [load]);

  if (!sites) return <Loading what="Fetching your sites" />;

  return (
    <Card>
      <h3>Your sites and systems</h3>
      {sites.length === 0 ? (
        <p className="muted">No sites yet. Add the place where your systems are.</p>
      ) : (
        sites.map((site) => <SiteBlock key={site.id} site={site} onChanged={load} />)
      )}
      {adding ? (
        <AddSite
          onDone={async () => {
            setAdding(false);
            await load();
          }}
          onCancel={() => setAdding(false)}
        />
      ) : (
        <div className="actions">
          <button className="quiet" onClick={() => setAdding(true)}>
            Add another site
          </button>
        </div>
      )}
    </Card>
  );
}

function SiteBlock({ site, onChanged }: { site: SiteOut; onChanged: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [systems, setSystems] = useState<Kind[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const have = (site.systems ?? []).map((s) => s.kind);
  const full = have.length >= 4;

  async function save() {
    setBusy(true);
    setProblem(null);
    try {
      await api.sites.addSystems(site.id, systems);
      setSystems([]);
      setOpen(false);
      await onChanged();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="site">
      <strong>{site.name}</strong>
      <div className="muted">{site.address}</div>
      <SystemList systems={site.systems ?? []} />
      {open ? (
        <>
          <SystemsPicker value={systems} onChange={setSystems} have={have} disabled={busy} />
          <div className="actions">
            <button disabled={busy || systems.length === 0} onClick={() => void save()}>
              Add {systems.length > 1 ? "these systems" : "this system"}
            </button>
            <button className="quiet" onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
          {problem ? <Note tone="bad">{problem}</Note> : null}
        </>
      ) : full ? null : (
        <button className="quiet" onClick={() => setOpen(true)}>
          Add a system here
        </button>
      )}
    </div>
  );
}

function AddSite({ onDone, onCancel }: { onDone: () => Promise<void>; onCancel: () => void }) {
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [systems, setSystems] = useState<Kind[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setProblem(null);
    try {
      await api.sites.add({ name: name.trim(), address: address.trim(), systems });
      await onDone();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="site">
      <label htmlFor="site-name">Site name</label>
      <input id="site-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Shop" />
      <label htmlFor="site-address">Address</label>
      <textarea id="site-address" rows={2} value={address} onChange={(e) => setAddress(e.target.value)} />
      <label>Systems at this site</label>
      <SystemsPicker value={systems} onChange={setSystems} disabled={busy} />
      <div className="actions">
        <button
          disabled={busy || name.trim().length < 2 || address.trim().length < 5 || systems.length === 0}
          onClick={() => void save()}
        >
          Add the site
        </button>
        <button className="quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
      {problem ? <Note tone="bad">{problem}</Note> : null}
    </div>
  );
}
