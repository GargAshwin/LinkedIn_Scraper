"""LinkedIn entry-level tech job collector (Playwright + Firefox).

Setup:  pip install playwright python-dotenv && playwright install firefox
Run:    python scraper.py
Note:   LinkedIn's terms prohibit automated access; your account could be restricted.
Keep session.json private (add it to .gitignore).
"""
import csv
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
import os
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

# ---------- settings ----------
SEARCHES = ["internship", "internship_us", "new_grad", "new_grad_us", "entry_level", "entry_level_us", "software", "IT", "data"]  # names from KEYWORD_GROUPS to run
MAX_PAGES = 4             # per search; stops sooner at the last page
LOCATION = "Virginia, United States"
BREAK_MINUTES = 5        # pause between sections; 0 turns it off
SESSION = "session.json"
CSV_PATH = "last_run.csv"

# Matched to LinkedIn's "search-results" page layout.
CARD = 'div[role="button"][componentkey^="job-card-component-ref-"]'
DESCRIPTION = '[data-sdui-screen$="SemanticJobDetails"] [data-testid="expandable-text-box"]'
DETAILS = '[data-sdui-screen$="SemanticJobDetails"]'
PAGE_LIST = '[data-testid="pagination-controls-list"]'
VIRGINIA_GEO_ID = "101630962"
US_GEO_ID = "103644278"

KEYWORD_GROUPS = {
    "internship": ["internship"],
    "internship_us": ["internship"],   # same search, nationwide
    "new_grad": ["new grad"],
    "new_grad_us": ["new grad"],
    "entry_level": ["jobs"],           # any job, with the Entry level filter
    "entry_level_us": ["jobs"],
    "software": ["software engineer", "software developer", "web developer", "full stack developer",
                 "mobile developer", "QA engineer", "DevOps engineer", "cloud engineer"],
    "IT": ["IT support", "help desk", "IT technician", "desktop support", "systems administrator",
           "network engineer", "cybersecurity analyst", "systems analyst"],
    "data": ["data analyst", "data scientist", "data engineer", "business intelligence analyst",
             "database administrator", "machine learning engineer", "AI engineer"],
}

# ---------- filters ----------
SENIOR = re.compile(r"\b(senior|sr|staff|principal|lead|manager|director|II|III|IV)\b", re.I)

TECH_TERMS = """python, java, javascript, typescript, c, c++, c#, .net, asp.net, golang, rust, php, ruby, swift, kotlin, scala, matlab, rstudio, perl, bash, powershell, vba, sql, html, css, assembly language, cobol,
react, angular, vue, node.js, next.js, express.js, django, flask, spring boot, rails, laravel, jquery, rest api, restful, graphql, microservices, ios, android, flutter, react native, wordpress, api,
database, mysql, postgresql, mongodb, oracle, sql server, nosql, redis, snowflake, databricks, bigquery, redshift, etl, data pipeline, data warehouse, data analysis, data analytics, data science, data engineering, data visualization, tableau, power bi, looker, pandas, numpy, spark, hadoop, kafka, airflow, machine learning, deep learning, artificial intelligence, llm, nlp, computer vision, tensorflow, pytorch,
aws, azure, gcp, google cloud, cloud computing, docker, kubernetes, terraform, ansible, jenkins, ci/cd, devops, git, github, gitlab, linux, unix, serverless, virtualization, vmware,
information technology, help desk, service desk, desktop support, technical support, troubleshooting, active directory, windows server, macos, office 365, microsoft 365, intune, servicenow, jira, ticketing system, hardware, software,
networking, tcp/ip, dns, dhcp, vpn, lan, wan, router, firewall, cisco, ccna, comptia, cybersecurity, information security, network security, siem, splunk, vulnerability, penetration testing, encryption, incident response,
programming, coding, software development, debugging, unit testing, test automation, selenium, quality assurance, sdlc, agile, scrum, object-oriented, data structures, algorithms, computer science, embedded systems, firmware,
salesforce, sap, workday, dynamics 365, sharepoint, power automate, power apps"""
TECH_TERMS = [t.strip() for t in TECH_TERMS.replace("\n", " ").split(",")]
TECH = re.compile(r"(?<![\w+#])(" + "|".join(map(re.escape, sorted(TECH_TERMS, key=len, reverse=True)))
                  + r")(?:s|es)?(?![\w+#])", re.I)
WEAK = {t.strip() for t in """agile, scrum, jira, software, hardware, programming, coding, swift, c, rust,
ruby, spark, airflow, oracle, rails, spring boot, react, express.js, looker, workday, sap, salesforce,
sharepoint, dynamics 365, office 365, microsoft 365, networking, lan, wan, vulnerability, encryption,
incident response, quality assurance, troubleshooting, technical support, ticketing system,
information technology, data analysis, data analytics, database, artificial intelligence, macos, ios,
android, wordpress""".replace("\n", " ").split(",")}

WORDS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
NUM = r"(\d{1,2}|" + "|".join(WORDS) + r")"
YEARS = re.compile(rf"\b{NUM}\s*(?:\(\d+\)\s*)?(\+)?\s*(?:(?:-|–|to)\s*{NUM}\s*\+?\s*)?(?:years?|yrs?)\b", re.I)
HISTORY = re.compile(r"\b(we have|we've|we bring|our company|our firm|our team has|for over|for more than|in business|founded|serving|history)\b", re.I)
OPTIONAL = re.compile(r"preferred|nice to have|a plus|desired", re.I)
CLEARANCE = re.compile(r"security clearance|secret clearance|top[- ]secret|ts/sci|polygraph|active clearance|"
                       r"clearance (?:is )?required|(?:obtain|maintain|hold|possess)[^.\n]{0,40}\bclearance", re.I)
NO_CLEARANCE = re.compile(r"\bno (?:security )?clearance|clearance (?:is )?not (?:required|needed)", re.I)


# Being able to get a clearance is fine; needing one already is not.
OBTAIN = re.compile(r"\b(?:obtain\w*|get|receive)(?:\s+and\s+(?:maintain|hold|keep))?[^.;,\n]{0,60}?(?:clearance|ts/sci|polygraph)", re.I)
ELIGIBLE = re.compile(r"\b(?:obtain\w*|eligib\w+)\b", re.I)
HOLDS = re.compile(r"\b(?:active|current|existing)\b[^.;\n]{0,40}(?:clearance|secret|ts/sci|polygraph)|"
                   r"clearance[^.;\n]{0,20}\b(?:active|current)\b|\bcurrently (?:hold|possess|have)|"
                   r"\b(?:must|required to) (?:have|hold|possess)\b(?!\s+(?:the |an )?(?:ability|eligibility))", re.I)


def needs_clearance(part):
    if not CLEARANCE.search(part) or NO_CLEARANCE.search(part) or OPTIONAL.search(part):
        return False
    if HOLDS.search(OBTAIN.sub("", part)):
        return True
    return not ELIGIBLE.search(part)  # e.g. "Secret clearance required"


# "Degree OR 4+ years": a degree may be enough, so these are reviewed rather than skipped.
DEGREE = re.compile(r"\b(degree|bachelor|master)", re.I)
EITHER = re.compile(rf"\bor\b\s*,?\s*(?:(?:at least|a minimum of|minimum of)\s+)?{NUM}\s*\+?\s*(?:or more\s+)?(?:years?|yrs?)\b|"
                    r"\b(?:in lieu of|instead of|substitute for)\b[^.;]{0,30}\bdegree", re.I)


def skip_reason(description):
    """Return (reason, evidence sentence), or (None, "")."""
    either = ""
    for part in re.split(r"\n|(?<=[.;!?])\s", description):
        evidence = part.strip()[:200]
        if needs_clearance(part):
            return "clearance", evidence
        if OPTIONAL.search(part):
            continue
        if HISTORY.search(part) and not re.search(r"requir|minimum|you", part, re.I):
            continue
        if DEGREE.search(part) and EITHER.search(part):
            either = evidence
            continue
        for m in YEARS.finditer(part):
            years = int(WORDS.get(m.group(1).lower(), m.group(1)))
            if 2 < years <= 15 and (m.group(2) or re.search(r"experience|minimum|requir", part, re.I)):
                return f"{years}+ years experience", evidence
    return None, either


def classify(description):
    terms = {m.lower() for m in TECH.findall(description)}
    if re.search(r"\bIT\b", description):
        terms.add("IT")
    reason, evidence = skip_reason(description)
    if not reason and not terms:
        reason = "nothing technical"
    status = "skipped" if reason else "match" if not evidence and len(terms - WEAK) >= 2 else "review"
    return {"status": status, "skip_reason": reason or "", "evidence": evidence,
            "tech_terms": ", ".join(sorted(terms))}


# ---------- CSV ----------
FIELDS = ["status", "skip_reason", "evidence", "tech_terms", "category", "title",
          "company", "job_link", "apply_type", "apply_link", "job_id", "date_found"]
counts = Counter()


def archive_old_csv():
    """Move aside a CSV made with different columns, so rows don't get misaligned."""
    path = Path(CSV_PATH)
    if not path.exists():
        return
    with open(path, newline="", encoding="utf-8-sig") as f:
        header = next(csv.reader(f), [])
    if header != FIELDS:
        backup = path.with_name(f"jobs_old_{datetime.now():%Y%m%d_%H%M%S}.csv")
        path.rename(backup)
        print(f"Columns changed, so the old file was renamed to {backup.name}")


def load_seen():
    """Jobs already handled. "couldn't load" rows are retried."""
    if not Path(CSV_PATH).exists():
        return set()
    with open(CSV_PATH, newline="", encoding="utf-8-sig") as f:
        return {r["job_id"] for r in csv.DictReader(f) if r["status"] != "couldn't load"}


def write_row(row):
    new_file = not Path(CSV_PATH).exists()
    row["date_found"] = date.today().isoformat()
    # Stop spreadsheet apps from treating scraped text as a formula.
    safe = {k: "'" + v if v.startswith(("=", "+", "-", "@")) else v for k, v in row.items()}
    with open(CSV_PATH, "a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerow(safe)
    counts[row["status"]] += 1


def sort_csv():
    """Rows with no skip reason go first: match, review, then couldn't load."""
    if not Path(CSV_PATH).exists():
        return
    with open(CSV_PATH, newline="", encoding="utf-8-sig") as f:
        rows = list({r["job_id"] or i: r for i, r in enumerate(csv.DictReader(f))}.values())  # newest row per job
    order = {"match": 0, "review": 1, "couldn't load": 2}
    rows.sort(key=lambda r: (bool(r["skip_reason"]), order.get(r["status"], 3)))
    temp = Path(CSV_PATH + ".tmp")  # replace in one step so a crash can't lose the file
    with open(temp, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(CSV_PATH)


# ---------- browser ----------
def search_url(group, start):
    plain = group.startswith(("internship", "new_grad", "entry_level"))  # searched exactly as typed
    nationwide = group.endswith("_us")
    titles = KEYWORD_GROUPS[group]
    params = {"keywords": titles[0] if plain else " OR ".join(f'"{t}"' for t in titles),
              "location": "United States" if nationwide else LOCATION,
              "geoId": US_GEO_ID if nationwide else VIRGINIA_GEO_ID,
              "f_TPR": "r86400", "start": start}
    if not group.startswith(("internship", "new_grad")):
        params["f_E"] = "2"  # entry level
    return "https://www.linkedin.com/jobs/search/?" + urlencode(params)


def stop_if_warned(page):
    blocked = any(s in page.url for s in ("checkpoint", "authwall", "/login", "challenge"))
    warning = page.get_by_text(re.compile(r"security verification|unusual activity|account.{0,20}restricted", re.I))
    # Job descriptions can contain these words, so only check text when no job list is showing.
    if blocked or (page.locator(CARD).count() == 0 and warning.count()):
        raise SystemExit("Stopped: LinkedIn showed a login, verification or warning page.")


def card_text(card, index):
    """Card paragraphs: 0 = title, 1 = company."""
    paragraphs = card.locator("p")
    if paragraphs.count() <= index:
        return ""
    paragraph = paragraphs.nth(index)
    visible = paragraph.locator('span[aria-hidden="true"]')  # skips "(Verified job)" text
    target = visible.first if visible.count() else paragraph
    return target.inner_text(timeout=5000).strip()


def posting_info(page, job_link):
    """Whether it's a repost, and where to apply."""
    details = page.locator(DETAILS).first
    posted = details.locator("p").filter(has_text=re.compile(r"\bago\b"))
    reposted = bool(posted.count()) and "reposted" in posted.first.inner_text().lower()
    if details.locator('[aria-label^="Easy Apply"]').count():
        return reposted, {"apply_type": "Easy Apply", "apply_link": job_link}
    external = details.locator('a[aria-label^="Apply"], a:text-is("Apply")')
    link = external.first.get_attribute("href") if external.count() else None
    if link and link.startswith("http"):
        return reposted, {"apply_type": "company site", "apply_link": link}
    return reposted, {"apply_type": "unknown", "apply_link": job_link}


def apply_entry_level(page):
    """LinkedIn drops f_E from the address, so set the filter on the page."""
    selected = page.get_by_text(re.compile(r"^entry[- ]level$", re.I)).locator("visible=true")
    if selected.count():  # already on, so clicking again could switch it off
        print("Entry level is already selected.")
        return
    try:
        print("Setting the Entry level filter (the results will refresh)...")
        page.get_by_text("Experience level", exact=True).first.click(timeout=10000)
        page.get_by_text(re.compile(r"^entry[- ]level$", re.I)).first.click(timeout=10000)
        page.get_by_text(re.compile(r"^show (results|\d)", re.I)).first.click(timeout=10000)
        page.wait_for_timeout(5000)
    except Exception:
        # Don't stall an unattended run: carry on unfiltered and save the page for fixing.
        print("WARNING: couldn't set Entry level, so this search is unfiltered.")
        Path("debug_filter.html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path="debug_filter.png")
        page.keyboard.press("Escape")  # close the filter menu if it's open


def process_card(page, card, group, seen):
    # Read the ID first, so that any later failure still records a link.
    try:
        job_id = card.get_attribute("componentkey", timeout=5000).rsplit("-", 1)[-1]
    except Exception as error:
        stop_if_warned(page)
        print(f"Skipped a card with no readable ID: {type(error).__name__}")
        return
    if job_id in seen:
        return
    seen.add(job_id)
    job = {"category": group, "job_id": job_id,
           "job_link": f"https://www.linkedin.com/jobs/view/{job_id}/"}
    job["apply_link"] = job["job_link"]
    try:
        # Scroll in the page itself: Playwright's own scroll waits for the card to hold still,
        # which can time out.
        card.evaluate("e => e.scrollIntoView({block: 'center'})", timeout=10000)
        page.wait_for_timeout(1000)
        job.update(title=card_text(card, 0), company=card_text(card, 1))
        if not group.startswith("internship") and SENIOR.search(job["title"]):
            write_row({**job, "status": "skipped", "skip_reason": "senior title"})
            return
        card.locator("p").first.evaluate("e => e.click()", timeout=10000)
        page.wait_for_url(f"**currentJobId={job_id}**", timeout=10000)
        # Wait for this job's panel, so the previous description isn't read by mistake.
        page.locator(f'[componentkey^="JobDetails"][componentkey$="_{job_id}"]').first.wait_for(
            state="attached", timeout=10000)
        page.wait_for_timeout(2000)
        description = page.locator(DESCRIPTION).first.inner_text(timeout=10000).strip()
        if len(description) < 100:
            raise ValueError("description did not load")
        reposted, apply_info = posting_info(page, job["job_link"])
        result = {**job, **apply_info, **classify(description)}
        if reposted:
            result.update(status="reposted", skip_reason="reposted", evidence="")
        write_row(result)
    except Exception as error:
        stop_if_warned(page)
        print(f"Couldn't load {job.get('job_link', page.url)}: {error}")
        write_row({**job, "status": "couldn't load"})
    stop_if_warned(page)


def scrape_group(page, group, titles, seen, pages):
    page.goto(search_url(group, 0), timeout=60000)
    page.wait_for_timeout(5000)
    stop_if_warned(page)
    if not group.startswith(("internship", "new_grad")):
        apply_entry_level(page)
    if not group.endswith("_us") and not page.get_by_text(re.compile("Virginia")).count():
        print(f"WARNING: skipped the {group} search, because the page didn't show Virginia.")
        return
    for page_num in range(pages):
        stop_if_warned(page)
        cards = page.locator(CARD)
        if cards.count() == 0:
            print(f"No job cards: {group}, page {page_num + 1}.")
            Path("debug_page.html").write_text(page.content(), encoding="utf-8")
            page.screenshot(path="debug_page.png")
            print(f"Saved debug_page.html and debug_page.png. Page address: {page.url}")
            return
        print(f"{group}: page {page_num + 1} of up to {pages}")
        i = 0
        while i < cards.count():  # rechecked, so newly loaded cards are included
            process_card(page, cards.nth(i), group, seen)
            i += 1
        if page_num + 1 < pages:
            number = page_button(page, page_num + 2)
            if not number.count():
                print(f"No page {page_num + 2} button, so this was the last page.")
                return
            number.evaluate("e => e.click()")
            page.wait_for_timeout(5000)


def page_button(page, number):
    return page.locator(PAGE_LIST).get_by_text(str(number), exact=True).first


def section(group):
    return "tech" if group in ("software", "IT", "data") else re.sub("_us$", "", group)


def take_break(page, next_group):
    resume = datetime.now() + timedelta(minutes=BREAK_MINUTES)
    print(f"Break until {resume:%H:%M}, then {section(next_group)}")
    page.wait_for_timeout(BREAK_MINUTES * 60_000)
    print(f"Break over, starting {section(next_group)}")


def main():
    from playwright.sync_api import sync_playwright

    archive_old_csv()
    seen = load_seen()
    try:
        with sync_playwright() as p:
            browser = p.firefox.launch(headless=False, slow_mo=250)
            saved = SESSION if Path(SESSION).exists() else None
            context = browser.new_context(storage_state=saved)
            page = context.new_page()
            if not saved:
                log_in(page)
                context.storage_state(path=SESSION)
            searches = sys.argv[1:] or SEARCHES  # e.g. python scraper.py internship
            for number, group in enumerate(searches):
                if number and BREAK_MINUTES and section(group) != section(searches[number - 1]):
                    take_break(page, group)
                scrape_group(page, group, KEYWORD_GROUPS[group], seen, MAX_PAGES)
            browser.close()
    finally:
        sort_csv()
        print("Summary:", dict(counts) or "no new jobs written")


if __name__ == "__main__":
    main()