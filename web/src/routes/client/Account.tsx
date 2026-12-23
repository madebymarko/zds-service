import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { Card, Note } from "../../components/bits";
import { useSession } from "../../session";
import { ClientSites } from "./Sites";

const isIos = () =>
  /iphone|ipad|ipod/i.test(navigator.userAgent) ||
  // iPadOS 13+ reports as a Mac, but a touch-capable one.
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches ||
  ("standalone" in navigator && (navigator as { standalone?: boolean }).standalone === true);

/** VAPID keys arrive base64url-encoded; PushManager wants raw bytes. */
function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
  const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), "=");
  const raw = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

/**
 * Installing to the home screen is part of the handover, not an optional extra:
 * on iOS, Safari delivers Web Push only once the app has been added there.
 */
export function Account() {
  const { me } = useSession();
  const [push, setPush] = useState<{ enabled: boolean; public_key: string | null } | null>(
    null,
  );
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">(
    typeof Notification === "undefined" ? "unsupported" : Notification.permission,
  );
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const ios = isIos();
  const installed = isStandalone();

  useEffect(() => {
    void api.push.config().then(setPush);
  }, []);

  async function enableNotifications() {
    setBusy(true);
    setProblem(null);
    try {
      // Push needs a service worker, and a service worker needs a secure
      // context. Browsers exempt localhost but not a LAN address over plain
      // http, which is exactly how this gets opened on a phone during
      // development. Say that, rather than let the browser's blanket "denied"
      // be reported back as "you have blocked notifications".
      if (!window.isSecureContext || !("serviceWorker" in navigator)) {
        setProblem(
          "Notifications need a secure connection (https). This page was opened over " +
            "plain http, so the browser will not allow them here.",
        );
        return;
      }
      if (typeof Notification === "undefined") {
        setProblem("This browser does not support notifications.");
        return;
      }
      const granted = await Notification.requestPermission();
      setPermission(granted);
      if (granted !== "granted") {
        setProblem("Notifications are blocked. You can turn them on in browser settings.");
        return;
      }

      const registration = await navigator.serviceWorker.ready;
      const existing = await registration.pushManager.getSubscription();
      const subscription =
        existing ??
        (await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(push!.public_key!),
        }));

      const json = subscription.toJSON() as {
        endpoint: string;
        keys: { p256dh: string; auth: string };
      };
      await api.push.subscribe(json.endpoint, json.keys);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Could not turn notifications on.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h2>Your account</h2>
      <p className="lede">{me?.email}</p>

      <ClientSites />

      <Card>
        <h3>Install ZDS on this phone</h3>
        {installed ? (
          <Note tone="good">
            ZDS is installed on this device. Notifications can reach you here.
          </Note>
        ) : ios ? (
          <>
            <p className="muted">
              On iPhone and iPad, notifications only work once ZDS is on your Home
              Screen. It takes three taps:
            </p>
            <ol className="muted" style={{ paddingLeft: 20, lineHeight: 1.9 }}>
              <li>
                Tap the <strong>Share</strong> button at the bottom of Safari (the square
                with an arrow out of it).
              </li>
              <li>
                Scroll down and tap <strong>Add to Home Screen</strong>.
              </li>
              <li>
                Tap <strong>Add</strong>, then open ZDS from your Home Screen.
              </li>
            </ol>
            <Note tone="warn">
              This must be done in Safari. Chrome and Firefox on iOS cannot add it.
            </Note>
          </>
        ) : (
          <>
            <p className="muted">
              Add ZDS to your home screen so it opens like an app and can notify you.
            </p>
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

      <Card>
        <h3>Notifications</h3>
        {!push?.enabled ? (
          <Note tone="plain">
            Notifications are not configured on this server yet. You will still see
            everything in the app.
          </Note>
        ) : permission === "granted" ? (
          <Note tone="good">
            Notifications are on for this device. We will tell you when a technician
            is assigned, when your fault is resolved and the invoice is ready, and when
            an installation is finished.
          </Note>
        ) : ios && !installed ? (
          <Note tone="warn">
            Add ZDS to your Home Screen first, then open it from there to turn
            notifications on.
          </Note>
        ) : (
          <>
            <p className="muted">
              We will only notify you about your own work: a technician assigned, a
              fault resolved and its invoice, and a finished installation.
            </p>
            <div className="actions">
              <button onClick={() => void enableNotifications()} disabled={busy}>
                {busy ? <span className="spin" /> : null} Turn on notifications
              </button>
            </div>
          </>
        )}
        {problem ? <Note tone="bad">{problem}</Note> : null}
      </Card>
    </>
  );
}
