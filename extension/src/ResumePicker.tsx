import { useId, useRef, useState, type DragEvent } from "react";
import { readResume, ResumeError } from "./lib/resume.ts";
import type { Profile } from "./lib/types.ts";

export function ResumePicker({ label, primary, onProfile }: { label: string; primary?: boolean; onProfile: (p: Profile) => Promise<void> }) {
  const input = useRef<HTMLInputElement>(null);
  const hint = useId();
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const [error, setError] = useState("");

  async function take(file: File | undefined) {
    if (!file || busy) return;
    setBusy(true);
    setError("");
    try {
      await onProfile(await readResume(file));
    } catch (e) {
      setError(e instanceof ResumeError ? e.message : "We couldn't save your resume. Please try again.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = ""; // so the same file can be retried
    }
  }

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    void take(e.dataTransfer.files[0]);
  };

  return (
    <div className={over ? "drop over" : "drop"} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
      <button type="button" className={primary ? "primary" : ""} aria-describedby={hint} aria-disabled={busy} onClick={() => !busy && input.current?.click()}>
        {busy ? "Reading your resume…" : label}
      </button>
      <p id={hint} className="muted">PDF, DOCX or TXT, up to 10 MB. You can also drop it here.</p>
      <input ref={input} type="file" hidden aria-label="Resume file" accept=".pdf,.docx,.txt" onChange={(e) => void take(e.target.files?.[0])} />
      {error && <p role="alert" className="error">{error}</p>}
    </div>
  );
}
