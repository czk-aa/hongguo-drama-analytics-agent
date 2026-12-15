import type {
  AskDone,
  DashboardData,
  DashboardIndex,
  Health,
  Session,
  StageEvent,
} from "@/types";

function redirectToLogin() {
  if (window.location.pathname.startsWith("/app/login")) return;
  const next = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  window.location.replace(`/app/login?next=${encodeURIComponent(next)}`);
}

async function fetchJson<T>(url: string, signal?: AbortSignal, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    signal,
    headers: { Accept: "application/json", ...(init?.headers || {}) },
  });
  if (response.status === 401) redirectToLogin();
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: string };
      detail = body.detail || detail;
    } catch {
      /* 非 JSON 错误响应，保留 statusText */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const api = {
  health: (signal?: AbortSignal) => fetchJson<Health>("/api/health", signal),
  session: (signal?: AbortSignal) => fetchJson<Session>("/api/auth/session", signal),
  login: (token: string) =>
    fetchJson<Session>("/api/auth/login", undefined, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    }),
  logout: () => fetchJson<{ ok: boolean }>("/api/auth/logout", undefined, { method: "POST" }),
  dashboards: (signal?: AbortSignal) => fetchJson<DashboardIndex[]>("/api/dashboards", signal),
  dashboard: (key: string, days: number, signal?: AbortSignal) =>
    fetchJson<DashboardData>(`/api/dashboard/${encodeURIComponent(key)}?days=${days}`, signal),
  reportUrl: (days: number) => `/api/report?days=${days}&format=html`,
};

interface StreamHandlers {
  onStage: (stage: StageEvent) => void;
  onDone: (done: AskDone) => void;
  onError: (message: string) => void;
}

function parseBlock(block: string): { event: string; data: string } | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (!dataLines.length) return null;
  return { event, data: dataLines.join("\n") };
}

export async function askStream(
  question: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ question }),
    signal,
  });
  if (!response.ok) {
    if (response.status === 401) redirectToLogin();
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: string };
      detail = body.detail || detail;
    } catch {
      /* 保留 statusText */
    }
    throw new Error(detail);
  }
  if (!response.body) throw new Error("当前浏览器不支持流式响应");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatch = (block: string) => {
    const parsed = parseBlock(block);
    if (!parsed) return;
    let payload: unknown;
    try {
      payload = JSON.parse(parsed.data);
    } catch {
      return;
    }
    if (parsed.event === "stage") {
      handlers.onStage(payload as StageEvent);
    } else if (parsed.event === "done") {
      handlers.onDone(payload as AskDone);
    } else if (parsed.event === "error") {
      const message = (payload as { message?: string }).message || "分析失败";
      handlers.onError(message);
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index = buffer.indexOf("\n\n");
    while (index >= 0) {
      dispatch(buffer.slice(0, index));
      buffer = buffer.slice(index + 2);
      index = buffer.indexOf("\n\n");
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) dispatch(buffer);
}
