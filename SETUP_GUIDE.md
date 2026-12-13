# Setup guide: your own job alerts on Telegram

This guide takes you from zero to job alerts on your phone in about **20 minutes**.
You don't need to write any code. Everything runs on GitHub for free, so your laptop
does not need to stay on.

🌐 New here? See the [project page](https://kathi-tarun-kumar-reddy.github.io/job-alerts-bot/) for a quick overview.

**What you need**
- A free [GitHub](https://github.com) account
- [Telegram](https://telegram.org) on your phone
- Your resume as a **text-based** PDF, Word (.docx) or .txt file. A scanned photo of a resume will not work.

**What you get**
- Alerts for new jobs at about 76 companies hiring in India (many with offices in Hyderabad and
  Bengaluru) plus 21 large employers' Workday career sites, checked every hour from 7 AM to midnight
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

Open `config/my_settings.yml` and click the ✏️ (edit) button. The file explains itself: every
setting has `#` help lines above it listing what you can choose. Change only the words **after
the colon**, then click **Commit changes**. It looks like this:

```yaml
# Jobs in OTHER Indian cities too?   yes = all of India (your cities first)
#                                    no  = only the cities above
other_indian_cities: yes
```

### Ready-made examples (copy the lines you need)

| I want… | Write |
|---|---|
| One city, plus other cities lower down | `preferred_city: Pune` and `other_indian_cities: yes` |
| Only these 3 cities | `preferred_city: [Hyderabad, Bengaluru, Chennai]` and `other_indian_cities: no` |
| Only my cities, no remote jobs | `other_indian_cities: no` and `remote_jobs: no` |
| Software developer jobs | `job_types: [software]` |
| Data and AI jobs | `job_types: [data, ml_ai]` |
| Fresher | `experience_years: 0` |
| My resume doesn't state my experience | `experience_years: 3.5` (your number) |
| Experience read from my resume | `experience_years: auto` |
| Skip contract jobs | `exclude_title_keywords: [contract]` |

### Simple rules

1. Keep each setting on **one line**: `name: value`, with a **space after the colon**.
2. Don't change the setting names (the part before the colon) and don't delete lines.
3. Several values go in square brackets with commas: `[Hyderabad, Chennai]`. None at all is `[]`.
4. Answers are `yes` or `no`.
5. No quotes needed. Don't use Tab to indent; start every setting at the beginning of the line.
6. Lines starting with `#` are only help text. You can leave them as they are.

### Common mistakes: wrong and right

| ❌ Wrong | ✅ Right | Why |
|---|---|---|
| `preferred_city: Ahmedabad, Bengaluru, Bhopal, …` (every city) | `preferred_city: [Hyderabad, Chennai]` | Pick up to 5 cities. For all of India, use `other_indian_cities: yes` |
| `preferred_city:Hyderabad` | `preferred_city: Hyderabad` | A space is needed after the colon |
| `preferred_city:` with the city on the next line | `preferred_city: Hyderabad` | Name and value on the same line |
| `preferred_city: [Hyderabad, Chennai` | `preferred_city: [Hyderabad, Chennai]` | Close the bracket |
| `   remote_jobs: yes` (indented) | `remote_jobs: yes` | Start at the beginning of the line |
| `job_types: [Software Developer]` | `job_types: [software]` | Use the job type names from the file |
| `prefered_city: Pune` | `preferred_city: Pune` | Setting names must be spelled exactly |

The bot forgives small slips such as `Bangalore` for Bengaluru, `4 years` for 4, or `true` for
`yes`. For anything else it sends you a Telegram message with the **line number** and **how to fix it**.

<details>
<summary>All settings at a glance</summary>

| Setting | What it does |
|---|---|
| `preferred_city` | Your city, or up to 5 cities. Jobs there are shown first. |
| `other_indian_cities` | `yes`: also other Indian cities. `no`: only your cities. |
| `remote_jobs` | Also remote jobs in India |
| `job_types` | One or more of `devops_cloud`, `software`, `data`, `ml_ai`, `qa_testing`, `it_support`, `security` |
| `experience_years` | `auto` (from your resume), `0` (fresher) or your years, e.g. `4.5` |
| `target_roles` | Optional: job titles you want, e.g. `[Java Developer, Backend Engineer]` |
| `extra_title_keywords` | Optional: extra title words to include |
| `exclude_title_keywords` | Optional: title words to skip |
| `include_senior_roles` | Also Manager, Architect and Principal titles |
| `include_internships` | Also internships and trainee roles (automatic for freshers) |
| `walk_in_alerts` / `walk_in_other_cities` | Walk-in drive alerts in your cities / in other cities too |
| `daily_summary` / `fortnightly_report` | 9 PM summary / report every second Sunday |

</details>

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

## Step 6: That's it, the bot starts by itself

You don't need to start anything by hand:

| When | What happens |
|---|---|
| You commit your resume or `my_settings.yml` | The bot runs **within a few minutes** and sends you **"✅ Your job-alert profile"** (your cities, job types, experience and the skills found in your resume), then the first job alerts. |
| Every hour, 7 AM to midnight (India time) | It checks for new jobs and alerts you. |
| You add the Telegram secrets later | The next hourly run picks them up. |
| Something in your resume or settings is wrong | You get **"⚠️ Your job bot needs one fix"** on Telegram with exactly what to change. Fix it and commit; the bot retries by itself. |

No message after an hour? Check step 4 (did you press **Start** in your bot?) and step 5. You
can also run **Actions → "Setup: check my settings" → Run workflow** at any time to test
everything and get the profile message again.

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

**Updating your resume or settings:** upload the new file over the old one (same name), or edit
`config/my_settings.yml`, and commit. The bot runs within a few minutes and sends you the new summary.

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
- **Coverage is limited** to the companies listed in `config/config.json` (about 76, all
  checked to hire in India, plus 21 Workday career sites) and your Naukri and LinkedIn alert emails.
  Companies with their own custom career portals are not covered. Workday sites limit how often
  they can be read, so the bot checks 5 of them per run and simply skips one that says "slow down".
- **Keep your resume up to date.** The matching is only as good as your resume.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| No Telegram message at all | Did you press **Start** in your bot? Are the Telegram secrets correct, with no spaces? Is your copy private? |
| "⚠️ Your job bot needs one fix" | Do what the message says, then commit. The bot retries by itself. |
| "This repository is public" | Settings → General → Danger Zone → **Change visibility** → Private |
| "No resume found" / "Very little text could be read" | Upload a text-based PDF, a .docx or a .txt to `resume/`, or use the `RESUME_TEXT` secret |
| "Your resume does not state your total experience" | Set `experience_years: 4` (your number) in `config/my_settings.yml` |
| "has a typing mistake near line …" | Go to that line in `config/my_settings.yml` and follow the "How to fix" text. See *Common mistakes* in step 3 |
| "Unknown setting(s) … did you mean …" | A setting name is misspelled. Use the suggested name |
| "is not a known Indian city" | Use cities from the help lines above `preferred_city` (not the whole list) |
| "the maximum is 5" | List at most 5 cities. For all of India, keep your main cities and set `other_indian_cities: yes` |
| "job_types must list one or more of" | Use the names from the file, e.g. `job_types: [software]` |
| Buttons don't respond | Taps are handled at the next hourly run. Check `TELEGRAM_AUTHORIZED_USER_ID`. |
| "Permission denied" when saving state | Step 5: choose **Read and write permissions** |
| Too many or too few alerts | Change `job_types`, `other_indian_cities`, `extra_title_keywords` or `exclude_title_keywords` |
| A run failed | You get a Telegram alert with a link. Open it to see the error, then use **Re-run jobs**. |
| "⚠️ The bot missed N hourly runs" | GitHub skipped scheduled runs. Set up the backup timer in *Never miss a run* below. |
| Source health shows `workday RATE_LIMITED` | Normal: a Workday site asked the bot to slow down. It tries again in a later run. |

---

## Never miss a run (optional, recommended)

GitHub's hourly timer is "best effort": on busy days it can delay or **skip** runs, and a
run that never starts can't send you any message. Two free services fix this.

**1. A backup timer (cron-job.org) that starts the bot every hour**

1. On GitHub: your profile picture → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**. Repository access: **Only select repositories** →
   your job-alerts copy. Permissions: **Actions → Read and write**. Nothing else. Copy the token.
2. Sign up at [cron-job.org](https://cron-job.org) (free) and create a cron job:
   - URL: `https://api.github.com/repos/<your-username>/<your-repo>/actions/workflows/job-alerts.yml/dispatches`
   - Schedule: every hour at minute 35
   - Advanced → Request method: **POST**
   - Headers: `Authorization: Bearer <your token>` and `Accept: application/vnd.github+json`
   - Request body: `{"ref":"main"}`
3. Save and press **Test run**. A new run appears in your **Actions** tab.

**Or use Google Apps Script instead of cron-job.org** (free, runs on Google's servers with
your Google account; use the same token from step 1):

1. Open [script.google.com](https://script.google.com) → **New project**. Replace the code with
   this, putting your GitHub username and repository name in the URL:

   ```javascript
   // Starts the Job Alerts workflow on GitHub. The token is kept in Script Properties, not here.
   function startJobBot() {
     var hour = Number(Utilities.formatDate(new Date(), 'Asia/Kolkata', 'H'));
     if (hour >= 1 && hour < 7) return;                 // quiet hours 01:00-06:59 IST
     var token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
     if (!token) throw new Error('Add GITHUB_TOKEN in Project Settings > Script Properties');
     var res = UrlFetchApp.fetch(
       'https://api.github.com/repos/<your-username>/<your-repo>/actions/workflows/job-alerts.yml/dispatches',
       { method: 'post', contentType: 'application/json', muteHttpExceptions: true,
         headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json',
                    'X-GitHub-Api-Version': '2022-11-28' },
         payload: JSON.stringify({ ref: 'main' }) });
     var code = res.getResponseCode();
     console.log('GitHub answered ' + code + (code === 204 ? ' (OK, run started)' : ': ' + res.getContentText().slice(0, 300)));
     if (code !== 204) throw new Error('GitHub answered ' + code + ' - see the log above');
   }
   ```
2. **Project Settings** (gear icon) → **Script Properties** → **Add script property**:
   name `GITHUB_TOKEN`, value = your token → **Save**. Never paste the token into the code.
3. Back in the editor, choose `startJobBot` → **Run** → **Review permissions** → pick your
   account. Google shows "Google hasn't verified this app" because the script is your own:
   **Advanced** → **Go to (project name) (unsafe)** → tick **Select all** → **Continue**.
   The log should say `GitHub answered 204 (OK, run started)`.
4. **Triggers** (clock icon) → **Add Trigger** → function `startJobBot`, deployment **Head**,
   event source **Time-driven**, type **Hour timer**, **Every hour**, failure notifications
   **Notify me immediately** → **Save**. Keep exactly one trigger. Google picks the minute
   within each hour, and emails you if GitHub ever refuses (for example an expired token).
   Want to test first? Make the trigger **Specific date and time** a few minutes ahead, check
   that a run appears in **Actions**, then edit it to **Hour timer**.

| GitHub answered | Meaning | Fix |
|---|---|---|
| 204 | Working | Nothing to do |
| 401 | Token not accepted | Copy the token again, without spaces or line breaks |
| 403 | Token lacks permission | Token → Repository permissions → **Actions: Read and write** |
| 404 | Wrong address, or the token can't see the repository | Check `<your-username>/<your-repo>` and the token's repository access |
| 422 | Wrong request body | The body must be `{"ref":"main"}` |

Use one backup timer (cron-job.org **or** Apps Script), not both.

No double alerts: if GitHub's own timer already ran in the last 40 minutes, the extra run
stops straight away.

**2. A "dead-man's switch" (healthchecks.io) that warns you when the bot goes quiet**

1. Sign up at [healthchecks.io](https://healthchecks.io) (free) and add a check.
   Schedule: Cron `30 0,7-23 * * *`, time zone **Asia/Kolkata**, grace time **1 hour 30 minutes**.
2. **Integrations → Telegram**: connect it, so the warning comes to your phone.
3. Copy the check's ping URL (`https://hc-ping.com/...`) and add it as the GitHub secret
   `HEALTHCHECK_URL`.

Every run now checks in. If no run checks in on time, healthchecks.io messages you, even
when GitHub didn't start the bot at all.

## Getting updates from the original project

Copies made with "Use this template" don't update automatically. To get improvements,
compare your copy with the original project and copy over the changed files in `jobbot/`
and `.github/workflows/`. Keep your own `config/my_settings.yml`, `resume/` and `data/`.
