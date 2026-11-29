import type { Profile, Scan } from "./types.ts";

const MAX_SCANS = 20;
// Full descriptions are only needed during a scan, so history keeps an excerpt.
const KEEP_TEXT = 1500;

export interface Data {
  profile: Profile | null;
  scans: Scan[];
}

export async function load(): Promise<Data> {
  const d = await chrome.storage.local.get({ profile: null, scans: [] });
  return { profile: d.profile as Profile | null, scans: Array.isArray(d.scans) ? (d.scans as Scan[]) : [] };
}

export async function saveProfile(profile: Profile): Promise<void> {
  await chrome.storage.local.set({ profile });
}

export async function saveScans(scans: Scan[]): Promise<Scan[]> {
  const kept = scans.slice(0, MAX_SCANS).map((s) => ({
    ...s,
    jobs: s.jobs.map((j) => ({ ...j, text: j.text.slice(0, KEEP_TEXT) })),
  }));
  await chrome.storage.local.set({ scans: kept });
  // Another window may have deleted everything while this was being saved.
  const { profile } = await chrome.storage.local.get("profile");
  if (!profile) {
    await chrome.storage.local.remove("scans");
    return [];
  }
  return kept;
}

export async function deleteEverything(): Promise<void> {
  await Promise.all([chrome.storage.local.clear(), chrome.storage.session.clear()]);
}
