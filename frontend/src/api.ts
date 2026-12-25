import type {
  CallResponse,
  CaseLibrary,
  CommandResult,
  CreateSessionRequest,
  CreateSessionResponse,
  DirectorsCut,
  // GenerationJob, // casegen disabled
  Health,
  Snapshot,
  TwilioToken,
  UiCommand,
} from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  token?: string;
}

function describeDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : JSON.stringify(d)))
      .join("; ");
  }
  return detail === undefined ? "" : JSON.stringify(detail);
}

async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.token) headers.Authorization = `Bearer ${opts.token}`;
  let res: Response;
  try {
    res = await fetch(path, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the precinct server. Is the backend running on port 8000?");
  }
  if (!res.ok) {
    let message = res.statusText || `HTTP ${res.status}`;
    try {
      const data = (await res.json()) as { detail?: unknown };
      message = describeDetail(data.detail) || message;
    } catch {
      // non-JSON error body; keep the status text
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as T;
}

const sessionPath = (sid: string, rest: string) => `/api/sessions/${encodeURIComponent(sid)}${rest}`;

export const api = {
  health: () => request<Health>("/api/health"),
  cases: () => request<CaseLibrary>("/api/cases"),
  // casegen disabled: single offline story mode
  // generateCase: (theme: string, suspects: 3 | 4) =>
  //   request<GenerationJob>("/api/cases/generate", { method: "POST", body: { theme, suspects } }),
  // job: (jobId: string) => request<GenerationJob>(`/api/cases/jobs/${encodeURIComponent(jobId)}`),
  createSession: (body: CreateSessionRequest) => request<CreateSessionResponse>("/api/sessions", { method: "POST", body }),
  snapshot: (sid: string, token: string) => request<Snapshot>(sessionPath(sid, "/snapshot"), { token }),
  command: (sid: string, token: string, command: UiCommand) =>
    request<CommandResult>(sessionPath(sid, "/commands"), { method: "POST", body: command, token }),
  callMe: (sid: string, token: string, toNumber: string) =>
    request<CallResponse>(sessionPath(sid, "/call"), { method: "POST", body: { to_number: toNumber }, token }),
  directorsCut: (sid: string, token: string) => request<DirectorsCut>(sessionPath(sid, "/directors-cut"), { token }),
  twilioToken: (sid: string, token: string) =>
    request<TwilioToken>(`/api/twilio/token?sid=${encodeURIComponent(sid)}`, { token }),
};

/** Same-origin WebSocket URL (the Vite dev server proxies /ws to the backend). */
export function wsUrl(path: string, params?: Record<string, string>): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const query = params ? `?${new URLSearchParams(params).toString()}` : "";
  return `${proto}//${window.location.host}${path}${query}`;
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}
