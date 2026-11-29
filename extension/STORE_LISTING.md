# Store listing: Job Extract

Version 1.0.0. Text for Chrome Web Store and Edge Add-ons. Upload
`job-extract-1.0.0.zip` (`npm run build:extension`). Images are in `store/`
(`../.venv/bin/python scripts/store.py`).

## Name
Job Extract: Resume Match

## Short description (max 132 characters)
See how well each job on the page matches your resume. Private: everything stays on your computer.

## Category and language
Productivity (Workflow & Planning if a subcategory is asked for). English.

## Full description
See how well each job on a page matches your resume, without uploading your resume anywhere.

FEATURES
• Match scores: open a page of job listings, click the icon, and see each job ranked against your resume
• Clear reasons: which of the job's skills you have, which are missing, and how your titles and experience compare
• Your profile, your control: fix or add skills, job titles and years of experience at any time
• Filter by workplace, keyword or strong matches
• Copy your results or export them as CSV or JSON
• Your last 20 scans, ready to reopen
• Optional AI review that runs on your own computer, on browsers and devices that support it
• Works offline, with light and dark themes and full keyboard support

HOW TO USE
1. Click the Job Extract icon and add your resume (PDF, DOCX or TXT)
2. Open any page with job listings
3. Click the icon again to see your matches

PRIVACY
Your resume is read on your computer and never uploaded. Only the skills, job titles and years found in it are kept, along with the file's name. There is no account, advertising, analytics or tracking, and nothing is sent to us. Delete everything at any time in Settings.

GOOD TO KNOW
• It reads the page you have open, only when you ask it to. It does not browse sites for you.
• Scores are a guide based on the text of the page. Jobs with too little detail show "?" instead of a score.
• It works best on pages in English, and can't read jobs inside embedded frames.
• It is not available in Incognito windows.

PERMISSIONS
• It can read the current page only after you click its icon or press its shortcut. It has no standing access to any website.

SUPPORT
https://github.com/aadvikchaturvedi/Agentic-Profile-to-Job-Matcher/issues

## Single purpose
Shows how well the job listings on the page the user is viewing match the user's resume.

## Permission justifications
- **activeTab**: Lets the extension read job listings from the current tab, only after the user clicks the toolbar icon or presses the keyboard shortcut. It is used instead of access to all websites.
- **scripting**: Runs the extension's own packaged function once in the current tab to read job titles, companies, locations, salaries, links and descriptions. It does not change the page, and no code is downloaded.
- **sidePanel**: Shows the matches beside the job page, so the user can compare them with the listings.
- **storage**: Saves the user's profile (skills, job titles, years of experience, resume file name) and last 20 scans on the user's own device.
- **Host permissions**: none requested.
- **Remote code**: No. All code is in the package.

## Data usage answers (Chrome)
Google counts data handled only on the device as "handled", so disclose it:
- **Personally identifiable information**: Yes. Resume file name, job titles, experience (the file name may contain the user's name).
- **Website content**: Yes. Job listings on a page the user chooses to scan.
- **Web history**: Yes. Addresses and titles of the last 20 pages the user chose to scan.
- Health, financial, authentication, personal communications, location, user activity: No.
- Certify all three: not sold to third parties; not used for unrelated purposes; not used for creditworthiness or lending.

The form's wording changes. Answer what it asks; all of this stays on the device and is never transmitted.

## Privacy policy URL
https://aadvikchaturvedi.github.io/Agentic-Profile-to-Job-Matcher/privacy.html
(live only after GitHub Pages is turned on, see below)

## Images (`store/`)
| File | Size | Shows |
|---|---|---|
| `../public/icons/icon-128.png` | 128×128 | Store icon |
| `screenshot-1-welcome.png` | 1280×800 | First run |
| `screenshot-2-results.png` | 1280×800 | Ranked matches |
| `screenshot-3-why.png` | 1280×800 | Why a job scored as it did |
| `screenshot-4-settings.png` | 1280×800 | Editing the profile |
| `screenshot-5-dark.png` | 1280×800 | Dark theme |
| `promo-440x280.png` | 440×280 | Promo tile |

## Before submitting
1. Load `dist` unpacked in your own Chrome and Edge, and confirm the **toolbar icon** works on a few job sites.
2. Turn on GitHub Pages: repo **Settings → Pages → Deploy from a branch → `main`, `/docs`**. Open the privacy URL and check that it loads.
3. Have a support email you're happy to make public. Verify it in the dashboard.

## Submit: Edge Add-ons (no fee)
1. Register at https://partner.microsoft.com/dashboard/microsoftedge
2. **Create new extension**, and upload the zip.
3. Choose public availability and markets, then Productivity, the privacy URL and the support link.
4. Paste the description, add the icon, screenshots and tile, and answer the privacy questions from this file.
5. In the notes for certification, paste: "No account needed. Add any text resume, open a page of job listings, and click the toolbar icon."
6. **Publish**.

## Submit: Chrome Web Store (one-time registration fee)
1. Register at https://chrome.google.com/webstore/devconsole
2. **New item**, and upload the zip.
3. **Store listing**: description, category, language, icon, screenshots, tile.
4. **Privacy**: single purpose, justifications, remote code "No", data usage, privacy URL.
5. **Distribution**: free, public. **Test instructions**: the same note as for Edge.
6. **Submit for review**.

## Share without a store: GitHub Releases (free)
Create a release tagged `v1.0.0` and attach the zip. People unzip it and use **Load unpacked**; it won't update itself.

## Version history
- **1.0.0** (first release)
