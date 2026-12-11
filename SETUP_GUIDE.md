# Setup guide: your own job alerts on Telegram

This guide takes you from zero to job alerts on your phone in about **20 minutes**.
You don't need to write any code. Everything runs on GitHub for free, so your laptop
does not need to stay on.

**What you need**
- A free [GitHub](https://github.com) account
- [Telegram](https://telegram.org) on your phone
- Your resume as a **text-based** PDF, Word (.docx) or .txt file. A scanned photo of a resume will not work.

**What you get**
- Alerts for new jobs at about 58 companies hiring in India, checked every hour from 7 AM to midnight
- Each alert shows a match score against your resume, the skills you have and the skills you're missing
- Buttons on every alert: 🚀 Apply now · ⭐ Save · 📋 Details · ✅ Mark as applied · ❌ Not interested
- A tracker page (`DASHBOARD.md`), a daily summary, walk-in drive alerts and a report every two weeks

> **The bot never applies for you.** It only finds and ranks jobs. You open each job and
> apply yourself on the employer's own website.

---

## Step 1: Create your own private copy

1. Open the project page: `https://github.com/kathi-Tarun-Kumar-Reddy/job-alerts-bot`
2. Click the green **Use this template** button, then **Create a new repository**.
3. Give it any name, for example `my-job-alerts`.
4. Choose **Private**. ⚠️ This matters: your copy will hold your resume details and
   your job history. The bot refuses to run in a public copy.
5. Click **Create repository**.

> Why not "Fork"? A fork of a public repository is always public, so everyone could
> see your data. "Use this template" gives you a private copy that is yours alone.

---

## Step 2: Add your resume

In **your** new repository:
1. Open the `resume` folder, then click **Add file → Upload files**.
2. Upload your resume and name it `resume.pdf`, `resume.docx` or `resume.txt`.
   Upload only one file.
3. Click **Commit changes**.

The bot reads three things from it: your **skills**, your **total experience** (for example
"4 years of experience") and your duty or achievement lines. It does **not** store your
name, email, phone number or links.

<details>
<summary>Prefer not to upload the file? Use a secret instead.</summary>

Copy the text of your resume. Then go to **Settings → Secrets and variables → Actions → New
repository secret**, enter the name `RESUME_TEXT`, paste the text and save. Secrets are
encrypted and never shown in logs.
</details>

---

## Step 3: Choose your city and job types

Open `config/my_settings.json` and click the ✏️ (edit) button. Every setting has a help line
just above it (the lines starting with `_`) listing what you can choose. Change the values,
then click **Commit changes**.

### Editing rules (most setup errors come from these)

1. Change only the value **after** the colon. Don't rename or delete the setting names.
2. Text goes in straight double quotes: `"Hyderabad"`. If you copy from WhatsApp or Word, the
   quotes may turn curly (`“Hyderabad”`). Retype them as plain quotes `"`.
3. `true`, `false`, `null` and numbers have **no** quotes: `true`, `4.5`, `null`.
4. Every line ends with a comma, **except the last setting** before the closing `}`.
5. Lists use square brackets, with a comma between items: `["Hyderabad", "Chennai"]`.
   An empty list is `[]`.
6. Don't paste the whole list of cities or job types. Pick only the ones you want.

### Ready-made examples (copy the lines you need)

| I want… | Set |
|---|---|
| One city, plus other cities lower down | `"preferred_city": "Pune",` and `"other_indian_cities": true,` |
| Only these 3 cities | `"preferred_city": ["Hyderabad", "Bengaluru", "Chennai"],` and `"other_indian_cities": false,` |
| Only my cities, no remote jobs | `"other_indian_cities": false,` and `"remote_jobs": false,` |
| Software developer jobs | `"job_types": ["software"],` |
| Data and AI jobs | `"job_types": ["data", "ml_ai"],` |
| Fresher | `"experience_years": 0,` |
| My resume doesn't state my experience | `"experience_years": 3.5,` (your number) |
| Skip contract jobs | `"exclude_title_keywords": ["contract"],` |

| Setting | What it does | Example |
|---|---|---|
| `preferred_city` | Your city, or a list of up to 5 cities such as `["Hyderabad", "Bengaluru", "Chennai"]`. Jobs there are shown first. | `"Pune"`, `"Hyderabad"`, `"Chennai"`, `"Bengaluru"` (spelling variants such as `"Bangalore"` also work) |
| `other_indian_cities` | Also show jobs in other Indian cities. Set `false` to get only your `preferred_city` cities | `true` / `false` |
| `remote_jobs` | Also show remote jobs in India | `true` / `false` |
| `job_types` | One or more job families (list below) | `["software"]` or `["data", "ml_ai"]` |
| `experience_years` | Your total experience. `null` reads it from your resume. | `null`, `0` (fresher), `3`, `4.5` |
| `target_roles` | Optional: your own example job titles. Empty uses the defaults for your job types. | `["Java Developer", "Backend Engineer"]` |
| `extra_title_keywords` | Optional: extra title words to include | `["mainframe", "salesforce"]` |
| `exclude_title_keywords` | Optional: title words to skip | `["contract", "night shift"]` |
| `include_senior_roles` | Also show Manager, Architect and Principal titles | `false` |
| `include_internships` | Also show internships and trainee roles. This is automatic when experience is 0. | `false` |
| `walk_in_alerts` | Alert walk-in drives in your city right away | `true` |
| `walk_in_other_cities` | Also alert walk-ins in other cities | `false` |
| `naukri_reminder` | 9 AM reminder to refresh your Naukri profile | `true` |
| `daily_summary` | 9 PM summary of the day | `true` |
| `fortnightly_report` | Progress report every second Sunday | `true` |

**Job types**

| `job_types` value | Covers |
|---|---|
| `devops_cloud` | DevOps, SRE, Cloud, Platform, Kubernetes, Build and Release, Linux admin |
| `software` | Software engineer, backend, frontend, full stack, Java, Python, .NET, mobile, SDE |
| `data` | Data engineer, data analyst, data scientist, BI, ETL, SQL developer |
| `ml_ai` | Machine learning, AI, GenAI, NLP and computer vision engineers |
| `qa_testing` | QA, automation testing, SDET, performance and manual testing |
| `it_support` | Technical and application support, system and network administration, DBA |
| `security` | Security engineer, SOC analyst, cyber security, VAPT, cloud security |

Supported cities: every major Indian city. The full list is in the `_preferred_city` help line
of `config/my_settings.json`. Common spellings such as Bangalore, Gurgaon, Vizag and Trichy
also work.

### Common mistakes: wrong and right

| ❌ Wrong | ✅ Right | Why |
|---|---|---|
| `"preferred_city": "Ahmedabad, Bengaluru, Bhopal, …"` (every city) | `"preferred_city": ["Hyderabad", "Chennai"]` | Pick up to 5 cities. For all of India, use `"other_indian_cities": true` |
| `"preferred_city": “Hyderabad”` | `"preferred_city": "Hyderabad"` | Curly quotes aren't allowed; use plain `"` |
| `"preferred_city": Hyderabad` | `"preferred_city": "Hyderabad"` | Text needs quotes |
| `"experience_years": "4 years"` | `"experience_years": 4` | A plain number, no quotes |
| `"remote_jobs": "true"` or `True` | `"remote_jobs": true` | Lowercase `true`/`false`, no quotes |
| `"job_types": "software, data"` | `"job_types": ["software", "data"]` | A list, in square brackets |
| `"fortnightly_report": true,` followed by `}` | `"fortnightly_report": true` followed by `}` | No comma after the last setting |
| `"preferred_city": "Hyderabad"` followed by `"other_indian_cities": true` | `"preferred_city": "Hyderabad",` | A comma at the end of each line (except the last) |
| `"prefered_city": "Pune"` | `"preferred_city": "Pune"` | Setting names must be spelled exactly |

The bot forgives some small slips (for example `"yes"` for `true`, `"4.5"` for `4.5`, or
`"Bangalore"` for Bengaluru). For anything else, the setup check (step 6) tells you the
**line number** and **how to fix it**.

---

## Step 4: Create your Telegram bot (5 minutes)

1. In Telegram, open **@BotFather** and send `/newbot`. Choose a name and a username
   ending in `bot`. BotFather replies with a **token** like `123456789:ABCdef...`.
   Keep it secret.
2. Open your new bot and press **Start**. This is needed: a bot can't message you until you do.
3. Open **@userinfobot** and press **Start**. It replies with your **Id**, a number like `987654321`.

Now add three secrets in your GitHub repository: **Settings → Secrets and variables →
Actions → New repository secret**.

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from BotFather |
| `TELEGRAM_CHAT_ID` | your Id from @userinfobot |
| `TELEGRAM_AUTHORIZED_USER_ID` | the same Id again. Only this person can use the bot's buttons. |

---

## Step 5: Let GitHub Actions save its work

1. **Settings → Actions → General → Workflow permissions**: choose **Read and write
   permissions**, then **Save**. The bot needs this to save your job list and tracker.
2. Open the **Actions** tab. If you see *"Workflows aren't being run on this repository"*,
   click **I understand my workflows, go ahead and enable them**.

---

## Step 6: Check everything (2 minutes)

1. Go to **Actions → "Setup: check my settings" → Run workflow → Run workflow**.
2. Within a minute you should get a Telegram message titled **"✅ Your job-alert profile"**.
   It shows your city, job types, experience and the skills found in your resume.
3. If something is wrong, edit `config/my_settings.json` or your resume and run the check again.
   If the run turns red, open it: the error message says exactly what to fix.

Then start the first real search: **Actions → "Job Alerts" → Run workflow**. After that,
it runs by itself every hour from 7 AM to midnight (India time).

🎉 **Done.** Alerts will arrive as new matching jobs are posted.

---

## Using the bot

**Alert levels**
- 🚨 **URGENT**: a strong match (80%+) posted within the last hour. Apply quickly.
- 🔥 **HIGH** (80%+) and ✅ **GOOD MATCH** (65%+): sent one by one, your city first.
- 🔎 **REVIEW** (50%+): weaker or incomplete matches, grouped into one digest message.
- 🚶 **WALK-IN DRIVE**: walk-ins in your city, always sent individually.

**Buttons:** your taps are recorded at the next hourly run. 🚀 Apply opens the job page straight away.

**Commands** (send them to your bot):
`/latest` · `/high` · `/walkins` · `/saved` · `/applied` · `/stats` · `/status` · `/help`
To record progress on a job: `/status <job-key> INTERVIEW` (also `OFFER`, `REJECTED`, `APPLIED`).
The job key is shown in `/latest` and on the dashboard.

**Your tracker:** open `DASHBOARD.md` in your repository. It lists your applications, open
matches, walk-ins and source health, and updates itself after every run.

**Updating your resume:** upload the new file over the old one (same name) and commit. The
bot rebuilds your profile on the next run and sends you the new summary.

---

## Optional: also get Naukri and LinkedIn jobs

Naukri and LinkedIn do not allow bots on their websites, so the bot reads the **job alert
emails** they send you instead.

1. On Naukri, create job alerts (and a **walk-in** alert) for your roles and city, with email delivery.
   On LinkedIn, open Jobs, search your role and city, click **Set alert**, and choose email.
2. Turn on 2-step verification for your Gmail account, then create an **App password**
   (Google Account → Security → App passwords).
3. Add these secrets: `IMAP_USER` = your Gmail address, `IMAP_PASSWORD` = the app password
   (never your normal password).

The bot only **reads** those alert emails. It never sends, deletes or changes any email.

---

## Costs

- **Telegram:** free.
- **GitHub:** private repositories get **2,000 free Actions minutes a month** on the Free plan.
  This bot uses about 1,100–1,600 minutes, so it normally stays free. To use fewer minutes, run
  it less often: edit the `cron` line in `.github/workflows/job-alerts.yml`
  (e.g. `"30 1-17/2 * * *"` = every 2 hours). Check GitHub's billing page for the current allowance.

---

## Please take care

- **Keep your copy private.** Never make it public, and never share your bot token or app password.
  If a token leaks, send `/revoke` to @BotFather and update the secret.
- **Check every job before applying.** Links go to the companies' own career pages
  (Greenhouse, Lever, SmartRecruiters, Ashby). **Never pay anyone for a job.** Genuine employers don't charge fees.
- **Scores are guidance, not decisions.** The bot only knows what your resume and the job post
  say. Read the full description before you apply.
- **Nothing is applied for you.** The bot never logs in to job sites, fills forms or sends your
  details to employers.
- **Coverage is limited** to the companies listed in `config/config.json` (about 58, all
  checked to hire in India) plus your Naukri and LinkedIn alert emails. Many companies are not covered.
- **Keep your resume up to date.** The matching is only as good as your resume.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| No Telegram message after the setup check | Did you press **Start** in your bot? Are the three Telegram secrets correct, with no spaces? |
| "This repository is public" | Settings → General → Danger Zone → **Change visibility** → Private |
| "No resume found" / "Very little text could be read" | Upload a text-based PDF, a .docx or a .txt to `resume/`, or use the `RESUME_TEXT` secret |
| "Your resume does not state your total experience" | Set `"experience_years": 4` (your number) in `config/my_settings.json` |
| "has a typing mistake on line …" | Open `config/my_settings.json`, go to that line and follow the "How to fix" text. See *Common mistakes* in step 3 |
| "Unknown setting(s) … did you mean …" | A setting name is misspelled. Use the suggested name |
| "is not a known Indian city" | Use cities from the `_preferred_city` help line (not the whole list) |
| "the maximum is 5" | List at most 5 cities. For all of India, keep your main cities and set `"other_indian_cities": true` |
| "job_types must list one or more of" | Use the exact names from the job types table, in a list: `["software"]` |
| Buttons don't respond | Taps are handled at the next hourly run. Check `TELEGRAM_AUTHORIZED_USER_ID`. |
| "Permission denied" when saving state | Step 5: choose **Read and write permissions** |
| Too many or too few alerts | Change `job_types`, `other_indian_cities`, `extra_title_keywords` or `exclude_title_keywords` |
| A run failed | You get a Telegram alert with a link. Open it to see the error, then use **Re-run jobs**. |

## Getting updates from the original project

Copies made with "Use this template" don't update automatically. To get improvements,
compare your copy with the original project and copy over the changed files in `jobbot/`
and `.github/workflows/`. Keep your own `config/my_settings.json`, `resume/` and `data/`.
