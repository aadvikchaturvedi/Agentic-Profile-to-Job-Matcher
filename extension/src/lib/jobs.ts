import { findSkillsWith } from "./skills.ts";
import type { Job, Match, Profile, RawJob } from "./types.ts";

// Direction-changing and invisible characters can make text read as something else.
const DISGUISE = /[\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g;
const str = (v: unknown, max: number) => (typeof v === "string" ? v.slice(0, max).replace(DISGUISE, "") : "");

/** Never trust a page: keep only known fields, of known types and sizes. */
export function cleanJobs(input: unknown): RawJob[] {
  if (!Array.isArray(input)) return [];
  return input
    .slice(0, 100)
    .map((j) => ({
      title: str(j?.title, 200), company: str(j?.company, 200), location: str(j?.location, 200),
      salary: str(j?.salary, 200), text: str(j?.text, 6000).replace(/[^\S\n]+/g, " "), url: safeUrl(j?.url),
    }))
    .filter((j) => j.title.trim());
}

export function safeUrl(value: unknown): string {
  try {
    const u = new URL(str(value, 2000));
    // "https://google.com:x@evil.example" goes to evil.example, so show that.
    u.username = u.password = "";
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : "";
  } catch {
    return "";
  }
}

export function workplace(text: string): Job["workplace"] {
  if (/\bhybrid\b/i.test(text)) return "Hybrid";
  if (/\b(not|no|non)[- ]remote\b/i.test(text)) return "On-site";
  if (/\bremote\b|work from home|\bwfh\b|work from anywhere/i.test(text)) return "Remote";
  if (/on-?site|in[- ]office|in[- ]person/i.test(text)) return "On-site";
  return "";
}

export function findSalary(text: string): string {
  const money = String.raw`(?:[$€£₹]|USD|EUR|GBP|INR|CAD|AUD)\s?\d[\d,.]*\s?(?:k|lpa|lakhs?)?\b`;
  const range = new RegExp(String.raw`${money}(?:\s*(?:-|–|—|to)\s*(?:${money}|\d[\d,.]*\s?k?\b))?(?:\s*(?:per|a|an|/)\s*(?:year|yr|annum|month|hour|hr|week|day))?`, "i");
  const m = range.exec(text);
  // Amounts like "$5" are more likely a perk than pay, unless a period follows.
  return m && (/\d[\d,.]{3,}|k\b|lpa|lakh|per|\/|hour/i.test(m[0])) ? m[0].trim() : "";
}

const LEVELS: [RegExp, number, string][] = [
  [/\b(intern|internship|trainee|apprentice)\b/i, 0, "internship"],
  [/\b(junior|jr|entry[- ]level|graduate)\b/i, 1, "junior"],
  [/\b(chief|vp|vice president|director|head of|president)\b/i, 5, "executive"],
  [/\b(principal|staff|lead)\b/i, 4, "lead"],
  [/\b(senior|sr)\b/i, 3, "senior"],
];
const levelOf = (title: string) => LEVELS.find(([re]) => re.test(title));
const levelFromYears = (y: number) => (y < 1 ? 0.5 : y < 2 ? 1 : y < 5 ? 2 : y < 9 ? 3 : 4);

const STOP = new Set("a an and the of for to in at with on or senior sr junior jr lead principal staff intern head chief remote hybrid full part time".split(" "));
const words = (s: string) => new Set((s.toLowerCase().match(/[\p{L}\p{N}+#.]+/gu) ?? []).filter((w) => !STOP.has(w)));

function titleSimilarity(a: string, b: string): number {
  const x = words(a), y = words(b);
  if (!x.size || !y.size) return 0;
  const shared = [...x].filter((w) => y.has(w)).length;
  return shared / Math.min(x.size, y.size) * 0.7 + shared / Math.max(x.size, y.size) * 0.3;
}

export function requiredYears(text: string): number | null {
  const m = /(\d{1,2})\s*(?:\+|-\s*\d{1,2}|–\s*\d{1,2}|to \d{1,2})?\s*(?:years|yrs)(?!\s*(?:old|ago|of age))/i.exec(text);
  const n = m ? Number(m[1]) : NaN;
  return n >= 1 && n <= 25 ? n : null;
}

export function matchJob(job: RawJob, skills: string[], profile: Profile): Match {
  const mine = new Set(profile.skills.map((s) => s.toLowerCase()));
  const matched = skills.filter((s) => mine.has(s.toLowerCase()));
  const missing = skills.filter((s) => !mine.has(s.toLowerCase()));
  const reasons: string[] = [];
  // Each part counts only if the page gives evidence for it.
  const parts: [value: number, weight: number][] = [];

  if (skills.length) {
    // One or two skills is thin evidence, so it counts for less.
    parts.push([matched.length / skills.length, 60 * Math.min(1, skills.length / 4)]);
    reasons.push(`You have ${matched.length} of the ${skills.length} skills mentioned`);
  }
  if (profile.titles.length) {
    const best = Math.max(...profile.titles.map((t) => titleSimilarity(t, job.title)));
    parts.push([best, 25]);
    if (best >= 0.6) reasons.push("Similar to a job title on your resume");
  }
  if (profile.years !== null) {
    const need = requiredYears(job.text);
    const level = levelOf(job.title);
    if (need !== null) {
      parts.push([Math.min(1, profile.years / need), 15]);
      reasons.push(`Asks for ${need}+ years; you have ${profile.years}`);
    } else if (level) {
      const gap = Math.abs(level[1] - levelFromYears(profile.years));
      parts.push([Math.max(0, 1 - gap / 3), 15]);
      reasons.push(`${level[2][0].toUpperCase()}${level[2].slice(1)} level role`);
    }
  }
  const weight = parts.reduce((s, [, w]) => s + w, 0);
  const score = weight ? Math.round((100 * parts.reduce((s, [v, w]) => s + v * w, 0)) / weight) : 0;
  // A similar title alone shouldn't make a job look like a match.
  const capped = skills.length >= 2 && !matched.length ? Math.min(score, 30) : score;
  return { score: capped, matched, missing, reasons, limited: skills.length < 2 };
}

export function buildJobs(raw: RawJob[], profile: Profile): Job[] {
  return raw
    .map((job, i) => {
      const text = `${job.title}\n${job.text}`;
      const skills = findSkillsWith(text, profile.skills);
      return {
        ...job,
        id: String(i),
        workplace: workplace(`${job.title} ${job.location}`) || workplace(job.text),
        salary: job.salary || findSalary(job.text),
        skills,
        match: matchJob(job, skills, profile),
      };
    })
    // A score from thin evidence shouldn't outrank a solid one.
    .sort((a, b) => Number(a.match.limited) - Number(b.match.limited) || b.match.score - a.match.score);
}
