"""
ConsultBae Assignment - Task 3: Mini audio collection app.

A person enters name + phone, records/uploads audio, we extract
duration, sample rate, bitrate, loudness (dBFS) and a rough noise/quality
estimate, store the file + a DB record, and list all submissions with
a play button.

Run:
    cd audio_app
    python3 app.py
Then open http://localhost:5000
"""
import os
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path

from flask import Flask, request, redirect, url_for, render_template, send_from_directory, flash

# reuse the same merged DB from Task 1 so audio submissions link to a real person
BASE = Path(__file__).resolve().parent.parent
DB_PATH = BASE / "db" / "merged.db"
UPLOAD_DIR = Path(__file__).resolve().parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_EXT = {"wav", "mp3", "webm", "ogg", "m4a"}

app = Flask(__name__)
app.secret_key = "dev-only-secret"
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB upload cap


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def norm_phone(raw):
    import re
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else digits


def find_or_create_person(conn, name, phone):
    """Link this submission to an existing person from Task 1's merge if the
    phone matches, otherwise create a lightweight new person record."""
    norm = norm_phone(phone)
    row = conn.execute(
        "SELECT person_id FROM people WHERE canonical_phone = ?", (norm,)
    ).fetchone()
    if row:
        return row["person_id"]
    cur = conn.execute(
        "INSERT INTO people (canonical_name, canonical_phone, sources) VALUES (?,?,?)",
        (name, norm, "audio_app"),
    )
    return cur.lastrowid


def analyze_audio(path):
    """Extract duration, sample rate, bitrate, loudness (dBFS) and a rough
    quality/noise estimate. Uses pydub (ffmpeg-backed) so it works across
    wav/mp3/webm/ogg/m4a without needing a different lib per format."""
    from pydub import AudioSegment
    import numpy as np

    audio = AudioSegment.from_file(path)
    duration_sec = len(audio) / 1000.0
    sample_rate = audio.frame_rate
    channels = audio.channels
    sample_width_bits = audio.sample_width * 8
    # bitrate estimate for PCM-style data: sr * bits * channels; for
    # compressed formats (mp3/webm) we fall back to file-size-based estimate
    file_size_bits = os.path.getsize(path) * 8
    bitrate_kbps = (file_size_bits / duration_sec / 1000) if duration_sec > 0 else 0

    loudness_dbfs = audio.dBFS  # pydub's RMS-based loudness, negative dBFS

    # rough noise/quality estimate: compare loudness of the quietest 10%
    # of 50ms frames (the "noise floor") against overall loudness. A small
    # gap = likely noisy/clipped recording; a big gap = clean recording.
    frame_ms = 50
    frame_loudness = []
    for i in range(0, len(audio), frame_ms):
        chunk = audio[i:i + frame_ms]
        if len(chunk) > 0 and chunk.dBFS != float("-inf"):
            frame_loudness.append(chunk.dBFS)
    if frame_loudness:
        frame_loudness.sort()
        noise_floor = frame_loudness[max(0, len(frame_loudness) // 10 - 1)]
        dynamic_range = loudness_dbfs - noise_floor
        if dynamic_range > 25:
            quality = "Good (clear signal above noise floor)"
        elif dynamic_range > 12:
            quality = "Fair (some background noise)"
        else:
            quality = "Poor (noisy / low dynamic range)"
    else:
        quality = "Unknown (silent or unreadable)"

    return {
        "duration_sec": round(duration_sec, 2),
        "sample_rate_hz": sample_rate,
        "bitrate_kbps": round(bitrate_kbps, 1),
        "loudness_dbfs": round(loudness_dbfs, 1) if loudness_dbfs != float("-inf") else None,
        "quality_estimate": quality,
    }


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/submit", methods=["POST"])
def submit():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()
    file = request.files.get("audio")

    if not name or not phone:
        flash("Name and phone are required.")
        return redirect(url_for("index"))
    if not file or file.filename == "":
        flash("Please record or upload an audio file.")
        return redirect(url_for("index"))

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "webm"
    if ext not in ALLOWED_EXT:
        ext = "webm"
    fname = f"{uuid.uuid4().hex}.{ext}"
    fpath = UPLOAD_DIR / fname
    file.save(fpath)

    try:
        props = analyze_audio(fpath)
    except Exception as e:
        flash(f"Could not analyze audio: {e}")
        fpath.unlink(missing_ok=True)
        return redirect(url_for("index"))

    conn = get_conn()
    person_id = find_or_create_person(conn, name, phone)
    conn.execute(
        """INSERT INTO audio_submissions
           (person_id, name, phone, filename, duration_sec, sample_rate_hz,
            bitrate_kbps, loudness_dbfs, quality_estimate, submitted_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (person_id, name, phone, fname, props["duration_sec"], props["sample_rate_hz"],
         props["bitrate_kbps"], props["loudness_dbfs"], props["quality_estimate"],
         datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()

    flash("Submitted! Thanks.")
    return redirect(url_for("submissions"))


@app.route("/submissions")
def submissions():
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM audio_submissions ORDER BY submitted_at DESC"
    ).fetchall()
    conn.close()
    return render_template("submissions.html", rows=rows)


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)


if __name__ == "__main__":
    if not DB_PATH.exists():
        print("merged.db not found - run db/build_db.py first (Task 1).", file=sys.stderr)
    app.run(debug=True, host="0.0.0.0", port=5000)
