import { useState } from "react";
import { ApiError, api, type Kind } from "../api/client";
import { Card, Note } from "../components/bits";
import { SystemsPicker } from "../components/Systems";

/**
 * A client without an account creates one, with their site and its systems.
 * The server answers the same for an address it already knows, so this screen
 * always moves on to the code.
 */
export function SignUpForm({
  onSent,
  onCancel,
}: {
  onSent: (email: string) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organisation, setOrganisation] = useState("");
  const [siteName, setSiteName] = useState("Home");
  const [address, setAddress] = useState("");
  const [systems, setSystems] = useState<Kind[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await api.auth.signUp({
        name: name.trim(),
        email: email.trim(),
        phone: phone.trim() || null,
        organisation: organisation.trim() || null,
        site: { name: siteName.trim(), address: address.trim(), systems },
      });
      onSent(email.trim());
    } catch (error) {
      setProblem(
        error instanceof ApiError && error.status === 422
          ? "Check the details: a name, an email address, the site address, and at least one system."
          : "Something went wrong.",
      );
    } finally {
      setBusy(false);
    }
  }

  const ready = name.trim().length >= 2 && email && address.trim().length >= 5 && systems.length > 0;

  return (
    <Card>
      <form onSubmit={submit}>
        <h3 style={{ marginTop: 0 }}>Create your account</h3>
        <label htmlFor="su-name">Your name</label>
        <input id="su-name" autoComplete="name" required value={name} onChange={(e) => setName(e.target.value)} />
        <label htmlFor="su-email">Email address</label>
        <input
          id="su-email"
          type="email"
          inputMode="email"
          autoComplete="email"
          autoCapitalize="none"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <label htmlFor="su-phone">Phone (optional)</label>
        <input id="su-phone" type="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
        <label htmlFor="su-org">Business or estate name (optional)</label>
        <input id="su-org" autoComplete="organization" value={organisation} onChange={(e) => setOrganisation(e.target.value)} />

        <h3>Your site</h3>
        <label htmlFor="su-site">What do you call it?</label>
        <input id="su-site" required value={siteName} onChange={(e) => setSiteName(e.target.value)} />
        <label htmlFor="su-address">Address</label>
        <textarea
          id="su-address"
          autoComplete="street-address"
          required
          rows={2}
          value={address}
          onChange={(e) => setAddress(e.target.value)}
        />
        <label>Which systems are there?</label>
        <SystemsPicker value={systems} onChange={setSystems} disabled={busy} />

        <div className="actions">
          <button type="submit" disabled={busy || !ready}>
            {busy ? <span className="spin" /> : null} Create account and send my code
          </button>
          <button type="button" className="quiet" onClick={onCancel}>
            I already have an account
          </button>
        </div>
        {problem ? <Note tone="bad">{problem}</Note> : null}
      </form>
    </Card>
  );
}
