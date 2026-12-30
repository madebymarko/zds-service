/**
 * The API client.
 *
 * Types come from `generated/schema.d.ts`, produced by openapi-typescript from
 * the FastAPI schema — run `npm run api:types`. That directory is gitignored:
 * it is generated, never edited.
 *
 * The session is an httpOnly cookie, so every request sends credentials and
 * nothing is ever read from or written to localStorage.
 */
import type { components } from "./generated/schema";

type Schemas = components["schemas"];

export type Me = Schemas["Me"];
export type FaultOut = Schemas["FaultOut"];
export type FaultDetailOut = Schemas["FaultDetailOut"];
export type InstallationOut = Schemas["InstallationOut"];
export type ChargeNoticeOut = Schemas["ChargeNoticeOut"];
export type InvoiceOut = Schemas["InvoiceOut"];
export type InvoiceDocumentOut = Schemas["InvoiceDocumentOut"];
export type InvoiceDraftIn = Schemas["InvoiceDraftIn"];
export type CloseJobIn = Schemas["CloseJobIn"];
export type CloseDraftOut = Schemas["CloseDraftOut"];
export type FaultReportOut = Schemas["FaultReportOut"];
export type PartOut = Schemas["PartOut"];
export type FaultFeedbackIn = Schemas["FaultFeedbackIn"];
export type FeedbackOut = Schemas["FeedbackOut"];
export type FeedbackListOut = Schemas["FeedbackListOut"];
export type FeedbackListItem = Schemas["FeedbackListItem"];
export type ChatStatusOut = Schemas["ChatStatusOut"];
export type SignUpIn = Schemas["SignUpIn"];
export type SiteIn = Schemas["SiteIn"];
export type SiteOut = Schemas["SiteOut"];
export type SystemOut = Schemas["SystemOut"];
export type Kind = SystemOut["kind"];
export type InstallationReportIn = Schemas["InstallationReportIn"];
export type InstallationReportOut = Schemas["InstallationReportOut"];
export type ClientSummaryOut = Schemas["ClientSummaryOut"];
export type JobCardOut = Schemas["JobCardOut"];
export type WeekOut = Schemas["WeekOut"];
export type ClientOut = Schemas["ClientOut"];
export type ClientDetailOut = Schemas["ClientDetailOut"];
export type ClientUpdateIn = Schemas["ClientUpdateIn"];
export type SiteUpdateIn = Schemas["SiteUpdateIn"];
export type MessageIn = Schemas["MessageIn"];
export type MessageOut = Schemas["MessageOut"];
export type AdminIn = Schemas["AdminIn"];
export type AdminUpdateIn = Schemas["AdminUpdateIn"];
export type AdminOut = Schemas["AdminOut"];
export type TechnicianIn = Schemas["TechnicianIn"];
export type TechnicianUpdateIn = Schemas["TechnicianUpdateIn"];
export type TechnicianOut = Schemas["TechnicianOut"];
export type ClassifyOut = Schemas["ClassifyOut"];
export type State = FaultOut["state"];
export type Role = Me["role"];

const BASE = "/api";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(detail);
  }
}

async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });

  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? body.error ?? detail;
    } catch {
      // A non-JSON error body; the status text will have to do.
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const get = <T,>(path: string) => request<T>(path);
const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });

const patch = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: "PATCH", body: JSON.stringify(body) });

export const api = {
  auth: {
    requestCode: (email: string) =>
      post<{ sent: boolean; message: string }>("/auth/request-code", { email }),
    verify: (email: string, code: string) =>
      post<Me>("/auth/verify", { email, code }),
    me: () => get<Me>("/auth/me"),
    /** Says the same whether or not the address already has an account. */
    signUp: (body: SignUpIn) =>
      post<{ sent: boolean; message: string }>("/auth/signup", body),
    signOut: () => post<{ ok: boolean }>("/auth/sign-out"),
  },
  faults: {
    list: (state?: State) =>
      get<FaultOut[]>(`/faults${state ? `?state=${state}` : ""}`),
    get: (id: string) => get<FaultDetailOut>(`/faults/${id}`),
    /**
     * What the client must be shown before logging a fault (Revision 2, rule 1).
     * The server builds it from the fee schedule; the chatbot never states it.
     */
    chargeNotice: (repeatVisit = false) =>
      get<ChargeNoticeOut>(`/faults/charge-notice${repeatVisit ? "?repeat_visit=true" : ""}`),
    /**
     * Log the fault, passing back the notice exactly as it was shown. The
     * server refuses it if the notice has changed since, and otherwise assigns
     * a technician in the same request.
     */
    report: (
      installation_id: string,
      description: string,
      classification: string | null,
      charge_notice_text: string,
    ) =>
      post<FaultOut>("/faults", {
        installation_id,
        description,
        classification,
        charge_notice_text,
      }),
    installations: () => get<InstallationOut[]>("/faults/installations/mine"),
    assign: (id: string, technician_id: string | null, reason?: string) =>
      post<FaultOut>(`/faults/${id}/assign`, { technician_id, reason: reason ?? null }),
    cancel: (id: string, reason?: string) =>
      post<FaultOut>(`/faults/${id}/cancel`, { reason: reason ?? null }),
    reopen: (id: string, description: string, charge_notice_text: string) =>
      post<FaultOut>(`/faults/${id}/reopen`, { description, charge_notice_text }),
    technicians: (id: string) =>
      get<{ id: string; name: string; open_jobs: number }[]>(`/faults/${id}/technicians`),
    parts: (id: string) => get<PartOut[]>(`/faults/${id}/parts`),
    resolution: (id: string) => get<FaultReportOut>(`/faults/${id}/report`),
  },
  jobs: {
    mine: () => get<FaultOut[]>("/jobs/mine"),
    start: (faultId: string) => post<FaultOut>(`/faults/${faultId}/start`),
    closeDraft: (faultId: string) => get<CloseDraftOut>(`/faults/${faultId}/close-draft`),
    close: (faultId: string, body: CloseJobIn) =>
      post<InvoiceOut>(`/faults/${faultId}/close`, body),
  },
  invoices: {
    list: () => get<InvoiceOut[]>("/invoices"),
    forFault: (faultId: string) => get<InvoiceOut>(`/faults/${faultId}/invoice`),
    document: (invoiceId: string) => get<InvoiceDocumentOut>(`/invoices/${invoiceId}`),
    reissue: (invoiceId: string, void_reason: string, invoice: InvoiceDraftIn) =>
      post<InvoiceOut>(`/invoices/${invoiceId}/reissue`, { void_reason, invoice }),
    markPaid: (invoiceId: string) => post<InvoiceOut>(`/invoices/${invoiceId}/paid`),
  },
  sites: {
    list: (clientId?: string) =>
      get<SiteOut[]>(`/sites${clientId ? `?client_id=${clientId}` : ""}`),
    add: (body: SiteIn) => post<SiteOut>("/sites", body),
    addSystems: (siteId: string, systems: Kind[]) =>
      post<SiteOut>(`/sites/${siteId}/systems`, { systems }),
  },
  installations: {
    clients: () => get<ClientSummaryOut[]>("/clients"),
    file: (body: InstallationReportIn) =>
      post<InstallationReportOut>("/installation-reports", body),
    list: () => get<InstallationReportOut[]>("/installation-reports"),
    get: (id: string) => get<InstallationReportOut>(`/installation-reports/${id}`),
    rate: (id: string, rating: number, comment: string | null) =>
      post<FeedbackOut>(`/installation-reports/${id}/feedback`, { rating, comment }),
  },
  jobCards: {
    list: () => get<JobCardOut[]>("/job-cards"),
    week: (of?: string) => get<WeekOut>(`/job-cards/week${of ? `?of=${of}` : ""}`),
  },
  clients: {
    list: () => get<ClientOut[]>("/clients/directory"),
    get: (id: string) => get<ClientDetailOut>(`/clients/${id}`),
    update: (id: string, body: ClientUpdateIn) => patch<ClientDetailOut>(`/clients/${id}`, body),
    updateSite: (id: string, body: SiteUpdateIn) => patch<SiteOut>(`/sites/${id}`, body),
    /** Returns the emails written to this client, newest first. */
    email: (id: string, body: MessageIn) =>
      post<MessageOut[]>(`/clients/${id}/messages`, body),
  },
  mailing: {
    list: () => get<MessageOut[]>("/mailing"),
    send: (body: MessageIn) => post<MessageOut[]>("/mailing", body),
    unsubscribe: (token: string) => post<{ ok: boolean }>("/mailing/unsubscribe", { token }),
  },
  admins: {
    list: () => get<AdminOut[]>("/admins"),
    add: (body: AdminIn) => post<AdminOut>("/admins", body),
    update: (id: string, body: AdminUpdateIn) => patch<AdminOut>(`/admins/${id}`, body),
  },
  technicians: {
    list: () => get<TechnicianOut[]>("/technicians"),
    add: (body: TechnicianIn) => post<TechnicianOut>("/technicians", body),
    update: (id: string, body: TechnicianUpdateIn) =>
      patch<TechnicianOut>(`/technicians/${id}`, body),
  },
  feedback: {
    give: (faultId: string, body: FaultFeedbackIn) =>
      post<FeedbackOut>(`/faults/${faultId}/feedback`, body),
    forFault: (faultId: string) => get<FeedbackOut>(`/faults/${faultId}/feedback`),
    list: (filters: { technician_id?: string; system_kind?: string } = {}) => {
      const query = new URLSearchParams(
        Object.entries(filters).filter((entry): entry is [string, string] => Boolean(entry[1])),
      ).toString();
      return get<FeedbackListOut>(`/feedback${query ? `?${query}` : ""}`);
    },
  },
  chat: {
    status: () => get<ChatStatusOut>("/chat/status"),
    classify: (installation_id: string, history: ChatTurn[]) =>
      post<ClassifyOut>("/chat/classify", { installation_id, history }),
  },
  push: {
    config: () => get<{ enabled: boolean; public_key: string | null }>("/push/config"),
    subscribe: (endpoint: string, keys: { p256dh: string; auth: string }) =>
      post<{ ok: boolean }>("/push/subscribe", { endpoint, keys }),
    unsubscribe: (endpoint: string, keys: { p256dh: string; auth: string }) =>
      post<{ ok: boolean }>("/push/unsubscribe", { endpoint, keys }),
  },
};

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

/**
 * Stream the chatbot's reply over SSE.
 *
 * `onUnavailable` is a normal outcome, not an error: with no API key, or when
 * the API is down, the client just types the fault in their own words. The
 * charge does not depend on the model, so reporting still finishes normally.
 */
export async function streamChatReply(
  installation_id: string,
  history: ChatTurn[],
  handlers: {
    onDelta: (text: string) => void;
    onDone: () => void;
    onUnavailable: (message: string) => void;
  },
): Promise<void> {
  const response = await fetch(`${BASE}/chat/reply`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ installation_id, history }),
  });

  if (!response.ok || !response.body) {
    handlers.onUnavailable("The assistant could not be reached.");
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";

    for (const chunk of chunks) {
      const eventLine = chunk.split("\n").find((l) => l.startsWith("event: "));
      const dataLine = chunk.split("\n").find((l) => l.startsWith("data: "));
      if (!eventLine || !dataLine) continue;
      const event = eventLine.slice(7).trim();
      const data = JSON.parse(dataLine.slice(6));

      if (event === "delta") handlers.onDelta(data.text);
      else if (event === "done") handlers.onDone();
      else if (event === "unavailable") handlers.onUnavailable(data.message);
    }
  }
  handlers.onDone();
}

/**
 * What the technician types ("125.50") to integer cents, or null if it is not
 * an amount. Parsed as text, never through a float.
 */
export function toCents(text: string): number | null {
  const match = /^\s*(\d{1,7})(?:\.(\d{0,2}))?\s*$/.exec(text);
  if (!match) return null;
  return Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
}

/** Integer cents to what goes back in an input: 45000 -> "450.00". */
export function toAmountText(cents: number): string {
  return `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
}

/** Money is integer minor units everywhere. Format it only for display. */
export function money(amount: number, currency = "USD"): string {
  return `${currency} ${(amount / 100).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

/** Timestamps are stored UTC and rendered in Africa/Johannesburg. */
export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-ZA", {
    timeZone: "Africa/Johannesburg",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function day(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-ZA", {
    timeZone: "Africa/Johannesburg",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}
