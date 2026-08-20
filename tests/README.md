# Smoke test

After installing `requirements.txt`, run from the repo root:

```bash
python3 tests/smoke_test.py
```

It rebuilds the SQLite database and checks the expected merge counts, the two
same-name Deepak Nair records, the three row-level logged issues, and the audio
metadata extraction path on a generated WAV file.
