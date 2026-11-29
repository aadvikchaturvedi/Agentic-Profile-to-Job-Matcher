import assert from "node:assert/strict";
import { test } from "node:test";
import { parseVerdict } from "../src/lib/ai.ts";
import { buildJobs, cleanJobs, findSalary, matchJob, requiredYears, safeUrl, workplace } from "../src/lib/jobs.ts";
import { buildProfile, detectKind, findTitles, findYears } from "../src/lib/resume.ts";
import { classify } from "../src/lib/scan.ts";
import { canonicalSkill, findSkills, findSkillsWith } from "../src/lib/skills.ts";
import { toCsv } from "../src/lib/share.ts";

const raw = (o) => ({ title: "", company: "", location: "", salary: "", text: "", url: "", ...o });
const profile = (o) => ({ fileName: "cv", skills: [], titles: [], years: null, ...o });

for (const [text, want, not] of [
  ["Django and JavaScript", ["Django", "JavaScript"], ["Go", "Java"]],
  ["Skills: Python, Go, Rust", ["Python", "Go", "Rust"], []],
  ["Go to our site. You will go far.", [], ["Go"]],
  ["C++ and C#, .NET, Node.js.", ["C++", "C#", ".NET", "Node.js"], []],
  ["R, SQL and Tableau", ["R", "SQL", "Tableau"], []],
  ["R&D department", [], ["R"]],
  ["We excel at service and express delivery in spring", [], ["Excel", "Express", "Spring"]],
  ["Excel, REST APIs and Spring Boot", ["Excel", "REST", "Spring"], []],
  ["interest and the rest of the team", [], ["REST"]],
  ["MySQL, HTMLX and NoSQL", ["MySQL"], ["SQL", "HTML"]],
  ["Knows Python.", ["Python"], []],
  ["patient care, CPR; QuickBooks, forklift", ["Patient Care", "CPR", "QuickBooks", "Forklift"], []],
]) {
  test(`skills: ${text}`, () => {
    const found = findSkills(text);
    for (const s of want) assert.ok(found.includes(s), `${s} in ${found}`);
    for (const s of not) assert.ok(!found.includes(s), `${s} not in ${found}`);
  });
}

test("user-added skills are matched literally", () => {
  assert.ok(findSkillsWith("uses Foo(Bar)+ daily", ["Foo(Bar)+"]).includes("Foo(Bar)+"));
  assert.deepEqual(findSkillsWith("nothing here", [".*"]), []);
  assert.equal(canonicalSkill("  python "), "Python");
});

test("workplace", () => {
  assert.equal(workplace("Remote - US"), "Remote");
  assert.equal(workplace("Hybrid, 2 days remote"), "Hybrid");
  assert.equal(workplace("This is not remote"), "On-site");
  assert.equal(workplace("Boston"), "");
});

test("salary", () => {
  assert.equal(findSalary("Pay: $120,000 - $160,000 per year plus $5 coffee"), "$120,000 - $160,000 per year");
  assert.equal(findSalary("£40k-£50k"), "£40k-£50k");
  assert.equal(findSalary("$22.50 an hour"), "$22.50 an hour");
  assert.equal(findSalary("win a $5 voucher"), "");
});

test("required years", () => {
  assert.equal(requiredYears("5+ years of Python"), 5);
  assert.equal(requiredYears("3-5 years"), 3);
  assert.equal(requiredYears("founded 20 years ago"), null);
  assert.equal(requiredYears("must be 18 years old"), null);
});

test("better candidates score higher", () => {
  const job = raw({ title: "Senior Python Engineer", text: "Python, Django, Docker, SQL, AWS. 5+ years" });
  const skills = findSkills(job.text);
  const good = matchJob(job, skills, profile({ skills: ["Python", "Django", "Docker", "SQL"], titles: ["Python Engineer"], years: 6 }));
  const poor = matchJob(job, skills, profile({ skills: ["Patient Care"], titles: ["Nurse"], years: 1 }));
  assert.ok(good.score >= 80 && poor.score <= 20, `${good.score} ${poor.score}`);
  assert.deepEqual(good.missing, ["AWS"]);
});

test("thin evidence is flagged and ranked below solid matches", () => {
  const jobs = buildJobs(
    [raw({ title: "Chef", text: "Chef" }), raw({ title: "Dev", text: "Python, SQL, Docker, AWS" })],
    profile({ skills: ["Python"], titles: ["Chef"] }),
  );
  assert.deepEqual(jobs.map((j) => [j.title, j.match.limited]), [["Dev", false], ["Chef", true]]);
});

test("an empty profile never produces NaN", () => {
  assert.equal(buildJobs([raw({ title: "x" })], profile({}))[0].match.score, 0);
});

test("page data is cleaned", () => {
  assert.deepEqual(cleanJobs("nope"), []);
  assert.deepEqual(cleanJobs([null, 5, {}, { title: {} }, { title: "  " }]), []);
  const [j] = cleanJobs([{ title: "a".repeat(999), url: "javascript:alert(1)", text: 5, evil: 1 }]);
  assert.equal(j.title.length, 200);
  assert.deepEqual([j.url, j.text, "evil" in j], ["", "", false]);
  assert.equal(cleanJobs(Array(500).fill({ title: "x" })).length, 100);
  for (const u of ["data:text/html,x", "file:///etc/passwd", "chrome://settings", "blob:x", ""]) assert.equal(safeUrl(u), "");
});

test("csv neutralises formulas and quotes", () => {
  const [job] = buildJobs([raw({ title: '=HYPERLINK("http://x")', company: "@a" })], profile({}));
  const csv = toCsv([job]);
  assert.ok(csv.includes(`"'=HYPERLINK(""http://x"")"`) && csv.includes(`"'@a"`));
});

const CV = `Jane Doe
Senior Software Engineer, Acme | Jan 2018 - Present
Software Engineer at Beta | 2015 - 2019
University of X, BSc Computer Science 2010 - 2014
Skills: Python, Django, Docker, SQL`;

test("resume profile", () => {
  const p = buildProfile("cv.pdf", CV);
  assert.deepEqual(p.titles, ["Senior Software Engineer", "Software Engineer"]);
  assert.ok(["Python", "Django", "Docker", "SQL"].every((s) => p.skills.includes(s)));
  assert.equal(findYears(CV, new Date("2025-06-01")), 10); // overlap counted once, degree ignored
  assert.equal(findYears("Over 8 years of professional experience. 2001 - 2002"), 8);
  assert.equal(findYears("no dates"), null);
  assert.deepEqual(findTitles("I worked with an engineer on the project."), []);
});

test("file kind comes from content", () => {
  const b = (s) => new TextEncoder().encode(s);
  assert.equal(detectKind(b("%PDF-1.7")), "pdf");
  assert.equal(detectKind(new Uint8Array([0x50, 0x4b, 3, 4])), "docx");
  assert.equal(detectKind(b("hello é")), "txt");
  assert.equal(detectKind(new Uint8Array([0x7f, 0x45, 0x4c, 0x46, 0])), null);
  assert.equal(detectKind(new Uint8Array([0xff, 0xfe, 0x41])), null);
});

test("scan problems", () => {
  assert.equal(classify("Cannot access a chrome:// URL"), "restricted");
  assert.equal(classify("The extensions gallery cannot be scripted."), "restricted");
  assert.equal(classify("Cannot access contents of the page. Extension manifest must request permission"), "needs-click");
  assert.equal(classify("No tab with id: 5"), "failed");
});

test("AI replies are validated", () => {
  assert.deepEqual(parseVerdict('{"fit":9,"summary":" ok "}'), { fit: 5, summary: "ok" });
  for (const bad of ["", "null", "{}", '{"fit":"5","summary":"x"}', '{"fit":3,"summary":""}']) assert.equal(parseVerdict(bad), null);
});

test("a matching title can't carry a job with none of your skills", () => {
  const job = raw({ title: "Senior Engineer", text: "Machine Learning, Tableau" });
  const m = matchJob(job, findSkills(job.text), profile({ skills: ["Python"], titles: ["Senior Engineer"], years: 8 }));
  assert.ok(m.score <= 30, String(m.score));
});

for (const unit of [" ", "\t", "\n", "\n ", "(", "()", "Manager ", "Manager (", "2001 - ", "1 years of a-", "$1,", ", ", "a", "\u00a0"]) {
  test(`odd input can't freeze the panel: ${JSON.stringify(unit)}`, () => {
    const text = unit.repeat(Math.ceil(1e5 / unit.length));
    const start = performance.now();
    buildProfile("x", text);
    buildProfile("x", `Go${text}Go${text}`);
    buildJobs(cleanJobs([{ title: "x", text }]), profile({ skills: ["Foo"], titles: ["x"], years: 1 }));
    assert.ok(performance.now() - start < 1500, `${Math.round(performance.now() - start)} ms`);
  });
}
