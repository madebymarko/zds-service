/**
 * Live in-app updates.
 *
 * `GET /events` is server-sent events backed by Postgres LISTEN/NOTIFY. The
 * channels are chosen by the server from the signed-in user's role — the
 * browser subscribes to nothing of its own choosing and filters nothing.
 *
 * EventSource reconnects by itself, and each event only says "this fault
 * changed", so a reconnect re-fetches rather than replaying: a dropped
 * connection cannot duplicate anything.
 */
import { useEffect } from "react";

export function useLiveUpdates(onChange: () => void | Promise<void>): void {
  useEffect(() => {
    const source = new EventSource("/api/events", { withCredentials: true });

    const handle = () => {
      void onChange();
    };
    source.addEventListener("fault", handle);

    return () => {
      source.removeEventListener("fault", handle);
      source.close();
    };
  }, [onChange]);
}
