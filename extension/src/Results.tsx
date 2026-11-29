import { useEffect, useMemo, useRef, useState } from "react";
import { JobCard } from "./JobCard.tsx";
import { aiAvailability, MAX_AI_JOBS, reviewJobs } from "./lib/ai.ts";
import { download, toCsv, toJson, toText } from "./lib/share.ts";
import type { Job, Profile, Scan } from "./lib/types.ts";

export function Results({ scan, profile, onChange }: { scan: Scan; profile: Profile; onChange: (s: Scan) => Promise<void> }) {
  const [query, setQuery] = useState("");
  const [place, setPlace] = useState("");
  const [strong, setStrong] = useState(false);
  const [note, setNote] = useState("");

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return scan.jobs.filter(
      (j) =>
        (!q || [j.title, j.company, j.location, ...j.skills].some((s) => s.toLowerCase().includes(q))) &&
        (!place || j.workplace === place) &&
        (!strong || (!j.match.limited && j.match.score >= 70)),
    );
  }, [scan.jobs, query, place, strong]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(toText(shown));
      setNote(`Copied ${shown.length} ${shown.length === 1 ? "job" : "jobs"}.`);
    } catch {
      setNote("Copying didn't work. Try Export instead.");
    }
  }

  if (!scan.jobs.length) {
    return (
      <div className="center">
        <h2>No jobs found on this page</h2>
        <p>Open a page that lists jobs, or a single job, and wait for it to load fully. If the jobs sit inside a frame, open that frame in its own tab.</p>
      </div>
    );
  }
  return (
    <section>
      <h2 className="results-title">{scan.jobs.length} {scan.jobs.length === 1 ? "job" : "jobs"} on {host(scan.url)}</h2>
      <div className="filters">
        <label className="visually-hidden" htmlFor="q">Filter by title, company, place or skill</label>
        <input id="q" type="search" placeholder="Filter jobs" value={query} onChange={(e) => setQuery(e.target.value)} />
        <div className="row">
          <label className="visually-hidden" htmlFor="place">Workplace</label>
          <select id="place" value={place} onChange={(e) => setPlace(e.target.value)}>
            <option value="">Anywhere</option><option>Remote</option><option>Hybrid</option><option>On-site</option>
          </select>
          <button type="button" aria-pressed={strong} onClick={() => setStrong(!strong)}>70%+ only</button>
        </div>
      </div>
      <AiReview key={scan.id} scan={scan} jobs={shown} profile={profile} onChange={onChange} />
      <p role="status" className="muted">{shown.length === scan.jobs.length ? "" : `Showing ${shown.length} of ${scan.jobs.length}. `}{note}</p>
      {shown.length ? (
        <ul className="cards" role="list">{shown.map((j) => <JobCard key={j.id} job={j} />)}</ul>
      ) : (
        <div className="center">
          <p>No jobs match these filters.</p>
          <button type="button" onClick={() => { setQuery(""); setPlace(""); setStrong(false); }}>Clear filters</button>
        </div>
      )}
      {shown.length > 0 && (
        <div className="row" role="group" aria-label="Share results">
          <button type="button" onClick={() => void copy()}>Copy</button>
          <button type="button" onClick={() => { download("jobs.csv", "text/csv", toCsv(shown)); setNote("Exported jobs.csv."); }}>Export CSV</button>
          <button type="button" onClick={() => { download("jobs.json", "application/json", toJson(shown)); setNote("Exported jobs.json."); }}>Export JSON</button>
        </div>
      )}
    </section>
  );
}

const host = (url: string) => {
  try {
    return new URL(url).hostname;
  } catch {
    return "this page";
  }
};

type AiState = { step: "idle" | "done" | "stopped" } | { step: "error" } | { step: "download"; value: number } | { step: "review"; done: number; total: number };

function AiReview({ scan, jobs, profile, onChange }: { scan: Scan; jobs: Job[]; profile: Profile; onChange: (s: Scan) => Promise<void> }) {
  const [available, setAvailable] = useState<"unavailable" | "downloadable" | "available">("unavailable");
  const [state, setState] = useState<AiState>({ step: "idle" });
  const abort = useRef<AbortController | null>(null);
  const start = useRef<HTMLButtonElement>(null);
  const refocus = useRef(false);

  useEffect(() => {
    let live = true;
    void (async () => {
      const a = await aiAvailability();
      if (live) setAvailable(a);
    })();
    return () => {
      live = false;
      abort.current?.abort();
    };
  }, []);
  useEffect(() => {
    // The Cancel button disappears while focused, so put focus somewhere useful.
    if (refocus.current && start.current) {
      refocus.current = false;
      start.current.focus();
    }
  });

  if (available === "unavailable") return null;
  const total = Math.min(jobs.length, MAX_AI_JOBS);

  async function run() {
    const controller = (abort.current = new AbortController());
    let current = scan;
    setState(available === "available" ? { step: "review", done: 0, total } : { step: "download", value: 0 });
    try {
      await reviewJobs(jobs, profile, controller.signal, {
        download: (value) => setState((s) => (s.step === "review" ? s : { step: "download", value })),
        start: () => { setAvailable("available"); setState({ step: "review", done: 0, total }); },
        result: (id, ai, done) => {
          if (controller.signal.aborted) return;
          current = { ...current, jobs: current.jobs.map((j) => (j.id === id ? { ...j, ai } : j)) };
          void onChange(current);
          setState({ step: "review", done, total });
        },
      });
      setState({ step: "done" });
    } catch {
      setState({ step: controller.signal.aborted ? "stopped" : "error" });
    }
  }

  const busy = state.step === "download" || state.step === "review";
  return (
    <div className="ai-box">
      {busy ? (
        <>
          <label className="grow">
            {state.step === "download" ? "Downloading Chrome's AI model" : `Reviewing ${state.done} of ${state.total}`}
            <progress max={1} value={state.step === "download" ? state.value : state.done / Math.max(1, state.total)} />
          </label>
          <button type="button" onClick={() => { refocus.current = true; abort.current?.abort(); }}>Cancel</button>
        </>
      ) : (
        <>
          <button ref={start} type="button" aria-disabled={!total} onClick={() => total && void run()}>AI review of the top {total}</button>
          <span className="muted">{available === "downloadable" ? "Free. Needs a one-time download of Chrome's AI model (several GB)." : "Free, and runs on your computer."}</span>
        </>
      )}
      <p role="status" className={state.step === "error" ? "error" : "visually-hidden"}>
        {{ idle: "", download: "", review: "", done: "AI review finished.", stopped: "AI review cancelled.", error: "The AI review didn't finish. Your match scores aren't affected. You can try again." }[state.step]}
      </p>
    </div>
  );
}
