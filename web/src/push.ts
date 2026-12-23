/**
 * Web Push on this device: whether it can work here, turning it on, and keeping
 * the server's copy of the subscription current.
 *
 * Notifications arrive with the app closed: the service worker (sw.ts) wakes
 * for each push and shows it. What differs by platform is getting there:
 *
 * - Android (Chrome, Edge, Samsung Internet, Firefox): works in the browser
 *   tab or installed, once the person allows notifications.
 * - iPhone and iPad (iOS/iPadOS 16.4+): works ONLY once ZDS is added to the
 *   Home Screen from Safari and opened from there. In a Safari tab the Push API
 *   does not exist, so the app says "add to Home Screen" instead of failing.
 *
 * Both need HTTPS (localhost is exempt, which is why desktop dev works).
 */
import { api } from "./api/client";

export type PushState =
  | "loading"
  | "on" // subscribed, and the server has it
  | "off" // can be turned on with one tap
  | "denied" // the person blocked notifications; only settings can undo it
  | "install-first" // iOS in a Safari tab: add to Home Screen first
  | "insecure" // plain http on a non-localhost address
  | "unsupported" // this browser has no Web Push
  | "server-off"; // the server has no VAPID keys

export const isIos = () =>
  /iphone|ipad|ipod/i.test(navigator.userAgent) ||
  // iPadOS 13+ reports as a Mac, but a touch-capable one.
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

export const isStandalone = () =>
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

function keysOf(subscription: PushSubscription) {
  const json = subscription.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
  return json;
}

function platformState(): PushState | null {
  if (!window.isSecureContext) return "insecure";
  const capable = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  if (!capable) return isIos() && !isStandalone() ? "install-first" : "unsupported";
  if (Notification.permission === "denied") return "denied";
  return null;
}

let config: Promise<{ enabled: boolean; public_key: string | null }> | null = null;
const pushConfig = () => (config ??= api.push.config());

/** Where this device stands. Does not prompt. */
export async function currentState(): Promise<PushState> {
  const blocked = platformState();
  if (blocked) return blocked;
  const { enabled } = await pushConfig();
  if (!enabled) return "server-off";
  if (Notification.permission !== "granted") return "off";
  const registration = await navigator.serviceWorker.ready;
  return (await registration.pushManager.getSubscription()) ? "on" : "off";
}

async function subscribeAndSave(): Promise<void> {
  const { public_key } = await pushConfig();
  if (!public_key) throw new Error("Notifications are not configured on the server.");
  const registration = await navigator.serviceWorker.ready;
  const key = urlBase64ToUint8Array(public_key);
  let subscription = await registration.pushManager.getSubscription();
  // A subscription made with an older server key cannot be used: replace it.
  const oldKey = subscription?.options.applicationServerKey;
  if (subscription && oldKey && !sameBytes(new Uint8Array(oldKey), key)) {
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ??= await subscribeWithRetry(registration, key, public_key);
  const { endpoint, keys } = keysOf(subscription);
  await api.push.subscribe(endpoint, keys);
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * iOS's push service sometimes fails the first request on a device ("Failed
 * due to internal service error", an AbortError) and succeeds moments later,
 * so try a few times, once with the key as text, which Safari also accepts.
 * The last error is reported with its name, so a failure can be diagnosed.
 */
async function subscribeWithRetry(
  registration: ServiceWorkerRegistration,
  key: Uint8Array<ArrayBuffer>,
  keyText: string,
): Promise<PushSubscription> {
  const attempts: (Uint8Array<ArrayBuffer> | string)[] = [key, key, keyText];
  let last: unknown = null;
  for (const [i, applicationServerKey] of attempts.entries()) {
    if (i > 0) await pause(1500 * i);
    try {
      return await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey,
      });
    } catch (error) {
      last = error;
      // A refusal is final; only a service failure is worth repeating.
      if (error instanceof DOMException && error.name === "NotAllowedError") break;
    }
  }
  const name = last instanceof DOMException ? last.name : "Error";
  const message = last instanceof Error ? last.message : String(last);
  throw new Error(`The phone's push service refused: ${name}: ${message}`);
}

function sameBytes(a: Uint8Array, b: Uint8Array) {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

/**
 * Ask, subscribe, and tell the server. Must run from a tap: iOS refuses a
 * permission prompt that no gesture started.
 */
export async function enablePush(): Promise<PushState> {
  const blocked = platformState();
  if (blocked) return blocked;
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return permission === "denied" ? "denied" : "off";
  await subscribeAndSave();
  return "on";
}

/**
 * On every launch while signed in: if notifications were allowed, make sure the
 * server holds this device's current subscription, for this user. Covers a
 * renewed subscription, a rotated server key, a row the server retired after a
 * 410, and a shared phone where someone else signed in. Never prompts.
 */
export async function syncPush(): Promise<void> {
  try {
    if (platformState() || Notification.permission !== "granted") return;
    if (!(await pushConfig()).enabled) return;
    await subscribeAndSave();
  } catch {
    // Best effort; the Account page shows the real state and a retry.
  }
}

/** On sign-out: this device stops receiving the signed-out person's alerts. */
export async function forgetPush(): Promise<void> {
  try {
    if (!("serviceWorker" in navigator)) return;
    const registration = await navigator.serviceWorker.getRegistration();
    const subscription = await registration?.pushManager.getSubscription();
    if (!subscription) return;
    const { endpoint, keys } = keysOf(subscription);
    await api.push.unsubscribe(endpoint, keys);
    await subscription.unsubscribe();
  } catch {
    // Signing out must not fail because of push.
  }
}
