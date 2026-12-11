# Job Alerts Bot: India tech jobs on Telegram, matched to your resume

A free, self-hosted job finder for job seekers in India. Upload your resume, pick your
city and the kinds of jobs you want, and connect a Telegram bot. Every hour it checks the
career pages of about 76 companies hiring in India (many in Hyderabad and Bengaluru) and 21 large employers'
Workday career sites, scores each new opening against your
resume and sends you the good ones, newest first.

**➡️ Start here: [SETUP_GUIDE.md](SETUP_GUIDE.md)** (about 20 minutes, no coding) · 🌐 [Project page](https://kathi-tarun-kumar-reddy.github.io/job-alerts-bot/)

- **Runs on GitHub Actions:** free for most users, and your laptop can stay off.
- **Works for many tech roles:** DevOps/Cloud, Software, Data, ML/AI, QA/Testing, IT Support and Security.
- **Any Indian city:** jobs in your city come first, then other cities and remote roles, as you choose.
- **Explains every match:** a score out of 100, the skills you have and the skills you're missing.
- **Tracks your search:** Save / Applied / Not interested buttons, an auto-updated
  `DASHBOARD.md`, walk-in drive alerts, a daily summary and a report every two weeks.
- **Naukri morning routine:** a 9 AM checklist with a tip of the day taken from Naukri's own
  advice (with the source link) and a suggested headline built from your resume.
- **Never silently stops:** warns you on Telegram if hourly runs were missed, with optional
  free backup timer and dead-man's switch (see the setup guide).
- **Never applies for you,** never logs in to job portals and never sends your details anywhere.

## How it works

```
resume/ + config/my_settings.yml
        │  (a commit to either starts a run within minutes; the profile is rebuilt)
        ▼
config/candidate_profile.json   ← your skills, experience and duty lines; no name, email or phone
        │
every hour, 7 AM–midnight IST (GitHub Actions)
        ▼
1. Telegram buttons and commands since the last run are applied
2. New jobs are collected from employer job-board APIs (Greenhouse, Lever,
   SmartRecruiters, Ashby), Workday career sites (5 per run, politely) and,
   optionally, your Naukri/LinkedIn alert emails
3. Filters: your job types, India locations, your experience range, max 15 days old
4. Scoring: skills 35 · role 25 · experience 15 · responsibilities 15 · location 10
   (responsibilities use the free all-MiniLM-L6-v2 model, which runs on GitHub)
5. Telegram alerts: urgent → walk-ins → HIGH / GOOD → one REVIEW digest
6. data/ and DASHBOARD.md are saved back to your private repository
```

## Privacy by design

- **Your copy must be private.** The workflows check this and refuse to run in a public
  repository, so a mistake can't publish your data.
- **No personal details are stored.** Your name, email, phone number and links are never
  saved; the profile keeps only skills, experience and duty lines. You can also keep the
  resume out of the repository entirely by using the `RESUME_TEXT` secret.
- **Secrets stay secret.** Tokens and passwords live in GitHub Secrets and are never printed.
  Telegram buttons work only for your own Telegram user ID.
- **The tests use made-up data.** They use a fictional sample resume and never touch your
  files or send real messages.

## Folder structure

```
.
├── SETUP_GUIDE.md          step-by-step instructions for users
├── config/
│   ├── my_settings.yml         ← the one file you edit (city, job types, experience)
│   └── config.json             engine settings: job boards, scoring, limits
├── resume/                 ← put your resume here (in your private copy)
├── data/                   job list and your application history (written by the bot)
├── jobbot/
│   ├── profile/                reads your resume and builds your profile
│   ├── sources/                employer job boards and alert emails
│   ├── matching/               filters, job-type presets, AI scoring, walk-ins
│   ├── telegram/               alerts and button handling
│   ├── tracking/               dashboard, health alerts, reports
│   └── core/                   settings, safe HTTP, state files
├── tests/                  unit tests (fictional data only)
└── .github/workflows/
    ├── job-alerts.yml          hourly run (only in private repositories)
    ├── setup-check.yml         "check my settings": sends a test message
    ├── check-code-tests.yml    runs the tests when code changes
    └── check-career-sites.yml  read-only health check of the job boards
```

## For developers

```bash
pip install -r requirements.txt pyyaml pypdf
python -m unittest discover -s tests -t . -p "test_*.py"   # all external calls mocked
python -m tests.test_ai_integration                        # real model, temporary files
python -m jobbot.validate_boards --candidates gh:acme,lv:foo   # check new boards before adding them
```

To add a company, find its public board on Greenhouse, Lever, SmartRecruiters or Ashby.
Check it with `validate_boards`, and add it to `config/config.json` only if it has real
India openings. Pull requests are welcome.

## Disclaimer

This project is provided as is, with no guarantee that it finds every job or that any job
is genuine. Always check postings on the employer's own website, and never pay for a job.
It uses only public job-board APIs and your own alert emails; it does not scrape, log in to,
or bypass any website's protections.

## License

[MIT](LICENSE). You may use, change and share this project; keep the copyright notice.
Originally created by [kathi-Tarun-Kumar-Reddy](https://github.com/kathi-Tarun-Kumar-Reddy).
