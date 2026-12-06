// The one client for the Python API (docs/contract.md). Components import from here and
// never call fetch directly. With NEXT_PUBLIC_USE_FIXTURES=1 it serves web/fixtures.

import type {
  AccountType,
  AskResponse,
  ChatTurn,
  DatasetsResponse,
  Days,
  ForecastResponse,
  Summary,
  UploadFiles,
  UploadResponse,
} from "./types";

const USE_FIXTURES = process.env.NEXT_PUBLIC_USE_FIXTURES === "1";
const BASE = "/api";

export class ApiError extends Error {
  code: string;
  status: number;
  details: unknown[];

  constructor(status: number, code: string, message: string, details: unknown[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(0, "network", "Can't reach the forecast service. Is the API running?");
  }
  if (!res.ok) {
    let code = "http_error";
    let message = `Request failed (${res.status}).`;
    let details: unknown[] = [];
    try {
      const body = await res.json();
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        details = body.error.details ?? [];
      }
    } catch {
      // not JSON: keep the generic message
    }
    throw new ApiError(res.status, code, message, details);
  }
  return (await res.json()) as T;
}

function postJson<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// ---------------------------------------------------------------- fixtures

let fixtureScenario = false;
let fixtureActive: string | null = "danger";

async function fixture<T>(name: string): Promise<T> {
  const mod = await import(`../fixtures/${name}.json`);
  await new Promise((r) => setTimeout(r, 250)); // feel like a network call
  return structuredClone(mod.default) as T;
}

// ---------------------------------------------------------------- endpoints

export async function getDatasets(): Promise<DatasetsResponse> {
  if (USE_FIXTURES) {
    const data = await fixture<DatasetsResponse>("datasets");
    return { ...data, active: fixtureActive };
  }
  return request("/datasets");
}

export async function selectDataset(id: string): Promise<{ active: string }> {
  if (USE_FIXTURES) {
    fixtureActive = id;
    fixtureScenario = false;
    return { active: id };
  }
  return postJson("/datasets/select", { id });
}

/** Step 1: call without tags to validate and preview. Step 2: call again with tags to load. */
export async function uploadFiles(
  files: UploadFiles,
  accountTags?: Record<string, AccountType>,
): Promise<UploadResponse> {
  if (USE_FIXTURES) {
    if (files.accounts.name.toLowerCase().includes("bad")) return fixture("upload-invalid");
    if (accountTags) {
      fixtureActive = "upload";
      fixtureScenario = false;
      return fixture("upload-loaded");
    }
    return fixture("upload-needs-tagging");
  }
  const form = new FormData();
  form.append("accounts", files.accounts);
  form.append("transactions", files.transactions);
  if (files.invoices) form.append("invoices", files.invoices);
  if (accountTags) form.append("account_tags", JSON.stringify(accountTags));
  return request("/upload", { method: "POST", body: form });
}

export async function getForecast(days: Days): Promise<ForecastResponse> {
  if (USE_FIXTURES) return fixture(`forecast-${days}${fixtureScenario ? "-scenario" : ""}`);
  return request(`/forecast?days=${days}`);
}

export async function getSummary(): Promise<Summary> {
  if (USE_FIXTURES) return fixture(fixtureScenario ? "summary-scenario" : "summary");
  return request("/summary");
}

export async function ask(question: string, history: ChatTurn[] = []): Promise<AskResponse> {
  if (USE_FIXTURES) {
    if (/late|delay|processor/i.test(question)) {
      fixtureScenario = true;
      const res = await fixture<AskResponse>("ask");
      return { ...res, question };
    }
    const res = await fixture<AskResponse>("ask-not-understood");
    const current = fixtureScenario ? (await fixture<AskResponse>("ask")).scenario : null;
    return { ...res, question, scenario: current };
  }
  return postJson("/ask", { question, history });
}

export async function reset(): Promise<{ active: string | null; scenario: null }> {
  if (USE_FIXTURES) {
    fixtureScenario = false;
    return { active: fixtureActive, scenario: null };
  }
  return postJson("/reset", {});
}
