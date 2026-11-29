from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from new.config import settings

router = APIRouter(tags=["privacy"])


def _page() -> str:
    days = settings.retention_days
    contact = escape(settings.privacy_contact, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Privacy policy | Job Extract</title>
</head>
<body>
<main>
<h1>Job Extract privacy policy</h1>
<p>Last updated: 29 November 2026</p>
<p>Job Extract reads job listing pages you choose and compares the jobs with your resume.
There is no account, no advertising and no analytics. We don't sell your data.</p>

<h2>What we store</h2>
<ul>
<li><strong>A random ID</strong> created in your browser. We store only a one-way hash of it.
It works like a password: anyone who has it can see your data.</li>
<li><strong>Your resume:</strong> the file name, the text taken from it (up to 50,000 characters)
and the profile built from it (skills, job titles, years of experience and seniority).
The file itself is not kept.</li>
<li><strong>Your runs:</strong> the page addresses you submit, the jobs found, progress messages and match scores.</li>
</ul>
<p>Your IP address is held in memory to limit abuse, normally for an hour or two, and is not saved to our database.
Our server logs record requests and page addresses for up to 7 days.
Our hosting provider may also log IP addresses.</p>

<h2>Who else receives it</h2>
<ul>
<li><strong>Groq</strong> (AI processing). When you upload a resume, up to the first 8,000 characters
of its text are sent to Groq to build your profile. During a run, that profile, job details and text from the
job page may be sent to score matches and find jobs.
Groq's handling of that data is described in
<a href="https://console.groq.com/docs/your-data">Your Data in GroqCloud</a>.</li>
<li><strong>Fly.io</strong> hosts our server and database.</li>
<li><strong>The job sites you choose.</strong> Our server visits the page, so the site sees our
server's address, not yours. Your resume is never sent to them.</li>
</ul>

<h2>How long we keep it</h2>
<ul>
<li>Runs are deleted {days} days after you start them, and resumes {days} days after you upload them.</li>
<li>Our hosting provider keeps backup snapshots of the database for up to 5 days,
so deleted data can remain in backups for that long.</li>
</ul>

<h2>How to delete your data</h2>
<p>Use <strong>Delete my data</strong> in the extension's settings. It stops your runs and immediately deletes
your resumes, runs, jobs and scores from our database. You can also remove only your resume there.</p>
<p>Do this before uninstalling or clearing the extension's data. Without your ID we can't tell
which data is yours, and it will be deleted when it expires.</p>

<h2>Use of data</h2>
<p>We use your data only to find and match jobs for you and to keep the service secure. Our use of
information complies with the
<a href="https://developer.chrome.com/docs/webstore/program-policies/limited-use">Chrome Web Store User Data Policy</a>,
including the Limited Use requirements.</p>

<h2>Contact</h2>
<p>Questions: <a href="{contact}">{contact}</a>. Please don't post personal information there, because it is public.</p>
</main>
</body>
</html>
"""


@router.get("/privacy", response_class=HTMLResponse)
async def privacy():
    return HTMLResponse(_page())
