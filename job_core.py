"""Job search and saved jobs, shared by the Streamlit app and the MCP server."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from sqlalchemy import create_engine, text

STATUSES = ["Saved", "Applied", "In progress", "Interview", "Hired", "Not hired"]
# Sites that repost jobs. Left out when the user turns aggregators off.
AGGREGATORS = """
    9am.works adzuna.ca adzuna.co.uk adzuna.com applyre.com bayt.com bebee.com
    beforeborders.com builtin.com careerbuilder.com careerjet.com careersincreative.com
    cv-library.co.uk dice.com echojobs.io eluta.ca facebook.com flexjobs.com foundit.in
    glassdoor.ca glassdoor.co.in glassdoor.co.uk glassdoor.com grabjobs.co haystackapp.io
    himalayas.app indeed.com instagram.com jobgether.com jobicy.com jobilize.com
    jobillico.com jobleads.com jobrapido.com jobright.ai jobstreet.com jooble.org jora.com
    learn4good.com lensa.com mediabistro.com monster.ca monster.co.uk monster.com naukri.com
    nodesk.co realanalystjobs.com recruit.net reed.co.uk remjobs.works remote.co
    remotenex.us remoteok.com remoterocketship.com remotive.com seek.com.au shecodes.io
    shine.com simplyhired.com snagajob.com talent.com tealhq.com theantijobboard.com
    theladders.com themuse.com totaljobs.com trabajo.org wellfound.com weworkremotely.com
    wfh.team whatjobs.com workingnomads.com workopolis.com ziprecruiter.com
""".split()
# Hiring systems where employers post directly. Preferred when aggregators are off.
EMPLOYER_SITES = """
    ashbyhq.com bamboohr.com breezy.hr greenhouse.io icims.com jobvite.com lever.co
    myworkdayjobs.com oraclecloud.com recruitee.com rippling.com smartrecruiters.com
    successfactors.com taleo.net teamtailor.com ultipro.com workable.com
""".split()


# ---------- Saved jobs ----------
def connect(url, **options):
    """Opens the database and creates the table."""
    url = re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)
    # Connection poolers, such as Supabase's, don't support prepared statements.
    connect_args = {"prepare_threshold": None} if url.startswith("postgresql") else {}
    engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args, **options)
    postgres = engine.dialect.name == "postgresql"
    job_id = "BIGINT GENERATED ALWAYS AS IDENTITY" if postgres else "INTEGER"
    statuses = ", ".join(f"'{s}'" for s in STATUSES)
    with engine.begin() as db:
        # user_id is the Google account ID, as sign-in doesn't go through the database.
        db.execute(text(f"""CREATE TABLE IF NOT EXISTS job_tracker (
            id {job_id} PRIMARY KEY,
            user_id TEXT NOT NULL,
            job_title TEXT NOT NULL,
            company TEXT,
            job_source TEXT NOT NULL,
            job_link TEXT NOT NULL,
            saved_date DATE NOT NULL DEFAULT CURRENT_DATE,
            status TEXT NOT NULL DEFAULT 'Saved' CHECK (status IN ({statuses})),
            applied BOOLEAN GENERATED ALWAYS AS (status <> 'Saved') STORED,
            archived BOOLEAN NOT NULL DEFAULT FALSE,
            UNIQUE (user_id, job_link))"""))
        if postgres:
            # With no policies, this blocks Supabase's public API. The app connects as
            # the table's owner, so it still has access and must filter by user_id.
            db.execute(text("ALTER TABLE job_tracker ENABLE ROW LEVEL SECURITY"))
    return engine


def load_saved(engine, user_id):
    """Returns {url: job}, newest first."""
    with engine.connect() as db:
        rows = db.execute(text("SELECT * FROM job_tracker WHERE user_id = :user "
                               "ORDER BY id DESC"), {"user": user_id})
        return {row.job_link: {"title": row.job_title, "company": row.company,
                               "saved_date": str(row.saved_date), "status": row.status,
                               "archived": bool(row.archived)} for row in rows}


def change(engine, sql, **values):
    """Returns the number of jobs changed."""
    with engine.begin() as db:
        return db.execute(text(sql), values).rowcount


def save_job(engine, user_id, url, title, company=None):
    title = clean_title(title)
    # LinkedIn titles look like "Data Analyst at Acme — Toronto" or
    # "Acme hiring Data Analyst in Toronto".
    if is_linkedin(url) and not company:
        if match := re.match(r"(.+) at (.+?) — (.+)", title):
            role, company, place = match.groups()
            title = f"{role} — {place}"
        elif match := re.match(r"(.+?) hiring (.+)", title):
            company, title = match.groups()
    return change(engine, "INSERT INTO job_tracker (user_id, job_title, company, job_source, "
                  "job_link) VALUES (:user, :title, :company, :source, :url) "
                  "ON CONFLICT DO NOTHING", user=user_id, title=title, company=company,
                  source=site_name(url), url=url)


def set_status(engine, user_id, url, status):
    return change(engine, "UPDATE job_tracker SET status = :status "
                  "WHERE user_id = :user AND job_link = :url",
                  user=user_id, url=url, status=status)


def set_archived(engine, user_id, url, archived):
    return change(engine, "UPDATE job_tracker SET archived = :archived "
                  "WHERE user_id = :user AND job_link = :url",
                  user=user_id, url=url, archived=archived)


def remove_job(engine, user_id, url):
    return change(engine, "DELETE FROM job_tracker WHERE user_id = :user AND job_link = :url",
                  user=user_id, url=url)


# ---------- Job search ----------
def find_jobs(tavily, queries, dates, aggregators=True):
    """Searches LinkedIn's public job pages and the wider web. Returns {url: title, content}.

    dates holds Tavily's date options. Pages without a known date are left out."""
    def search(task):
        query, site = task
        try:
            return tavily.search(query[:350], max_results=5,
                                 filter_by_published_date=True, **dates, **site)["results"]
        except Exception as e:
            return e

    web = {"exclude_domains": ["linkedin.com"]}
    if not aggregators:
        web = {"exclude_domains": ["linkedin.com", *AGGREGATORS],
               "include_domains": EMPLOYER_SITES, "include_domains_mode": "prefer"}
    sites = ({"include_domains": ["linkedin.com"]}, web)
    with ThreadPoolExecutor(5) as pool:
        batches = list(pool.map(search, [(q, site) for q in queries for site in sites]))

    jobs = {}
    for item in (i for batch in batches if isinstance(batch, list) for i in batch):
        url = item["url"]
        if is_linkedin(url):
            if "/jobs/view/" not in url:
                continue  # Skip profiles, posts and search pages.
            url = url.split("?")[0]
        jobs[url] = {"title": item["title"], "content": item["content"]}
    errors = [b for b in batches if isinstance(b, Exception)]
    if errors and not jobs:
        raise errors[0]
    return jobs


def is_linkedin(url):
    host = urlparse(url).hostname or ""
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def site_name(url):
    return "LinkedIn" if is_linkedin(url) else (urlparse(url).hostname or "site")


def clean_title(title):
    return re.sub(r"\s*\|\s*LinkedIn.*$", "", title)
