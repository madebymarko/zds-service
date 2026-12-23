import { useState } from "react";
import { ApiError, api } from "../api/client";
import { Card, Note } from "../components/bits";
import { useSession } from "../session";
import { SignUpForm } from "./SignUp";

/** Email one-time code. There is no password to forget, or to leak. */
export function SignIn() {
  const { refresh } = useSession();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [stage, setStage] = useState<"email" | "code" | "signup">("email");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function sendCode(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await api.auth.requestCode(email);
      setStage("code");
    } catch (error) {
      setProblem(error instanceof ApiError ? error.detail : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  async function verify(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await api.auth.verify(email, code);
      await refresh();
    } catch (error) {
      setProblem(
        error instanceof ApiError && error.status === 401
          ? "That code is not valid. Check it, or ask for a new one."
          : "Something went wrong.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <h2>ZDS Service</h2>
      <p className="lede">
        Report a fault on your CCTV, gate, intercom or alarm installation.
      </p>

      {stage === "signup" ? (
        <SignUpForm
          onSent={(address) => {
            setEmail(address);
            setStage("code");
          }}
          onCancel={() => setStage("email")}
        />
      ) : (
      <Card>
        {stage === "email" ? (
          <form onSubmit={sendCode}>
            <label htmlFor="email">Your email address</label>
            <input
              id="email"
              type="email"
              inputMode="email"
              autoComplete="email"
              autoCapitalize="none"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
            />
            <div className="actions">
              <button type="submit" disabled={busy || !email}>
                {busy ? <span className="spin" /> : null} Send me a sign-in code
              </button>
            </div>
            <p className="muted" style={{ marginTop: 12 }}>
              We email you a six-digit code. There is no password.
            </p>
            <div className="actions">
              <button type="button" className="quiet" onClick={() => setStage("signup")}>
                New to ZDS? Create an account
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={verify}>
            <Note tone="plain">
              If <strong style={{ display: "inline" }}>{email}</strong> belongs to an
              account, a six-digit code is on its way. It lasts ten minutes.
            </Note>
            <label htmlFor="code">Sign-in code</label>
            <input
              id="code"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]*"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              placeholder="000000"
              style={{ fontSize: 28, letterSpacing: "0.3em", textAlign: "center" }}
            />
            <div className="actions">
              <button type="submit" disabled={busy || code.length < 6}>
                {busy ? <span className="spin" /> : null} Sign in
              </button>
              <button
                type="button"
                className="quiet"
                onClick={() => {
                  setStage("email");
                  setCode("");
                  setProblem(null);
                }}
              >
                Use a different address
              </button>
            </div>
          </form>
        )}

        {problem ? <Note tone="bad">{problem}</Note> : null}
      </Card>
      )}
    </main>
  );
}
