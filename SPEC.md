# Job Agent: Product and Technical Spec

Last updated: 2026-12-26

## 1. Overview

Job Agent is a public web app that finds recent job postings and ranks them against a user's
goals, skills and resume. Users sign in with Google, choose an AI model, describe what they
want, and get a shortlist with fit scores and a short pitch for each job. They can save jobs
and return to apply later.

- **Live app:** https://amirsjobagent.streamlit.app
- **Code:** a single Streamlit file, `app.py`

### Goals

- Turn a role, a location and optional background into a ranked list of real, linked jobs.
- Work at no cost to the user, with the option to bring their own AI account.
- Keep each user's saved jobs private and available between visits.

### Out of scope

- Applying to jobs on the user's behalf.
- Scraping job sites or signing in to LinkedIn.
- Username and password accounts.
- Using Claude or ChatGPT subscriptions. Users connect OpenRouter or enter an API key instead.

## 2. User flow

1. The user opens the app and selects **Continue with Google**.
2. In the sidebar, they choose an AI model source and a model. Free models are the default.
3. They fill in the search form and select **Find jobs**.
4. The app plans searches, finds jobs and ranks them, showing progress as it goes.
5. Results appear in tabs. The user can view, save or remove each job.
6. On a later visit, saved jobs are available as soon as they sign in.

## 3. Functional requirements

### 3.1 Sign-in

- Google is the only sign-in method.
- Signed-out visitors see only the welcome page.
- If login settings are missing, the app shows a setup message and nothing else.

### 3.2 AI model sources

| Source | Models offered | Who pays |
|---|---|---|
| Free models (default) | OpenRouter models whose ID ends in `:free` | App owner's OpenRouter key |
| My OpenRouter account | All OpenRouter models | User, through OpenRouter login |
| My Claude API key | Models available to that key | User |
| My OpenAI API key | GPT text models available to that key | User |

User keys are held in memory for the session and are never written to the database.

### 3.3 Search form

| Field | Required | Behavior |
|---|---|---|
| Target roles | Yes | Choose several, or type new ones |
| Locations | Yes | Choose several, or type new ones; includes Remote, Hybrid and On-site |
| Level | Yes | Any level (default), Entry, Senior or Executive |
| Date posted | Yes | This week (past 7 days), This month (default) or a custom range |
| Include job aggregators | Yes | On by default. Off focuses on employers' own job pages |
| Skills | No | Free text with no app limit; the AI model's own limit still applies |
| Resume | No | PDF with selectable text; the first 12,000 characters are used |

### 3.4 Search and ranking

1. **Plan:** the model writes 3 to 5 search queries. It is told to leave out personal details.
2. **Find:** each query runs twice through Tavily, once for LinkedIn only and once for all
   other sites. Each search returns up to 5 results dated within the chosen
   range. Pages with no known date are left out.
   With aggregators off, the search of other sites blocks a list of known aggregators
   (`AGGREGATORS`) and prefers hiring systems that employers post on (`EMPLOYER_SITES`).
   LinkedIn is searched either way.
3. **Filter:** only LinkedIn job pages (`/jobs/view/`) are kept, and duplicates are removed.
4. **Rank:** the model picks up to 8 jobs. Each gets a title, link, fit score out of 10,
   reasons, gaps and a 3-sentence pitch. Without skills or a resume, scoring uses only role,
   location and level, and the gaps and pitch are skipped.

### 3.5 Results

- Tabs: **Best matches**, **LinkedIn**, **Other sites** and **Saved jobs**.
- The ranked results can be downloaded as a Markdown file.
- If ranking fails, the jobs that were found are still shown.

### 3.6 Saved jobs

- Each user sees only their own saved jobs, newest first.
- A saved job stores the title, company, source, link and date saved. The company is filled in
  only when a LinkedIn title names it. The ranking and pitch are not stored.
- Each job has a status: Saved, Applied, In progress, Interview, Hired or Not hired.
- The tab shows the number of saved jobs, not counting archived ones.
- Jobs can be archived, which hides them from the main list, and restored later.
- If the hosted app has no database, saving is turned off and the app says so.

### 3.7 Daily limit

- Each Google account gets 5 searches a day (`DAILY_SEARCHES`), whichever model source it uses.
- A search counts when the Tavily search starts, so a failed planning step is not counted.
- Counts reset at midnight UTC, and also whenever the app restarts.

### 3.8 MCP server

AI assistants that support MCP, such as Claude, can connect to `mcp_server/server.py`. Users sign
in with Google and see the same saved jobs as in the app.

| Tool | What it does |
|---|---|
| `search_jobs` | Searches LinkedIn and the web, with the app's date and aggregator options |
| `list_saved_jobs` | Lists saved jobs and their status |
| `save_job` | Saves a job |
| `update_job_status` | Changes a job's status |
| `archive_job` | Archives or restores a job |
| `remove_job` | Permanently removes a job |

- The assistant does the planning and ranking, so the server uses no AI model.
- Each Google account gets 10 MCP searches a day, separate from the app's limit. Each uses two
  Tavily searches. Counts are kept in the database and reset at midnight UTC.

## 4. Architecture

```
Browser
  │
  ▼
Streamlit app (app.py)
  ├── Google ................ sign-in
  ├── OpenRouter / Claude / OpenAI ... query planning and ranking
  ├── Tavily ................ job search (LinkedIn pages and the wider web)
  └── Postgres (Supabase) ... saved jobs (local runs use SQLite if DATABASE_URL isn't set)
```

| Part | Technology |
|---|---|
| Interface and hosting | Streamlit, Streamlit Community Cloud |
| Sign-in | Streamlit's built-in login with Google (Authlib) |
| AI | `openai` package for OpenRouter and OpenAI, `anthropic` package for Claude |
| Job search | `tavily-python` |
| Resume reading | `pypdf` |
| Database | SQLAlchemy with `psycopg` |

### Data model

Table `job_tracker`, created automatically. Each user can save a link once.

| Column | Type | Contents |
|---|---|---|
| `id` | BIGINT | Primary key |
| `user_id` | TEXT | Google account ID |
| `job_title` | TEXT | Job title as found |
| `company` | TEXT | Company, if known |
| `job_source` | TEXT | LinkedIn or the site's address |
| `job_link` | TEXT | Job link |
| `saved_date` | DATE | Date saved |
| `status` | TEXT | One of the six statuses |
| `applied` | BOOLEAN | Worked out by the database: true for any status except Saved |
| `archived` | BOOLEAN | Hidden from the main list |

On Postgres, row level security is on with no policies. This blocks Supabase's public API; the
app connects as the table's owner and filters every query by `user_id`.

The MCP server adds two tables, also closed to Supabase's public API: `mcp_usage` (daily search
counts) and `mcp_logins` (encrypted login data, so logins survive restarts).

`job_core.py` holds the search and saved-jobs code that the app and the MCP server share.

## 5. Configuration

Secrets live in `.streamlit/secrets.toml` locally, which Git ignores, and in
**Settings → Secrets** on Streamlit. Top-level names must come before `[auth]`.

| Name | Section | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | Top level | Free models |
| `TAVILY_API_KEY` | Top level | Job search |
| `DATABASE_URL` | Top level | Saved jobs; required on the hosted app, optional locally |
| `redirect_uri` | `[auth]` | App address followed by `/oauth2callback` |
| `cookie_secret` | `[auth]` | Long random value that signs the login cookie |
| `client_id`, `client_secret` | `[auth]` | Google OAuth client |
| `server_metadata_url` | `[auth]` | `https://accounts.google.com/.well-known/openid-configuration` |

The `redirect_uri` differs between local and hosted use, and each one must also be listed in
the Google OAuth client.

### MCP server

It is designed for FastMCP Gateway, with entrypoint `mcp_server/server.py:mcp` and requirements
`mcp_server/requirements.txt`. The Gateway's own authentication must be off, because the server has
its own Google login. Settings are environment variables:

| Name | Purpose |
|---|---|
| `DATABASE_URL`, `TAVILY_API_KEY` | Same values as the app |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Same Google OAuth client as the app |
| `MCP_BASE_URL` | The server's address, without `/mcp` |
| `MCP_SECRET` | Long random value that signs and encrypts logins |

The Google OAuth client must also list `MCP_BASE_URL` followed by `/auth/callback`.

### Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Pushing to the `main` branch updates the hosted app.

## 6. Privacy and security

- Skills and resume text go to the selected AI model's provider. The app does not save them.
- Some free model providers may keep or train on prompts.
- Search queries go to Tavily. The model is instructed to leave personal details out of them,
  but this is not enforced in code.
- Job listings are untrusted text. The ranking prompt tells the model to ignore any
  instructions in them.
- OpenRouter login uses OAuth with PKCE, and each attempt is tied to the signed-in user.
- Logs record error types and status codes, not keys or resume content.

## 7. Error handling

| Situation | What the user sees |
|---|---|
| API key rejected | A message to check the key |
| Rate limit reached | A suggestion to wait or try another model |
| Account out of credit | A suggestion to add credit or choose a free model |
| Scanned PDF with no text | A message that no text was found |
| No jobs found | A suggestion to broaden the roles, locations or dates |
| Daily limit reached | A message saying when the limit resets |
| Database unavailable | Saving is turned off; search still works |

## 8. Known limitations

- Free models share one rate limit across all visitors and can be unavailable at busy times.
- One job search uses 6 to 10 Tavily searches, and there is no cap on total usage across users.
- New or small aggregators that aren't on the list can still appear with aggregators off.
- Dates are the publish dates Tavily detects, which may differ from the date a job was posted.
- Results depend on what Tavily has indexed. Some jobs may be missing or already closed.
- Fit scores and pitches are AI-generated and may be wrong, so users should check them.
- Daily counts are held in memory, so a restart resets them.

## 9. Acceptance criteria

- [ ] A new user can sign in with Google on the live app.
- [ ] A search with a free model returns ranked jobs with working links.
- [ ] A search works with only a role and a location filled in.
- [ ] LinkedIn jobs appear in their own tab.
- [ ] With aggregators off, no jobs from Indeed or the other listed sites appear.
- [ ] Each date option returns only jobs dated within that range.
- [ ] The Saved jobs count changes when a job is saved, archived or removed.
- [ ] A saved job is still there after signing out and back in, and other users can't see it.
- [ ] A sixth search on the same day is blocked.
- [ ] Connecting OpenRouter makes its full model list available.
- [ ] An assistant can connect to the hosted MCP server, sign in and see the user's saved jobs.

## 10. Possible next steps

1. Switch to another free model automatically when one is rate-limited.
2. Store daily counts in the database so restarts don't reset them.
3. Add a cap on total daily searches across all users.
4. Add a dedicated jobs API for wider coverage.
5. Save the fit notes and pitch with each job.
