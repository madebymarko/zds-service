import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { enablePush, currentState, isIos, isStandalone, type PushState } from "../push";
import { useSession } from "../session";
import { Card, Note } from "./bits";

/** What each role is told notifications are for. */
function whatFor(role: string | undefined) {
  if (role === "technician") return "new jobs assigned to you, jobs reassigned or cancelled";
  if (role === "office")
    return "new faults, assignments, resolved jobs, invoices, feedback and job cards";
  return "a technician assigned, your fault resolved and its invoice, and a finished installation";
}

export function usePushState() {
  const [state, setState] = useState<PushState>("loading");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    void currentState().then(setState);
  }, []);

  async function enable() {
    setBusy(true);
    setProblem(null);
    try {
      setState(await enablePush());
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Could not turn notifications on.");
    } finally {
      setBusy(false);
    }
  }

  return { state, busy, problem, enable };
}

/** Installing to the home screen: needed on iPhone for push, nice on Android. */
export function InstallCard() {
  const installed = isStandalone();
  const ios = isIos();
  return (
    <Card>
      <h3>Install ZDS on this phone</h3>
      {installed ? (
        <Note tone="good">ZDS is installed on this device.</Note>
      ) : ios ? (
        <>
          <p className="muted">
            On iPhone and iPad, notifications only work once ZDS is on your Home Screen:
          </p>
          <ol className="muted" style={{ paddingLeft: 20, lineHeight: 1.9 }}>
            <li>
              In <strong>Safari</strong>, tap the <strong>Share</strong> button (the square
              with an arrow out of it).
            </li>
            <li>
              Scroll down and tap <strong>Add to Home Screen</strong>, then <strong>Add</strong>.
            </li>
            <li>
              Open <strong>ZDS</strong> from your Home Screen and turn notifications on there.
            </li>
          </ol>
          <Note tone="warn">
            It must be Safari, and iOS 16.4 or later (Settings → General → About).
          </Note>
        </>
      ) : (
        <>
          <p className="muted">Add ZDS to your home screen so it opens like an app.</p>
          <ol className="muted" style={{ paddingLeft: 20, lineHeight: 1.9 }}>
            <li>
              Open the browser menu (<strong>⋮</strong>).
            </li>
            <li>
              Tap <strong>Install app</strong>, or <strong>Add to Home screen</strong>.
            </li>
          </ol>
        </>
      )}
    </Card>
  );
}

export function NotificationsCard() {
  const { me } = useSession();
  const { state, busy, problem, enable } = usePushState();

  return (
    <Card>
      <h3>Notifications</h3>
      {state === "loading" ? (
        <p className="muted">Checking this device…</p>
      ) : state === "on" ? (
        <Note tone="good">
          Notifications are on for this device, even when ZDS is closed. You will hear about{" "}
          {whatFor(me?.role)}.
        </Note>
      ) : state === "install-first" ? (
        <Note tone="warn">
          Add ZDS to your Home Screen first (see above), then open it from there to turn
          notifications on.
        </Note>
      ) : state === "denied" ? (
        <Note tone="bad">
          Notifications are blocked for ZDS on this device.{" "}
          {isIos()
            ? "Turn them on in Settings → Notifications → ZDS."
            : "Turn them on in the browser's site settings (the icon left of the address, or app info for the installed app)."}
        </Note>
      ) : state === "insecure" ? (
        <Note tone="bad">
          Notifications need a secure (https) connection, and this page was opened over plain
          http.
        </Note>
      ) : state === "unsupported" ? (
        <Note tone="plain">This browser cannot receive notifications. Try Chrome or Safari.</Note>
      ) : state === "server-off" ? (
        <Note tone="plain">
          Notifications are not configured on this server yet. You will still see everything
          in the app.
        </Note>
      ) : (
        <>
          <p className="muted">
            Get a notification on this phone, even with ZDS closed, for {whatFor(me?.role)}.
          </p>
          <div className="actions">
            <button onClick={() => void enable()} disabled={busy}>
              {busy ? <span className="spin" /> : null} Turn on notifications
            </button>
          </div>
        </>
      )}
      {problem ? <Note tone="bad">{problem}</Note> : null}
    </Card>
  );
}

/**
 * A one-line nudge at the top of each role's home screen until this device can
 * notify them. Tapping it turns notifications on (or explains what is missing).
 */
export function PushNudge() {
  const navigate = useNavigate();
  const { state, busy, enable } = usePushState();
  const [hidden, setHidden] = useState(false);

  if (hidden || !["off", "install-first"].includes(state)) return null;

  return (
    <Note tone="warn" title="Get alerts on this phone">
      {state === "off" ? (
        <>
          ZDS can notify you even when the app is closed.
          <div className="actions">
            <button onClick={() => void enable()} disabled={busy}>
              {busy ? <span className="spin" /> : null} Turn on notifications
            </button>
            <button className="quiet" onClick={() => setHidden(true)}>
              Not now
            </button>
          </div>
        </>
      ) : (
        <>
          On iPhone, add ZDS to your Home Screen to get notifications.
          <div className="actions">
            <button onClick={() => navigate("/account")}>Show me how</button>
            <button className="quiet" onClick={() => setHidden(true)}>
              Not now
            </button>
          </div>
        </>
      )}
    </Note>
  );
}
