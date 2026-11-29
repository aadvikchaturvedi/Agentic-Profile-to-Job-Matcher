import type { Job } from "./types.ts";

/** Page text starting with these would run as a formula in a spreadsheet. */
const cell = (value: string | number): string => {
  const s = String(value);
  return `"${(/^[=+\-@\t\r]/.test(s) ? `'${s}` : s).replace(/"/g, '""')}"`;
};

export function toCsv(jobs: Job[]): string {
  const rows = jobs.map((j) => [
    j.title, j.company, j.match.score, j.workplace, j.location, j.salary,
    j.match.matched.join("; "), j.match.missing.join("; "), j.url,
  ]);
  const head = ["Title", "Company", "Match %", "Workplace", "Location", "Salary", "Skills you have", "Skills missing", "Link"];
  return "\ufeff" + [head, ...rows].map((r) => r.map(cell).join(",")).join("\r\n");
}

export function toJson(jobs: Job[]): string {
  return JSON.stringify(
    jobs.map(({ title, company, location, workplace, salary, url, match, ai }) => ({
      title, company, location, workplace, salary, url,
      score: match.score, limited: match.limited, matched: match.matched, missing: match.missing, ai,
    })),
    null,
    2,
  );
}

export function toText(jobs: Job[]): string {
  return jobs
    .map((j) => [`${j.title}${j.company ? ` at ${j.company}` : ""} (${j.match.score}% match)`, [j.workplace, j.location, j.salary].filter(Boolean).join(" | "), j.url].filter(Boolean).join("\n"))
    .join("\n\n");
}

export function download(name: string, type: string, content: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
