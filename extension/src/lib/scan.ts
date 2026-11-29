import { extractPage } from "./extract.ts";
import { buildJobs, cleanJobs, safeUrl } from "./jobs.ts";
import type { Profile, Scan } from "./types.ts";

export type ScanProblem = "needs-click" | "restricted" | "failed" | "timeout";

export class ScanError extends Error {
  readonly problem: ScanProblem;
  constructor(problem: ScanProblem) {
    super(problem);
    this.problem = problem;
  }
}

export function classify(message: string): ScanProblem {
  if (/chrome:\/\/|edge:\/\/|about:|chrome-extension:|extensions gallery|cannot be scripted|error page|devtools/i.test(message)) return "restricted";
  if (/cannot access|permission|activeTab/i.test(message)) return "needs-click";
  return "failed";
}

export async function activeTabId(): Promise<number | undefined> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab?.id;
}

export async function scanTab(tabId: number, profile: Profile): Promise<Scan> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let result: unknown;
  try {
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new ScanError("timeout")), 15000);
    });
    const run = chrome.scripting.executeScript({ target: { tabId }, func: extractPage });
    [{ result }] = await Promise.race([run, timeout]);
  } catch (e) {
    throw e instanceof ScanError ? e : new ScanError(classify(e instanceof Error ? e.message : ""));
  } finally {
    clearTimeout(timer);
  }
  const page = (result ?? {}) as { url?: unknown; title?: unknown; jobs?: unknown };
  return {
    id: crypto.randomUUID(),
    // Fragments can hold sign-in tokens, and aren't needed.
    url: safeUrl(page.url).split("#")[0],
    title: typeof page.title === "string" ? page.title.slice(0, 200) : "",
    at: Date.now(),
    jobs: buildJobs(cleanJobs(page.jobs), profile),
  };
}
