// Generated from extension/src/lib/extract.ts by scripts/sync-extractor.mjs. Do not edit.
(function extractPage() {
    const MAX_JOBS = 100;
    const MAX_TEXT = 6000;
    const ROLE = /\b(engineer|developer|programmer|manager|analyst|designer|scientist|architect|consultant|specialist|coordinator|associate|intern|internship|lead|head|director|president|officer|administrator|admin|technician|representative|assistant|nurse|teacher|tutor|professor|lecturer|driver|chef|cook|barista|server|waiter|cashier|clerk|accountant|bookkeeper|auditor|attorney|lawyer|paralegal|editor|writer|journalist|producer|recruiter|planner|buyer|advisor|adviser|agent|therapist|physician|doctor|dentist|pharmacist|surgeon|psychologist|counsellor|counselor|worker|operator|mechanic|electrician|plumber|welder|carpenter|supervisor|superintendent|inspector|surveyor|researcher|fellow|trainee|apprentice|executive|strategist|marketer|salesperson|librarian|photographer|artist|translator|interpreter|pilot|guard|cleaner|caregiver|carer|receptionist|secretary|broker|trader|underwriter|actuary|economist|statistician|chemist|biologist|physicist|geologist|legal|sales|support|sre|devops|qa|vp|cto|cfo|ceo)s?\b/i;
    const clean = (s, max = 200) => typeof s === "string" ? s.replace(/\s+/g, " ").trim().slice(0, max) : "";
    const block = (s) => s.replace(/[^\S\n]+/g, " ").replace(/\s*\n\s*/g, "\n").trim().slice(0, MAX_TEXT);
    const httpUrl = (s) => {
        try {
            const u = new URL(String(s), location.href);
            return /^https?:$/.test(u.protocol) ? u.href.slice(0, 2000) : "";
        }
        catch {
            return "";
        }
    };
    const textOf = (el) => (el instanceof HTMLElement ? el.innerText : "");
    const visible = (el) => el.checkVisibility();
    // 1. Structured data that sites publish for search engines: the best source.
    function fromStructuredData() {
        const found = [];
        const walk = (node, depth) => {
            if (!node || typeof node !== "object" || depth > 8 || found.length >= MAX_JOBS)
                return;
            if (Array.isArray(node)) {
                for (const n of node.slice(0, 500))
                    walk(n, depth + 1);
                return;
            }
            if ([node["@type"]].flat().includes("JobPosting"))
                found.push(node);
            else
                for (const key of ["@graph", "itemListElement", "item", "mainEntity"])
                    walk(node[key], depth + 1);
        };
        for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
            try {
                walk(JSON.parse(script.textContent ?? ""), 0);
            }
            catch {
                // Invalid JSON-LD is common; skip it.
            }
        }
        const htmlToText = (html) => {
            if (typeof html !== "string")
                return "";
            const spaced = html.slice(0, 60000).replace(/<(?=\/?(p|li|br|div|h\d|ul)\b)/gi, "\n<");
            // A parsed document is inert: nothing in it loads or runs.
            return block(new DOMParser().parseFromString(spaced, "text/html").body.textContent ?? "");
        };
        return found
            .map((j) => {
            const place = [j.jobLocation].flat()[0]?.address;
            const pay = j.baseSalary?.value;
            const range = pay && typeof pay === "object" ? [pay.minValue ?? pay.value, pay.maxValue] : [pay];
            const amounts = range.filter((n) => Number(n) > 0).map((n) => Number(n).toLocaleString("en-US"));
            return {
                title: clean(j.title ?? j.name),
                company: clean(typeof j.hiringOrganization === "string" ? j.hiringOrganization : j.hiringOrganization?.name),
                location: (j.jobLocationType === "TELECOMMUTE" ? "Remote" : "") ||
                    clean(typeof place === "string"
                        ? place
                        : [place?.addressLocality, place?.addressRegion, place?.addressCountry?.name ?? place?.addressCountry]
                            .filter((p) => typeof p === "string" && p)
                            .join(", ")),
                salary: amounts.length
                    ? clean([clean(j.baseSalary?.currency, 5), amounts.join(" - "), pay?.unitText ? `per ${String(pay.unitText).toLowerCase()}` : ""].join(" "))
                    : "",
                text: htmlToText(j.description),
                url: httpUrl(j.url ?? location.href),
            };
        })
            .filter((j) => j.title);
    }
    // 2. Repeated blocks that look like a list of jobs.
    function fromRepeatedBlocks() {
        // Links and headings often wrap the whole card, so use the line that names the role.
        const nameIn = (t, needRole) => {
            for (const line of textOf(t).split("\n")) {
                const text = clean(line, 300).replace(/^new[\s:!]+/i, "");
                if (text.length < 3 || text.length > 140)
                    continue;
                // On their own these are menu items, not jobs.
                if (/^(legal|sales|support|agents?|partners?)$/i.test(text))
                    continue;
                if (!needRole || ROLE.test(text))
                    return text;
            }
            return "";
        };
        const titleOf = (el, needRole) => {
            const selectors = needRole
                ? ["h1,h2,h3,h4,h5", '[class*="title" i],[data-testid*="title" i]', "a[href]", "strong,b"]
                : ["h1,h2,h3,h4,h5"];
            for (const selector of selectors) {
                for (const node of el.querySelectorAll(selector)) {
                    const name = nameIn(node, needRole);
                    if (name)
                        return { node, name };
                }
            }
            if (needRole && el instanceof HTMLAnchorElement) {
                const name = nameIn(el, true);
                if (name)
                    return { node: el, name };
            }
            return null;
        };
        const groups = [];
        const parents = new Set();
        for (const el of document.querySelectorAll("li,article,section,div,tr,a[href]")) {
            if (el.parentElement)
                parents.add(el.parentElement);
            if (parents.size > 5000)
                break;
        }
        for (const parent of parents) {
            if (parent.closest("nav,header,footer,[role=navigation]"))
                continue;
            const byTag = new Map();
            for (const child of parent.children) {
                const list = byTag.get(child.tagName) ?? [];
                list.push(child);
                byTag.set(child.tagName, list);
            }
            for (const siblings of byTag.values()) {
                if (siblings.length < 2)
                    continue;
                const items = [];
                const unnamed = [];
                for (const el of siblings.slice(0, 300)) {
                    const length = el.textContent?.trim().length ?? 0;
                    if (length < 15 || length > 20000 || !visible(el))
                        continue;
                    const title = titleOf(el, true);
                    // A job has more to it than a title; menus and tags don't.
                    if (!title)
                        unnamed.push(el);
                    else if (clean(textOf(el), 1000).length > title.name.length + 4)
                        items.push({ el, ...title });
                }
                const distinct = new Set(items.map((i) => i.name)).size;
                if (items.length < 2 || distinct / items.length <= 0.3)
                    continue;
                // In a list that is mostly jobs, an unfamiliar title is still a job.
                if (items.length > unnamed.length) {
                    for (const el of unnamed) {
                        const title = titleOf(el, false);
                        if (title)
                            items.push({ el, ...title });
                    }
                }
                groups.push({ items, score: items.length });
            }
        }
        if (!groups.length)
            return [];
        groups.sort((a, b) => b.score - a.score);
        const best = groups[0];
        // The same list is often split into sections, so add matching groups.
        const shape = (g) => `${g.items[0].el.tagName}.${[...g.items[0].el.classList].sort()[0] ?? ""}`;
        const chosen = groups.filter((g) => g === best || (shape(g) === shape(best) && !g.items.some((i) => best.items.some((b) => b.el.contains(i.el) || i.el.contains(b.el)))));
        // Hosted job boards belong to one company, named in the page title.
        const boardOwner = /(^|\.)(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com)$/.test(location.hostname)
            ? clean(document.title.replace(/^(jobs|careers|current openings) at\s+/i, "").replace(/\s*[-|–]?\s*(jobs|careers|current openings)$/i, ""), 80)
            : "";
        return chosen.flatMap((g) => g.items).map(({ el, node, name }) => {
            const pick = (selector) => {
                for (const c of el.querySelectorAll(selector)) {
                    if (/categor|logo|size|type/i.test(c.getAttribute("class") ?? ""))
                        continue;
                    // Some sites put the title inside the same element.
                    const t = textOf(c).split("\n").map((l) => clean(l, 120)).find((l) => l && !l.endsWith(name));
                    if (t)
                        return t;
                }
                return "";
            };
            const text = block(textOf(el));
            const lines = text.split("\n").map((l) => l.trim()).filter((l) => l && !l.endsWith(name));
            const guess = lines[0] ?? "";
            const company = pick('[class*="company" i],[data-testid*="company" i],[class*="employer" i],[itemprop="hiringOrganization"]') ||
                boardOwner ||
                // Unmarked text is a guess, and a wrong company is worse than none.
                (guess.length <= 60 && !/[.!?]$|\d{4,}|ago$|^(new|apply|save|featured|promoted|remote|hybrid|full|part)\b/i.test(guess) ? guess : "");
            const link = node.closest("a[href]") ?? node.querySelector("a[href]") ?? el.querySelector("a[href]") ?? el.closest("a[href]");
            return {
                title: name,
                company: clean(company, 120),
                location: pick('[class*="location" i],[data-testid*="location" i],[itemprop="jobLocation"]'),
                salary: pick('[class*="salary" i],[class*="compensation" i],[data-testid*="salary" i]'),
                text,
                url: link ? httpUrl(link.getAttribute("href")) : "",
            };
        });
    }
    // 3. A page about one job, with no structured data.
    function fromSingleJob() {
        const main = document.querySelector("main,[role=main],article") ?? document.body;
        const text = block(textOf(main));
        const signs = [/responsibilit|what you.ll do|duties/i, /requirements|qualifications|what we.re looking for|you have/i, /\bapply\b/i, /full[- ]time|part[- ]time|contract|salary|benefits/i];
        const heading = [...document.querySelectorAll("h1,h2")].find((h) => visible(h) && ROLE.test(h.innerText));
        if (!heading || signs.filter((s) => s.test(text)).length < 2)
            return [];
        return [{
                title: clean(heading.innerText, 140),
                company: clean(textOf(document.querySelector('[class*="company" i],[itemprop="hiringOrganization"]')), 120) ||
                    clean(document.querySelector('meta[property="og:site_name"]')?.content, 120),
                location: clean(textOf(document.querySelector('[class*="location" i]')), 120),
                salary: clean(textOf(document.querySelector('[class*="salary" i]')), 120),
                text,
                url: httpUrl(location.href),
            }];
    }
    let jobs = fromStructuredData();
    if (!jobs.length) {
        const list = fromRepeatedBlocks();
        jobs = list.length ? list : fromSingleJob();
    }
    const seen = new Set();
    jobs = jobs.filter((j) => {
        const key = `${j.title}|${j.company}|${j.url}`.toLowerCase();
        return !seen.has(key) && seen.add(key);
    });
    return { url: httpUrl(location.href), title: clean(document.title), jobs: jobs.slice(0, MAX_JOBS) };
})
