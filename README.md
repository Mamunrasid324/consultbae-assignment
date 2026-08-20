# ConsultBae Engineering Assignment

A multi-part data processing and automation suite featuring data ingestion with deduplication, an n8n webhook workflow for applicant processing, a Flask audio analysis web application, and architecture scaling documentation.

---

## 🛠️ System Architecture & Workflow Summary

1. **Task 1: Data Merging & Pipeline**
   - Ingests raw data from three CSV sources into `merged.db`.
   - Uses Union-Find algorithm over normalized `email` and `phone` fields (ignoring name variations) to merge duplicate applicant profiles.
   - Run verification tests:
     ```powershell
     python tests/smoke_test.py
     ```

2. **Task 2: n8n Duplicate Check & Webhook Workflow**
   - Real-time n8n workflow listening for incoming applicants at `/webhook-test/new-applicant`.
   - Communicates with a custom Python HTTP listener (`db_api.py` on port 5000) to query `merged.db` for duplicate phone/email matches and route execution accordingly.
   - Run the HTTP listener backend:
     ```powershell
     python db_api.py
     ```

3. **Task 3: Audio Web Application**
   - Flask web application for uploading and recording audio submissions.
   - Extracts metadata (duration, sample rate, bitrate, loudness in dBFS) using `pydub`/`ffmpeg` and logs submissions directly to `merged.db`.
   - Launch the application on port 5001:
     ```powershell
     python -m flask --app audio_app/app.py run --port 5001
     ```

4. **Task 4: Data Quality Report**
   - Documents 13 distinct data quality issues identified across raw files and 3 system limitations.
   - See: `reports/data_issues_report.md`

5. **Task 5: System Scaling Notes**
   - Outlines architecture upgrades required to support 5,000+ simultaneous worker submissions (PostgreSQL, S3 direct uploads, Redis queues, stateless horizontal scaling).
   - See: `stretch/scaling_notes.md`

---

## 🚀 Setup & Execution Guide

### Environment Setup
```powershell
# Activate virtual environment
.\venv\Scripts\Activate.ps1

# Install dependencies (if not already installed)
pip install -r requirements.txt

## STUCK LOG

### Issue: Missing n8n SQLite Community Node
- **Problem:** The local n8n setup lacked native SQLite nodes, preventing direct SQL queries and database updates from the workflow UI.
- **Root Cause:** Environment restrictions and missing n8n community node plugins.
- **Solution:** Designed and built a lightweight Python HTTP API server (db_api.py) running on http://127.0.0.1:5000 exposing two POST endpoints:
  - POST /query: Receives applicant details from n8n and checks merged.db for existing records.
  - POST /insert: Inserts new applicant records into merged.db when no match is found.
- **Outcome:** Substituted native SQLite canvas nodes with standard n8n **HTTP Request** nodes calling http://127.0.0.1:5000/query and http://127.0.0.1:5000/insert, enabling full end-to-end workflow execution without canvas errors.
