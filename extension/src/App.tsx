import { useCallback, useEffect, useRef, useState } from "react";
import { ResumePicker } from "./ResumePicker.tsx";
import { Results } from "./Results.tsx";
import { Settings } from "./Settings.tsx";
import { buildJobs } from "./lib/jobs.ts";
import { activeTabId, ScanError, scanTab, type ScanProblem } from "./lib/scan.ts";
import { deleteEverything, load, saveProfile, saveScans } from "./lib/store.ts";
import type { Profile, Scan } from "./lib/types.ts";

type View = "jobs" | "history" | "settings";
interface ScanRequest { id: string; tabId: number; windowId: number }

const PROBLEMS: Record<ScanProblem, [title: string, text: string]> = {
  "needs-click": ["One more click", "For your privacy, we can only read a page after you click the Job Extract icon in the toolbar. Click it now to scan this page. If you can't see it, click the puzzle-piece icon first."],
  restricted: ["This page can't be scanned", "Browser pages, new tabs and extension stores are off limits to extensions. Open a page with job listings and try again."],
  timeout: ["The page took too long", "It may still be loading. Wait for it to finish, then try again."],
  failed: ["The scan didn't work", "The page may have changed or closed while we were reading it. Reload it and try again."],
};

export function App() {
  const [ready, setReady] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [scans, setScans] = useState<Scan[]>([]);
  const [started, setStarted] = useState(false);
  const [view, setView] = useState<View>("jobs");
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [problem, setProblem] = useState<ScanProblem | null>(null);
  const [saveFailed, setSaveFailed] = useState(false);

  const scansRef = useRef<Scan[]>([]);
  const profileRef = useRef<Profile | null>(null);
  const startedRef = useRef(false);
  const run = useRef(0);
  const writes = useRef(Promise.resolve());
  profileRef.current = profile;
  startedRef.current = started;

  const init = useCallback(async () => {
    setLoadFailed(false);
    try {
      const data = await load();
      scansRef.current = data.scans;
      setProfile(data.profile);
      setScans(data.scans);
      setStarted(data.profile !== null);
      setCurrentId(data.scans[0]?.id ?? null);
      setReady(true);
    } catch {
      setLoadFailed(true);
    }
  }, []);
  useEffect(() => void init(), [init]);

  // Writes are queued so a slow one can't overwrite a newer one.
  const putScans = useCallback((next: Scan[]): Promise<void> => {
    scansRef.current = next;
    setScans(next);
    writes.current = writes.current.then(async () => {
      try {
        await saveScans(next);
        setSaveFailed(false);
      } catch {
        setSaveFailed(true);
      }
    });
    return writes.current;
  }, []);

  const scan = useCallback(async (tabId?: number) => {
    const me = profileRef.current;
    if (!me) return;
    const id = ++run.current;
    setView("jobs");
    setProblem(null);
    setScanning(true);
    try {
      const target = tabId ?? (await activeTabId());
      if (target === undefined) throw new ScanError("restricted");
      const result = await scanTab(target, me);
      if (run.current !== id) return; // cancelled or replaced
      setCurrentId(result.id);
      // A page with no jobs is shown but not worth keeping; scanning again replaces it.
      await putScans([result, ...scansRef.current.filter((s) => s.jobs.length && s.url !== result.url)].slice(0, 20));
    } catch (e) {
      if (run.current === id) setProblem(e instanceof ScanError ? e.problem : "failed");
    } finally {
      if (run.current === id) setScanning(false);
    }
  }, [putScans]);

  // Clicking the toolbar icon leaves a request here. It is also how Chrome
  // grants access to the page, so this is the main way to scan.
  useEffect(() => {
    if (!ready) return;
    let windowId: number | undefined;
    const take = async (request: ScanRequest | undefined) => {
      if (!request || request.windowId !== windowId || !startedRef.current) return;
      await chrome.storage.session.remove("scanRequest");
      await scan(request.tabId);
    };
    const changed = (changes: Record<string, chrome.storage.StorageChange>, area: string) => {
      if (area === "session") void take(changes.scanRequest?.newValue as ScanRequest | undefined);
    };
    void (async () => {
      windowId = (await chrome.windows.getCurrent()).id;
      chrome.storage.onChanged.addListener(changed);
      const { scanRequest } = await chrome.storage.session.get("scanRequest");
      await take(scanRequest as ScanRequest | undefined);
    })();
    return () => chrome.storage.onChanged.removeListener(changed);
  }, [ready, scan]);

  // The panel can be open in several windows; follow what the others do.
  useEffect(() => {
    const changed = (changes: Record<string, chrome.storage.StorageChange>, area: string) => {
      if (area !== "local" || !changes.profile) return;
      const next = (changes.profile.newValue ?? null) as Profile | null;
      profileRef.current = next;
      setProfile(next);
      if (next) return;
      run.current++;
      scansRef.current = [];
      setScans([]);
      setStarted(false);
      setScanning(false);
      setView("jobs");
    };
    chrome.storage.onChanged.addListener(changed);
    return () => chrome.storage.onChanged.removeListener(changed);
  }, []);

  async function changeProfile(next: Profile) {
    await saveProfile(next);
    profileRef.current = next;
    setProfile(next);
    // Saved jobs are scored again so old results match the new profile.
    await putScans(scansRef.current.map((s) => ({ ...s, jobs: buildJobs(s.jobs, next).map((j, i) => ({ ...j, id: String(i), ai: undefined })) })));
  }

  async function removeAll() {
    run.current++;
    await writes.current;
    await deleteEverything();
    scansRef.current = [];
    setScans([]);
    setProfile(null);
    setStarted(false);
    setCurrentId(null);
    setProblem(null);
    setScanning(false);
    setView("jobs");
  }

  if (loadFailed) {
    return (
      <main className="center" role="alert">
        <h1>Couldn't load your data</h1>
        <p>The browser didn't return your saved data.</p>
        <button type="button" className="primary" onClick={() => void init()}>Try again</button>
      </main>
    );
  }
  if (!ready) return <main className="center"><p role="status">Loading…</p></main>;
  if (!profile || !started) {
    return <Onboarding profile={profile} onProfile={changeProfile} onStart={() => { setStarted(true); startedRef.current = true; }} />;
  }

  const current = scans.find((s) => s.id === currentId);
  const history = scans.filter((s) => s.jobs.length);
  return (
    <>
      <header>
        <h1>Job Extract</h1>
        <nav aria-label="Sections">
          {(["jobs", "history", "settings"] as const).map((v) => (
            <button key={v} type="button" aria-current={view === v ? "page" : undefined} onClick={() => setView(v)}>
              {v[0].toUpperCase() + v.slice(1)}
            </button>
          ))}
        </nav>
      </header>
      <main>
        {saveFailed && <p role="alert" className="error">Your latest results couldn't be saved. They'll be lost when you close this panel.</p>}
        {view === "jobs" && (
          <>
            {scanning ? (
              <div className="scan-bar">
                <p role="status" className="grow">Reading this page…</p>
                <button type="button" onClick={() => { run.current++; setScanning(false); }}>Cancel</button>
              </div>
            ) : (
              <button type="button" className="primary wide" onClick={() => void scan()}>Scan this page</button>
            )}
            {problem && !scanning && (
              <div className="notice" role="alert">
                <h2>{PROBLEMS[problem][0]}</h2>
                <p>{PROBLEMS[problem][1]}</p>
                {problem !== "needs-click" && <button type="button" onClick={() => void scan()}>Try again</button>}
              </div>
            )}
            {current ? <Results key={current.id} scan={current} profile={profile}
              onChange={(next) => putScans(scansRef.current.map((s) => (s.id === next.id ? next : s)))} />
              : !problem && !scanning && (
                <div className="center">
                  <h2>Ready when you are</h2>
                  <p>Open any page with job listings, then click the Job Extract icon in your toolbar.</p>
                </div>
              )}
          </>
        )}
        {view === "history" && (
          <>
            <h2>Recent scans</h2>
            {history.length ? (
              <ul className="cards" role="list">
                {history.map((s) => (
                  <li key={s.id}>
                    <button type="button" className="history" onClick={() => { setCurrentId(s.id); setProblem(null); setView("jobs"); }}>
                      <strong>{s.title || s.url}</strong>
                      <span className="muted">{s.jobs.length} {s.jobs.length === 1 ? "job" : "jobs"} · {new Date(s.at).toLocaleString()}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <div className="center"><p>Pages you scan will be listed here. The last 20 are kept.</p></div>}
          </>
        )}
        {view === "settings" && <Settings profile={profile} onProfile={changeProfile} onDelete={removeAll} />}
      </main>
    </>
  );
}

function Onboarding({ profile, onProfile, onStart }: { profile: Profile | null; onProfile: (p: Profile) => Promise<void>; onStart: () => void }) {
  return (
    <main className="onboarding">
      <img src="icons/icon-128.png" alt="" width={56} height={56} />
      <h1>Find the jobs that fit you</h1>
      <p>Open a job page, click the Job Extract icon, and see how well each job matches your resume.</p>
      <ol>
        <li>Add your resume</li>
        <li>Open any page with job listings</li>
        <li>Click the Job Extract icon</li>
      </ol>
      {profile ? (
        <p role="status" className="ok">
          Found {profile.skills.length} skills{profile.years === null ? "" : ` and ${profile.years} years of experience`} in {profile.fileName}. You can edit these in Settings.
        </p>
      ) : (
        <ResumePicker primary label="Add your resume" onProfile={onProfile} />
      )}
      <p className="privacy">
        <strong>Private by design.</strong> Your resume is read on this computer and never uploaded. We keep only the skills, titles and years found in it.
        We read a page only when you ask. <a href="privacy.html" target="_blank" rel="noreferrer">Privacy policy</a>
      </p>
      <button type="button" className="primary wide" aria-disabled={!profile} aria-describedby={profile ? undefined : "need"} onClick={() => profile && onStart()}>Get started</button>
      {!profile && <p id="need" className="muted">Add your resume to continue.</p>}
    </main>
  );
}
