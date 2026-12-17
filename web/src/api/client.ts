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
export type QuoteOut = Schemas["QuoteOut"];
export type ReportedFaultOut = Schemas["ReportedFaultOut"];
export type InvoiceOut = Schemas["InvoiceOut"];
export type PartOut = Schemas["PartOut"];
export type ChatStatusOut = Schemas["ChatStatusOut"];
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

export const api = {
  auth: {
    requestCode: (email: string) =>
      post<{ sent: boolean; message: string }>("/auth/request-code", { email }),
    verify: (email: string, code: string) =>
      post<Me>("/auth/verify", { email, code }),
    me: () => get<Me>("/auth/me"),
    signOut: () => post<{ ok: boolean }>("/auth/sign-out"),
  },
  faults: {
    list: (state?: State) =>
      get<FaultOut[]>(`/faults${state ? `?state=${state}` : ""}`),
    get: (id: string) => get<FaultDetailOut>(`/faults/${id}`),
    /**
     * Describing the fault is only the first half of reporting it: the reply
     * carries the quote, and the client has to accept that to finish. See
     * Invariant 1 in CLAUDE.md.
     */
    report: (installation_id: string, description: string, classification?: string | null) =>
      post<ReportedFaultOut>("/faults", { installation_id, description, classification }),
    installations: () => get<InstallationOut[]>("/faults/installations/mine"),
    assign: (id: string, technician_id: string | null) =>
      post<FaultOut>(`/faults/${id}/assign`, { technician_id }),
    cancel: (id: string, reason?: string) =>
      post<FaultOut>(`/faults/${id}/cancel`, { reason: reason ?? null }),
    reopen: (id: string, description: string) =>
      post<ReportedFaultOut>(`/faults/${id}/reopen`, { description }),
    technicians: (id: string) =>
      get<{ id: string; name: string; open_jobs: number }[]>(`/faults/${id}/technicians`),
    parts: (id: string) => get<PartOut[]>(`/faults/${id}/parts`),
  },
  quotes: {
    issue: (faultId: string) => post<QuoteOut>(`/faults/${faultId}/quote`),
    get: (faultId: string) => get<QuoteOut>(`/faults/${faultId}/quote`),
    accept: (faultId: string) => post<QuoteOut>(`/faults/${faultId}/quote/accept`),
    decline: (faultId: string, reason?: string) =>
      post<QuoteOut>(`/faults/${faultId}/quote/decline`, { reason: reason ?? null }),
  },
  jobs: {
    mine: () => get<FaultOut[]>("/jobs/mine"),
    start: (faultId: string) => post<FaultOut>(`/faults/${faultId}/start`),
    logPart: (faultId: string, description: string, part_cost: number) =>
      post<PartOut>(`/faults/${faultId}/parts`, { description, part_cost }),
    removePart: (faultId: string, partId: string) =>
      request<{ ok: boolean }>(`/faults/${faultId}/parts/${partId}`, { method: "DELETE" }),
    warrantyPreview: (faultId: string) =>
      get<WarrantyPreview>(`/faults/${faultId}/warranty-preview`),
    resolve: (faultId: string, reason?: string) =>
      post<FaultOut>(`/faults/${faultId}/resolve`, { reason: reason ?? null }),
    close: (faultId: string) => post<InvoiceOut>(`/faults/${faultId}/close`),
  },
  invoices: {
    list: () => get<InvoiceOut[]>("/invoices"),
    forFault: (faultId: string) => get<InvoiceOut>(`/faults/${faultId}/invoice`),
    markPaid: (invoiceId: string) => post<InvoiceOut>(`/invoices/${invoiceId}/paid`),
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
  },
};

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface WarrantyPreview {
  available: boolean;
  site_name?: string;
  installed_on?: string;
  parts_logged?: number;
  call_out_waived?: boolean;
  as_things_stand?: { applied: boolean; reason: string };
  if_you_add_a_part?: { applied: boolean; reason: string };
  warning?: string | null;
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
