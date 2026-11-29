import { useRef, useState, type FormEvent } from "react";
import { ResumePicker } from "./ResumePicker.tsx";
import { canonicalSkill } from "./lib/skills.ts";
import type { Profile } from "./lib/types.ts";

export function Settings({ profile, onProfile, onDelete }: { profile: Profile; onProfile: (p: Profile) => Promise<void>; onDelete: () => Promise<void> }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  async function save(next: Profile, message: string) {
    setError("");
    setNote("");
    try {
      await onProfile(next);
      setNote(message);
    } catch {
      setError("Your change couldn't be saved. Please try again.");
    }
  }
  async function remove() {
    try {
      await onDelete();
    } catch {
      dialog.current?.close();
      setError("Your data couldn't be deleted. Please try again.");
    }
  }

  return (
    <>
      <h2>Your resume</h2>
      <p className="muted">{profile.fileName}</p>
      <ResumePicker label="Replace resume" onProfile={(p) => save(p, "Resume replaced.")} />
      <p role="status" className="ok">{note}</p>
      {error && <p role="alert" className="error">{error}</p>}

      <h2>What we found</h2>
      <p className="muted">Fix anything that's wrong to improve your matches.</p>
      <Chips label="Skills" add="Add a skill" items={profile.skills} clean={canonicalSkill}
        onItems={(skills, m) => save({ ...profile, skills }, m)} />
      <Chips label="Job titles" add="Add a job title" items={profile.titles} clean={(s) => s.trim().slice(0, 60)}
        onItems={(titles, m) => save({ ...profile, titles }, m)} />
      <Years value={profile.years} onYears={(years) => save({ ...profile, years }, "Experience saved.")} />

      <h2>Privacy</h2>
      <p>Everything stays on this computer. Nothing is sent to us or anyone else. <a href="privacy.html" target="_blank" rel="noreferrer">Privacy policy</a></p>
      <button type="button" className="danger" onClick={() => dialog.current?.showModal()}>Delete my data</button>
      <dialog ref={dialog} aria-labelledby="del-title">
        <h2 id="del-title">Delete all your data?</h2>
        <p>This removes your profile and scan history from this computer. It can't be undone.</p>
        <div className="row">
          <button type="button" autoFocus onClick={() => dialog.current?.close()}>Keep my data</button>
          <button type="button" className="danger" onClick={() => void remove()}>Delete everything</button>
        </div>
      </dialog>
      <p className="muted version">Version {chrome.runtime.getManifest().version}</p>
    </>
  );
}

function Chips({ label, add, items, clean, onItems }: { label: string; add: string; items: string[]; clean: (s: string) => string; onItems: (items: string[], message: string) => Promise<void> }) {
  const [text, setText] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const id = label.replace(/\W/g, "").toLowerCase();

  async function submit(e: FormEvent) {
    e.preventDefault();
    const value = clean(text);
    if (!value) return;
    setText("");
    if (!items.some((i) => i.toLowerCase() === value.toLowerCase())) await onItems([...items, value].slice(0, 150), `Added ${value}.`);
  }
  return (
    <>
      <h3>{label} <span className="muted">({items.length})</span></h3>
      {items.length ? (
        <ul className="chips" role="list">
          {items.map((s) => (
            <li key={s}>
              <button type="button" className="chip" aria-label={`Remove ${s}`}
                onClick={() => { input.current?.focus(); void onItems(items.filter((i) => i !== s), `Removed ${s}.`); }}>
                {s}<span aria-hidden="true"> ×</span>
              </button>
            </li>
          ))}
        </ul>
      ) : <p className="muted">None yet.</p>}
      <form className="row" onSubmit={(e) => void submit(e)}>
        <label className="visually-hidden" htmlFor={id}>{add}</label>
        <input ref={input} id={id} value={text} maxLength={60} placeholder={add} onChange={(e) => setText(e.target.value)} />
        <button type="submit">Add<span className="visually-hidden"> to {label.toLowerCase()}</span></button>
      </form>
    </>
  );
}

function Years({ value, onYears }: { value: number | null; onYears: (n: number | null) => Promise<void> }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    // A replaced resume brings a new value.
    setSeen(value);
    setText(value === null ? "" : String(value));
  }
  const commit = () => {
    const n = text.trim() === "" ? null : Math.min(60, Math.max(0, Math.round(Number(text))));
    if (n !== null && Number.isNaN(n)) return setText(value === null ? "" : String(value));
    setText(n === null ? "" : String(n));
    if (n !== value) void onYears(n);
  };
  return (
    <form className="row" onSubmit={(e) => { e.preventDefault(); commit(); }}>
      <label htmlFor="years">Years of experience</label>
      <input id="years" type="number" min={0} max={60} inputMode="numeric" value={text} onChange={(e) => setText(e.target.value)} onBlur={commit} />
    </form>
  );
}
