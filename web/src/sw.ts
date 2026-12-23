/// <reference lib="webworker" />
/**
 * The service worker: push notifications, and caching the app shell so it opens
 * offline.
 *
 * Written by hand rather than generated, because a generated worker cannot
 * handle push — and on iOS, push only works at all once the app has been added
 * to the Home Screen.
 */
import { NavigationRoute, registerRoute } from "workbox-routing";
import { createHandlerBoundToURL, precacheAndRoute } from "workbox-precaching";

declare const self: ServiceWorkerGlobalScope;

// Injected by vite-plugin-pwa's injectManifest build.
precacheAndRoute(self.__WB_MANIFEST);

/**
 * This is a single-page app: /faults/<id> is a client-side route, not a file.
 * Without this, opening the app offline on anything but "/" would fail, which
 * is exactly the case a technician hits at a gate with no signal.
 *
 * API calls are excluded — a stale shell is useful, a stale invoice is not.
 */
registerRoute(
  new NavigationRoute(createHandlerBoundToURL("index.html"), {
    denylist: [/^\/api\//],
  }),
);

self.addEventListener("install", () => {
  void self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

interface PushBody {
  title?: string;
  body?: string;
  tag?: string;
  url?: string;
  kind?: string;
}

self.addEventListener("push", (event) => {
  let payload: PushBody = {};
  try {
    payload = (event.data?.json() ?? {}) as PushBody;
  } catch {
    payload = {
      title: "ZDS",
      body: event.data?.text() ?? "There is an update.",
    };
  }

  // Tell any open window, so it re-fetches now rather than waiting on the
  // live stream (which a network may hold back, or a phone may have suspended).
  const tellOpenWindows = self.clients
    .matchAll({ type: "window", includeUncontrolled: true })
    .then((windows) =>
      windows.forEach((w) =>
        w.postMessage({ type: "push", kind: payload.kind }),
      ),
    );

  event.waitUntil(
    Promise.all([
      tellOpenWindows,
      // Always shown, even with the app open: iOS cancels the subscription of a
      // service worker that receives a push and shows nothing.
      self.registration.showNotification(payload.title ?? "ZDS", {
        body: payload.body ?? "There is an update on your fault.",
        icon: "/icon-192.png",
        // Android draws the badge in the status bar as a single-colour mask, so
        // it must be a white shape on transparency, not the full-colour icon.
        badge: "/badge-96.png",
        // The outbox row id. Delivery is at-least-once, so a repeat of the same
        // notification replaces this one instead of stacking a second.
        tag: payload.tag,
        renotify: false,
        data: { url: payload.url ?? "/" },
      } as NotificationOptions),
    ]),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target =
    (event.notification.data as { url?: string } | undefined)?.url ?? "/";

  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({
        type: "window",
        includeUncontrolled: true,
      });
      for (const client of windows) {
        if ("focus" in client) {
          await client.focus();
          if ("navigate" in client) await client.navigate(target);
          return;
        }
      }
      await self.clients.openWindow(target);
    })(),
  );
});

/**
 * The browser replaced or expired the subscription (Chrome and Firefox do this;
 * iOS does not). Re-subscribe with the same server key and tell the server, so
 * pushes keep arriving without the person opening the app. The session cookie
 * goes with the request. If this fails, the app re-syncs on its next launch.
 */
interface SubscriptionChangeEvent extends ExtendableEvent {
  readonly oldSubscription: PushSubscription | null;
  readonly newSubscription: PushSubscription | null;
}

self.addEventListener("pushsubscriptionchange", ((
  event: SubscriptionChangeEvent,
) => {
  event.waitUntil(
    (async () => {
      const subscription =
        event.newSubscription ??
        (await self.registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey:
            event.oldSubscription?.options.applicationServerKey ?? undefined,
        }));
      const body = JSON.stringify(subscription.toJSON());
      await fetch("/api/push/subscribe", {
        method: "POST",
        credentials: "include",
        headers: { "content-type": "application/json" },
        body,
      });
    })().catch(() => undefined),
  );
}) as EventListener);
