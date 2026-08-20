"""Small offline smoke test for Tasks 1 and 3's audio analysis primitives."""
import sqlite3
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from db import build_db  # noqa: E402


def test_database():
    build_db.ISSUES.clear()
    build_db.build()
    conn = sqlite3.connect(ROOT / "db" / "merged.db")
    people = conn.execute("SELECT COUNT(*) FROM people").fetchone()[0]
    records = conn.execute("SELECT COUNT(*) FROM source_records").fetchone()[0]
    multi = conn.execute("SELECT COUNT(*) FROM people WHERE sources LIKE '%,%'").fetchone()[0]
    issues = conn.execute("SELECT COUNT(*) FROM data_issues").fetchone()[0]
    deepaks = conn.execute("SELECT COUNT(*) FROM people WHERE canonical_name='Deepak Nair'").fetchone()[0]
    assert people == 60, people
    assert records == 103, records
    assert multi == 25, multi
    assert issues == 3, issues
    assert deepaks == 2, deepaks
    conn.close()


def test_audio_analysis():
    # Import only after dependencies are installed in the user's venv.
    from audio_app.app import analyze_audio  # noqa: E402

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "tone.wav"
        with wave.open(str(wav_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            frames = (b"\x00\x00" * 16000)  # 1 second of silence
            w.writeframes(frames)
        props = analyze_audio(wav_path)
        assert 0.99 <= props["duration_sec"] <= 1.01, props
        assert props["sample_rate_hz"] == 16000, props
        assert props["loudness_dbfs"] is None, props


if __name__ == "__main__":
    test_database()
    test_audio_analysis()
    print("Smoke tests passed.")
