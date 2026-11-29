import { useId, useState } from "react";
import type { Job } from "./lib/types.ts";

const band = (j: Job) => (j.match.limited ? "unknown" : j.match.score >= 70 ? "good" : j.match.score >= 45 ? "fair" : "low");

export function JobCard({ job }: { job: Job }) {
  const [open, setOpen] = useState(false);
  const details = useId();
  const meta = [job.location.toLowerCase().includes(job.workplace.toLowerCase()) ? "" : job.workplace, job.location, job.salary].filter(Boolean);
  return (
    <li className="card">
      <div className="card-head">
        <div className="grow">
          <h3>{job.title}</h3>
          {job.company && <p className="muted">{job.company}</p>}
        </div>
        <p className={`score ${band(job)}`}>
          {job.match.limited ? <><span aria-hidden="true">?</span><span className="visually-hidden">Not enough detail to score</span></> : <>{job.match.score}%<span className="visually-hidden"> match</span></>}
        </p>
      </div>
      {meta.length > 0 && <p className="meta">{meta.join(" · ")}</p>}
      {job.ai && <p className="ai"><strong>AI fit {job.ai.fit}/5.</strong> {job.ai.summary}</p>}
      <div className="row">
        <button type="button" className="link" aria-expanded={open} aria-controls={details} onClick={() => setOpen(!open)}>
          {open ? "Hide details" : "Why this score"}<span className="visually-hidden"> for {job.title}</span>
        </button>
        {job.url && <a href={job.url} target="_blank" rel="noreferrer">View job<span className="visually-hidden">: {job.title} (opens in a new tab)</span></a>}
      </div>
      <div id={details} hidden={!open} className="details">
        {job.match.limited && <p>The list shows too little about this job to score it. Open the job itself and scan again.</p>}
        {job.match.reasons.length > 0 && <ul className="reasons">{job.match.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
        {job.match.matched.length > 0 && <Skills title="You have" kind="have" items={job.match.matched} />}
        {job.match.missing.length > 0 && <Skills title="Not on your profile" kind="missing" items={job.match.missing} />}
      </div>
    </li>
  );
}

function Skills({ title, kind, items }: { title: string; kind: string; items: string[] }) {
  return (
    <>
      <h4>{title}</h4>
      <ul className="chips" role="list">{items.map((s) => <li key={s} className={`chip ${kind}`}>{s}</li>)}</ul>
    </>
  );
}
