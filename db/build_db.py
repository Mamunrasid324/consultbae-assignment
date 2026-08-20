"""
ConsultBae Assignment - Task 1: Merge pipeline
Ingests source1 (Naukri applicants), source2 (gig workers), source3 (CBNexus contacts)
into a single SQLite database, matching the same person across sources into one record.

Matching strategy
------------------
No single ID is common across all 3 files:
  - source1 (naukri) has email AND phone
  - source2 (gig)    has email only
  - source3 (cbnexus) has phone only

So we match on NORMALIZED EMAIL and NORMALIZED PHONE using union-find:
two raw rows become the same person if they share a normalized email
OR a normalized phone. Name is intentionally NOT used to decide identity
- it's only used for display - because the data has two different real
traps:
  1. The SAME person spelled differently ("Rohit Verma" vs "R. Verma") -
     matching on name would fail to merge them, but they share
     email+phone, so union-find on contact fields catches it correctly.
  2. Two DIFFERENT people who happen to share a name ("Deepak Nair" in
     Bengaluru vs a second "Deepak Nair" in New Delhi with a different
     email/city/skillset) - matching on name ALONE would wrongly merge
     two humans into one. Because we key off email/phone instead, they
     correctly stay separate.

Run: python3 build_db.py
"""
import csv
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
DB_PATH = BASE / "db" / "merged.db"

ISSUES = []  # collected data-quality issues for the report (task 4)


def log_issue(source, description):
    ISSUES.append({"source": source, "issue": description})


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bengaluru": "Bengaluru",
    "gurgaon": "Gurugram",
    "gurugram": "Gurugram",
    "new delhi": "Delhi",
    "delhi ncr": "Delhi",
    "delhi": "Delhi",
    "noida": "Noida",
    "pune": "Pune",
}


def norm_email(raw):
    if not raw:
        return None
    return raw.strip().lower()


def norm_phone(raw):
    """Strip everything down to the last 10 digits so +91, 0-prefix,
    dashes and spaces all collapse to the same key."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 10:
        return None
    return digits[-10:]


def norm_city(raw):
    if not raw:
        return None
    clean = raw.strip().lower()
    clean = re.sub(r"\s+", " ", clean)
    return CITY_ALIASES.get(clean, clean.title())


def norm_name(raw):
    if not raw:
        return None
    return re.sub(r"\s+", " ", raw.strip())


def parse_date(raw):
    """source1 'Applied Date' shows up in at least 4 formats:
    DD-MM-YYYY, YYYY-MM-DD, 'D Mon YYYY', MM/DD/YYYY. Normalize to ISO."""
    if not raw:
        return None
    raw = raw.strip()
    fmts = ["%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%m/%d/%Y"]
    for fmt in fmts:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    log_issue("source1", f"Unparseable Applied Date value: {raw!r}")
    return None


def parse_ctc(raw):
    """Current CTC mixes two units: some rows are raw rupees (417964),
    some are lakhs (4.2). Heuristic: anything under 100 is lakhs."""
    if not raw:
        return None
    try:
        val = float(raw)
    except ValueError:
        log_issue("source1", f"Non-numeric Current CTC value: {raw!r}")
        return None
    if val < 100:
        return round(val * 100000)
    return round(val)


def parse_rate(raw):
    """source2 rate mixes '<n>/hr' and '<n>k/month'. Normalize both to an
    estimated monthly INR figure (assume 22 working days x 8 hrs/day)."""
    if not raw:
        return None
    raw = raw.strip().lower()
    m = re.match(r"^(\d+(?:\.\d+)?)/hr$", raw)
    if m:
        return round(float(m.group(1)) * 8 * 22)
    m = re.match(r"^(\d+(?:\.\d+)?)k/month$", raw)
    if m:
        return round(float(m.group(1)) * 1000)
    log_issue("source2", f"Unrecognized rate format: {raw!r}")
    return None


def split_skills(raw):
    if not raw:
        return []
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    # normalize casing/aliases so 'REST APIs' and 'rest apis' are one tag
    out = []
    for p in parts:
        key = p.lower()
        alias = {
            "rest apis": "REST APIs",
            "sql": "SQL",
            "mysql": "MySQL",
            "mongodb": "MongoDB",
            "n8n": "n8n",
            "fastapi": "FastAPI",
            "javascript": "JavaScript",
            "web scraping": "Web Scraping",
        }.get(key)
        out.append(alias if alias else p.strip().title())
    return sorted(set(out))


# ---------------------------------------------------------------------------
# Row-level ingestion for each source (returns list of dicts)
# ---------------------------------------------------------------------------

def read_source1():
    """Naukri applicants: Full Name,Email,Phone,City,Experience (Years),
    Current CTC,Applied Date,Skills"""
    rows = []
    with open(DATA / "source1_naukri_applicants.csv", newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            rows.append({
                "source": "source1_naukri",
                "row_no": i,
                "name": norm_name(row["Full Name"]),
                "email": norm_email(row["Email"]),
                "phone": norm_phone(row["Phone"]),
                "city": norm_city(row["City"]),
                "experience_years": float(row["Experience (Years)"]) if row["Experience (Years)"] else None,
                "ctc": parse_ctc(row["Current CTC"]),
                "applied_date": parse_date(row["Applied Date"]),
                "skills": split_skills(row["Skills"]),
                "rate_monthly": None,
                "verified": None,
                "projects_completed": None,
            })
    return rows


def read_source2():
    """Gig workers: email_id,worker_name,rate,location,status,skill_tags
    Contains: a fully blank row, and one row with columns rotated out of
    order (email_id field holds the skills string instead of an email)."""
    rows = []
    with open(DATA / "source2_gig_workers.csv", newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            vals = list(row.values())
            if all((v or "").strip() == "" for v in vals):
                log_issue("source2", f"Row {i}: completely blank row, skipped.")
                continue

            email_field = (row.get("email_id") or "").strip()
            if email_field and "@" not in email_field:
                # columns are shifted/rotated for this row - realign by
                # content: find the field that actually looks like an email,
                # the field with '/hr' or 'k/month' (rate), and the
                # active/inactive/paused field (status). Everything left
                # over that isn't the name is treated as skill_tags.
                log_issue(
                    "source2",
                    f"Row {i}: columns rotated out of order (email_id field "
                    f"contained {email_field!r} instead of an email address); "
                    "realigned by content-matching each field.",
                )
                email_val = next((v for v in vals if v and "@" in v), None)
                rate_val = next((v for v in vals if v and re.match(r"^\d+(\.\d+)?(/hr|k/month)$", v.strip(), re.I)), None)
                status_val = next((v for v in vals if v and v.strip().lower() in
                                    ("active", "inactive", "paused")), None)
                remaining = [v for v in vals if v not in (email_val, rate_val, status_val)]
                # of what's left, the skill_tags field is the one with commas
                skills_val = next((v for v in remaining if v and "," in v), None)
                remaining2 = [v for v in remaining if v != skills_val]
                name_val = next((v for v in remaining2 if v), None)
                location_val = next((v for v in remaining2 if v and v != name_val), None)
                row = {
                    "email_id": email_val,
                    "worker_name": name_val,
                    "rate": rate_val,
                    "location": location_val,
                    "status": status_val,
                    "skill_tags": skills_val,
                }

            rows.append({
                "source": "source2_gig",
                "row_no": i,
                "name": norm_name(row.get("worker_name")),
                "email": norm_email(row.get("email_id")),
                "phone": None,
                "city": norm_city(row.get("location")),
                "experience_years": None,
                "ctc": None,
                "applied_date": None,
                "skills": split_skills(row.get("skill_tags")),
                "rate_monthly": parse_rate(row.get("rate")),
                "verified": None,
                "projects_completed": None,
                "gig_status": (row.get("status") or "").strip().title() or None,
            })
    return rows


def read_source3():
    """CBNexus contacts: Name,Phone Number,City,Verified,Projects Completed
    Contains the header row duplicated mid-file (a second file's header got
    pasted into the data), which must be filtered out rather than ingested
    as a fake 'Name'='Name' person."""
    rows = []
    with open(DATA / "source3_cbnexus_contacts.csv", newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            if row.get("Name", "").strip() == "Name":
                log_issue("source3", f"Row {i}: duplicated header row embedded in data, skipped.")
                continue
            verified_raw = (row.get("Verified") or "").strip().lower()
            verified = True if verified_raw in ("y", "yes") else (False if verified_raw in ("n", "no") else None)
            rows.append({
                "source": "source3_cbnexus",
                "row_no": i,
                "name": norm_name(row.get("Name")),
                "email": None,
                "phone": norm_phone(row.get("Phone Number")),
                "city": norm_city(row.get("City")),
                "experience_years": None,
                "ctc": None,
                "applied_date": None,
                "skills": [],
                "rate_monthly": None,
                "verified": verified,
                "projects_completed": int(row["Projects Completed"]) if row.get("Projects Completed") else None,
            })
    return rows


# ---------------------------------------------------------------------------
# Union-Find to merge rows into people
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def match_people(all_rows):
    n = len(all_rows)
    uf = UnionFind(n)
    email_index = {}
    phone_index = {}
    for i, r in enumerate(all_rows):
        if r["email"]:
            if r["email"] in email_index:
                uf.union(email_index[r["email"]], i)
            else:
                email_index[r["email"]] = i
        if r["phone"]:
            if r["phone"] in phone_index:
                uf.union(phone_index[r["phone"]], i)
            else:
                phone_index[r["phone"]] = i

    groups = {}
    for i in range(n):
        root = uf.find(i)
        groups.setdefault(root, []).append(all_rows[i])
    return list(groups.values())


def pick_canonical_name(rows_for_person):
    """Prefer the longest name without a period/initial (avoids picking
    'R. Verma' over 'Rohit Verma' for the same person)."""
    candidates = [r["name"] for r in rows_for_person if r.get("name")]
    if not candidates:
        return None
    full = [c for c in candidates if "." not in c.replace(".", "", 1) or not re.match(r"^[A-Z]\.\s", c)]
    full = [c for c in candidates if not re.match(r"^[A-Z]\.\s", c)]
    pool = full if full else candidates
    return max(pool, key=len)


# ---------------------------------------------------------------------------
# Build SQLite DB
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE people (
    person_id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT,
    canonical_email TEXT,
    canonical_phone TEXT,
    canonical_city TEXT,
    experience_years REAL,
    ctc_inr INTEGER,
    applied_date TEXT,
    rate_monthly_inr INTEGER,
    gig_status TEXT,
    verified INTEGER,
    projects_completed INTEGER,
    sources TEXT
);

CREATE TABLE person_skills (
    person_id INTEGER REFERENCES people(person_id),
    skill TEXT,
    PRIMARY KEY (person_id, skill)
);

CREATE TABLE source_records (
    record_id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER REFERENCES people(person_id),
    source TEXT,
    row_no INTEGER,
    raw_name TEXT,
    raw_email TEXT,
    raw_phone TEXT,
    raw_city TEXT
);

CREATE TABLE data_issues (
    issue_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT,
    issue TEXT
);

CREATE TABLE audio_submissions (
    submission_id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER REFERENCES people(person_id),
    name TEXT,
    phone TEXT,
    filename TEXT,
    duration_sec REAL,
    sample_rate_hz INTEGER,
    bitrate_kbps REAL,
    loudness_dbfs REAL,
    quality_estimate TEXT,
    submitted_at TEXT
);
"""


def build():
    DB_PATH.unlink(missing_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)

    all_rows = read_source1() + read_source2() + read_source3()
    groups = match_people(all_rows)

    for group in groups:
        name = pick_canonical_name(group)
        email = next((r["email"] for r in group if r.get("email")), None)
        phone = next((r["phone"] for r in group if r.get("phone")), None)
        city = next((r["city"] for r in group if r.get("city")), None)
        exp = next((r["experience_years"] for r in group if r.get("experience_years") is not None), None)
        ctc = next((r["ctc"] for r in group if r.get("ctc") is not None), None)
        applied = next((r["applied_date"] for r in group if r.get("applied_date")), None)
        rate = next((r["rate_monthly"] for r in group if r.get("rate_monthly") is not None), None)
        status = next((r.get("gig_status") for r in group if r.get("gig_status")), None)
        verified = next((r["verified"] for r in group if r.get("verified") is not None), None)
        projects = next((r["projects_completed"] for r in group if r.get("projects_completed") is not None), None)
        sources = sorted(set(r["source"] for r in group))
        skills = sorted(set(s for r in group for s in r.get("skills", [])))

        cur = conn.execute(
            """INSERT INTO people (canonical_name, canonical_email, canonical_phone,
               canonical_city, experience_years, ctc_inr, applied_date,
               rate_monthly_inr, gig_status, verified, projects_completed, sources)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (name, email, phone, city, exp, ctc, applied, rate, status,
             None if verified is None else int(verified), projects, ",".join(sources)),
        )
        person_id = cur.lastrowid

        for s in skills:
            conn.execute("INSERT OR IGNORE INTO person_skills VALUES (?,?)", (person_id, s))

        for r in group:
            conn.execute(
                """INSERT INTO source_records (person_id, source, row_no, raw_name,
                   raw_email, raw_phone, raw_city) VALUES (?,?,?,?,?,?,?)""",
                (person_id, r["source"], r["row_no"], r["name"], r["email"], r["phone"], r["city"]),
            )

    for issue in ISSUES:
        conn.execute("INSERT INTO data_issues (source, issue) VALUES (?,?)", (issue["source"], issue["issue"]))

    conn.commit()

    n_people = conn.execute("SELECT COUNT(*) FROM people").fetchone()[0]
    n_multi = conn.execute(
        "SELECT COUNT(*) FROM people WHERE sources LIKE '%,%'"
    ).fetchone()[0]
    print(f"Ingested {len(all_rows)} raw rows -> {n_people} unique people")
    print(f"  of which {n_multi} were matched across 2+ sources")
    print(f"Logged {len(ISSUES)} data quality issues")
    conn.close()


if __name__ == "__main__":
    build()
