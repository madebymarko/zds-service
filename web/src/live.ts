/**
 * Live in-app updates.
 *
 * `GET /events` is server-sent events backed by Postgres LISTEN/NOTIFY. The
 * channels are chosen by the server from the signed-in user's role — the
 * browser subscribes to nothing of its own choosing and filters nothing.
 *
 * Each event only says "something changed", so the page re-fetches rather
 * than replaying. That makes catching up cheap, and it happens whenever an
 * update could have been missed:
 *
 * - the stream (re)connects: EventSource reconnects by itself after a drop;
 * - the app comes back to the foreground: a phone suspends a backgrounded
 *   app's connection, and events sent meanwhile are gone;
 * - a push notification arrives while the app is open (sw.ts forwards it):
 *   a second path for the same news, for networks that hold back the stream.
 */
import { useEffect } from "react";

export function useLiveUpdates(onChange: () => void | Promise<void>): void {
  useEffect(() => {
    const refresh = () => {
      void onChange();
    };
    const source = new EventSource("/api/events", { withCredentials: true });
    let opened = false;
    const onOpen = () => {
      // The first open is the page's own load; later ones are reconnects.
      if (opened) refresh();
      opened = true;
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    const onWorkerMessage = (event: MessageEvent) => {
      if ((event.data as { type?: string } | null)?.type === "push") refresh();
    };

    source.addEventListener("open", onOpen);
    source.addEventListener("fault", refresh);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", refresh);
    navigator.serviceWorker?.addEventListener("message", onWorkerMessage);

    return () => {
      source.removeEventListener("open", onOpen);
      source.removeEventListener("fault", refresh);
      source.close();
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", refresh);
      navigator.serviceWorker?.removeEventListener("message", onWorkerMessage);
    };
  }, [onChange]);
}
