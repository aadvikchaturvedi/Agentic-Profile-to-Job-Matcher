import { findSkills } from "./skills.ts";
import type { Profile } from "./types.ts";

export const MAX_BYTES = 10 * 1024 * 1024;
const PDF_TIMEOUT_MS = 30000;
const MAX_CHARS = 100_000;

/** An error whose message is written for the user. */
export class ResumeError extends Error {}

export type Kind = "pdf" | "docx" | "txt";

/** Decided from the content, not the name. */
export function detectKind(bytes: Uint8Array): Kind | null {
  const starts = (...sig: number[]) => sig.every((b, i) => bytes[i] === b);
  if (starts(0x25, 0x50, 0x44, 0x46, 0x2d)) return "pdf";
  if (starts(0x50, 0x4b, 0x03, 0x04)) return "docx";
  try {
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    return /[\x00-\x08\x0e-\x1f]/.test(text) ? null : "txt";
  } catch {
    return null;
  }
}

async function pdfText(bytes: Uint8Array): Promise<string> {
  const pdfjs = await import("pdfjs-dist/legacy/build/pdf.mjs");
  const worker = await import("pdfjs-dist/legacy/build/pdf.worker.min.mjs?url");
  pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
  const task = pdfjs.getDocument({ data: bytes, useSystemFonts: true, disableFontFace: true, useWasm: false, stopAtErrors: false });
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new ResumeError("This PDF took too long to read. Try saving it again, or use DOCX or TXT.")), PDF_TIMEOUT_MS);
  });
  const read = async () => {
    const pdf = await task.promise;
    let out = "";
    for (let n = 1; n <= Math.min(pdf.numPages, 50) && out.length < MAX_CHARS; n++) {
      const content = await (await pdf.getPage(n)).getTextContent();
      for (const item of content.items) if ("str" in item) out += item.str + (item.hasEOL ? "\n" : "");
      out += "\n";
    }
    return out;
  };
  try {
    return await Promise.race([read(), timeout]);
  } catch (e) {
    if (e instanceof Error && e.name === "PasswordException") {
      throw new ResumeError("This PDF is password protected. Save a copy without a password and try again.");
    }
    throw e;
  } finally {
    clearTimeout(timer);
    // Not awaited: a stuck worker may never answer.
    void task.destroy().catch(() => {});
  }
}

async function docxText(bytes: Uint8Array): Promise<string> {
  const { unzipSync } = await import("fflate");
  // Unpack only the one file needed, and refuse decompression bombs.
  const files = unzipSync(bytes, {
    filter: (f) => {
      if (f.name !== "word/document.xml") return false;
      if (f.originalSize > 30 * 1024 * 1024) throw new ResumeError("This document is too large to read.");
      return true;
    },
  });
  const xml = files["word/document.xml"];
  if (!xml) throw new ResumeError("This isn't a Word document. Use a PDF, DOCX or TXT file.");
  const doc = new DOMParser().parseFromString(new TextDecoder().decode(xml), "application/xml");
  const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
  let out = "";
  for (const p of doc.getElementsByTagNameNS(W, "p")) {
    for (const el of p.getElementsByTagNameNS(W, "*")) {
      if (el.localName === "t") out += el.textContent;
      else if (el.localName === "tab") out += "\t";
      else if (el.localName === "br") out += "\n";
    }
    out += "\n";
    if (out.length > MAX_CHARS) break;
  }
  return out;
}

const TITLE =
  /\b(engineer|developer|programmer|manager|analyst|designer|scientist|architect|consultant|specialist|coordinator|associate|intern|director|officer|administrator|technician|representative|assistant|nurse|teacher|tutor|professor|lecturer|driver|chef|cook|barista|cashier|clerk|accountant|bookkeeper|auditor|attorney|lawyer|paralegal|editor|writer|producer|recruiter|planner|advisor|agent|therapist|physician|pharmacist|counselor|operator|mechanic|electrician|supervisor|researcher|executive|strategist|marketer|receptionist)\b/i;

export function findTitles(text: string): string[] {
  const titles = new Set<string>();
  for (const line of text.split("\n")) {
    if (line.length > 300) continue; // a paragraph, not a heading
    // "Senior Engineer, Acme | Jan 2019 - Present" -> "Senior Engineer"
    for (const part of line.split(/\s*(?:[|•·,;\t]|\s[-–—]\s|\s@\s|\sat\s)\s*/)) {
      const t = part.replace(/\([^()]*\)/g, "").trim();
      const count = t.split(/\s+/).length;
      if (t.length <= 60 && count <= 6 && TITLE.test(t) && /^\p{Lu}/u.test(t) && !/[.:]$/.test(t)) titles.add(t);
    }
    if (titles.size >= 8) break;
  }
  return [...titles].slice(0, 8);
}

export function findYears(text: string, now = new Date()): number | null {
  const stated = [...text.matchAll(/(\d{1,2})\s*\+?\s*(?:years|yrs)(?:['’]|\s+of)?\s+(?:[\w-]+\s+){0,3}experience/gi)]
    .map((m) => Number(m[1])).filter((n) => n <= 50);
  if (stated.length) return Math.max(...stated);

  // Otherwise add up dated jobs, ignoring overlaps and anything that looks like study.
  const spans: [number, number][] = [];
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    if (/universit|college|school|bachelor|master|degree|diploma|b\.?sc|m\.?sc|b\.?tech|ph\.?d/i.test(`${lines[i - 1] ?? ""} ${line}`)) return;
    for (const m of line.matchAll(/\b(19[7-9]\d|20\d\d)\b\s*(?:-|–|—|to)\s*(?:[A-Za-z]{3,9}\.?\s+|\d{1,2}\/)?((?:19|20)\d\d|present|current|now)\b/gi)) {
      const from = Number(m[1]);
      const to = /^\d/.test(m[2]) ? Number(m[2]) : now.getFullYear();
      if (to >= from && to <= now.getFullYear() && to - from <= 50) spans.push([from, to]);
    }
  });
  if (!spans.length) return null;
  spans.sort((a, b) => a[0] - b[0]);
  let total = 0;
  let [start, end] = spans[0];
  for (const [s, e] of spans.slice(1)) {
    if (s > end) {
      total += end - start;
      [start, end] = [s, e];
    } else end = Math.max(end, e);
  }
  return Math.min(50, total + end - start);
}

/** Long runs of whitespace made the patterns above take many seconds. */
const tidy = (s: string) => s.replace(/[^\S\n]+/g, " ").replace(/\n\s*\n/g, "\n");

export function buildProfile(fileName: string, raw: string): Profile {
  const text = tidy(raw.slice(0, MAX_CHARS));
  return { fileName: fileName.slice(0, 120), skills: findSkills(text), titles: findTitles(text), years: findYears(text) };
}

export async function readResume(file: File): Promise<Profile> {
  if (file.size > MAX_BYTES) throw new ResumeError("This file is over 10 MB. Try a smaller one.");
  if (!file.size) throw new ResumeError("This file is empty.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const kind = detectKind(bytes);
  if (!kind) throw new ResumeError("Use a PDF, DOCX or TXT file.");
  let text: string;
  try {
    text = kind === "pdf" ? await pdfText(bytes) : kind === "docx" ? await docxText(bytes) : new TextDecoder().decode(bytes);
  } catch (e) {
    if (e instanceof ResumeError) throw e;
    console.warn("Resume could not be read:", e instanceof Error ? e.name : "unknown");
    throw new ResumeError("We couldn't read this file. It may be damaged. Try saving it again as a PDF.");
  }
  text = text.slice(0, MAX_CHARS);
  if (text.trim().length < 20) {
    throw new ResumeError("We found no text in this file. If it's a scan or photo, use a version with selectable text.");
  }
  // Only the profile is kept. The resume's text is dropped here.
  return buildProfile(file.name, text);
}
