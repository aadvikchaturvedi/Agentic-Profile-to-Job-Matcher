import { getClientId } from "./clientId";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("X-Client-Id", getClientId());
  return fetch(API_BASE + path, { ...init, headers });
}

async function requireOk(res: Response, fallback: string): Promise<Response> {
  if (res.ok) return res;
  const err = await res.json().catch(() => ({}));
  // FastAPI validation errors put a list in detail.
  throw new Error(typeof err.detail === "string" ? err.detail : fallback);
}

/** The API's stored timestamps are UTC but may lack an offset. */
export function parseUtc(value: string): Date {
  return new Date(/Z|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`);
}

export interface RunSummary {
  id: string;
  url: string;
  domain: string;
  status: string;
  duration_ms: number | null;
  job_count: number;
  started_at: string | null;
  created_at: string;
  latest_event: string | null;
}

export interface JobMatchInfo {
  match_score: number | null;
  matched_skills: string[];
  missing_skills: string[];
  improvement_notes: string;
  llm_scored: boolean;
}

export interface JobRecord {
  id: string;
  title: string;
  company: string;
  location_type: string;
  location_raw: string | null;
  salary_min: number | null;
  salary_max: number | null;
  currency: string | null;
  tech_stack: string[];
  confidence: number;
  source_url: string;
  match?: JobMatchInfo | null;
}

export interface RunEventRecord {
  id: string;
  agent: string;
  status: string;
  message: string;
  timestamp: string;
}

export interface RunDetail {
  id: string;
  url: string;
  domain: string;
  max_pages: number;
  filters: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  job_count: number;
  error: string | null;
  created_at: string;
  jobs: JobRecord[];
  events: RunEventRecord[];
}

export interface HealthStatus {
  status: string;
  uptime_seconds: number;
  cpu_percent: number;
  memory_percent: number;
  memory_available_mb: number;
  version: string;
}

export interface ResumeInfo {
  id: string;
  filename: string;
  parsed_skills: string[];
  years_experience: number | null;
  seniority_level: string | null;
  titles_held: string[];
  uploaded_at: string;
  is_active: boolean;
}

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await apiFetch(`/api/new/health`, { cache: "no-store" });
  if (!res.ok) throw new Error("Health check failed");
  return res.json();
}

export async function fetchRuns(): Promise<RunSummary[]> {
  const res = await apiFetch(`/api/new/runs`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch runs");
  return res.json();
}

export async function fetchRunDetail(runId: string, includeMatch = false): Promise<RunDetail> {
  const params = includeMatch ? "?include_match=true" : "";
  const res = await apiFetch(`/api/new/runs/${runId}${params}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Run not found");
  return res.json();
}

export async function createRun(url: string, maxPages: number = 3): Promise<{ run_id: string }> {
  const res = await apiFetch(`/api/new/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, max_pages: maxPages }),
  });
  await requireOk(res, "Failed to create run");
  return res.json();
}

export async function pauseRun(runId: string): Promise<void> {
  await requireOk(
    await apiFetch(`/api/new/runs/${runId}/pause`, { method: "POST" }),
    "Could not pause the run",
  );
}

export async function resumeRun(runId: string): Promise<void> {
  await requireOk(
    await apiFetch(`/api/new/runs/${runId}/resume`, { method: "POST" }),
    "Could not resume the run",
  );
}

export async function stopRun(runId: string): Promise<void> {
  await requireOk(
    await apiFetch(`/api/new/runs/${runId}/stop`, { method: "POST" }),
    "Could not stop the run",
  );
}

/** A plain link can't send the ID header, so fetch the file and save it. */
export async function downloadExport(runId: string, format: "csv" | "json"): Promise<void> {
  const res = await requireOk(
    await apiFetch(`/api/new/runs/${runId}/export?format=${format}`),
    "Export failed",
  );
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `jobs_${runId}.${format}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export function getWsUrl(runId: string): string {
  const base = API_BASE.replace(/^http/, "ws");
  return `${base}/ws/new/runs/${runId}`;
}

// Resume API
export async function fetchActiveResume(): Promise<ResumeInfo | null> {
  const res = await apiFetch(`/api/new/resumes/active`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load resume");
  const data = await res.json();
  return data || null;
}

export async function uploadResume(file: File): Promise<ResumeInfo> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await apiFetch(`/api/new/resumes`, {
    method: "POST",
    body: formData,
  });
  await requireOk(res, "Failed to upload resume");
  return res.json();
}

export async function deleteResume(id: string): Promise<void> {
  await requireOk(
    await apiFetch(`/api/new/resumes/${id}`, { method: "DELETE" }),
    "Could not remove the resume",
  );
}
