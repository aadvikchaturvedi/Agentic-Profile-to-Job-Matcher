/** Straight from a web page, so untrusted until cleaned by jobs.ts. */
export interface RawJob {
  title: string;
  company: string;
  location: string;
  salary: string;
  text: string;
  url: string;
}

export interface Profile {
  fileName: string;
  skills: string[];
  titles: string[];
  years: number | null;
}

export interface Match {
  score: number;
  matched: string[];
  missing: string[];
  reasons: string[];
  /** The page gave too little detail for the score to mean much. */
  limited: boolean;
}

export interface Job extends RawJob {
  id: string;
  workplace: "Remote" | "Hybrid" | "On-site" | "";
  skills: string[];
  match: Match;
  ai?: { fit: number; summary: string };
}

export interface Scan {
  id: string;
  url: string;
  title: string;
  at: number;
  jobs: Job[];
}
