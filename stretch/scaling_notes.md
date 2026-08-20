# Task 5 (Stretch): Launching the audio app to 5,000 gig workers in a weekend

## What breaks first
1. **SQLite write-locking.** SQLite allows only one writer at a time. At any
   real concurrency (dozens of simultaneous submissions, let alone thousands
   over a weekend), writers will start queueing or timing out on
   `INSERT INTO audio_submissions`. This is the first thing to fail, likely
   within the first hour of real traffic.
2. **Local disk storage for audio files.** Uploads currently save to
   `audio_app/uploads/` on the app server's disk. A single server's disk
   fills up fast at scale, and if the app is redeployed or crashes, files on
   ephemeral storage (e.g. a free-tier Render/Railway instance) are lost.
3. **Synchronous audio analysis (pydub/ffmpeg) on the request thread.**
   Extracting duration/bitrate/loudness runs inline during the upload
   request. Under load this blocks the single Flask dev server, causing
   timeouts and dropped submissions rather than a graceful queue.
4. **No dedupe/rate limiting on submissions.** Nothing stops the same
   worker from double-submitting (flaky mobile network → retry → duplicate
   row), or a bad actor from spamming the endpoint.
5. **No malformed/oversized file handling.** A corrupted upload or a
   200MB "audio" file would either crash `analyze_audio()` or exhaust
   server memory/disk; there's currently just a broad try/except that
   deletes the file and shows a generic error.

## What I'd change before launch
- **Database:** move from SQLite to Postgres (managed, e.g. Supabase/RDS)
  to handle concurrent writes safely.
- **Storage:** upload audio directly to object storage (S3 / Cloudflare R2)
  rather than local disk — presigned upload URLs from the browser would
  also take the file transfer off the app server entirely.
- **Processing:** move audio analysis off the request path into a queue
  (e.g. a lightweight job queue backed by Redis, or even a simple
  "submitted" → background worker → "processed" status flag) so uploads
  return instantly and analysis happens asynchronously.
- **Dedup:** use the same phone-normalization + person-matching logic from
  Task 1 to flag "this phone already submitted in the last N minutes" and
  either block or soft-warn.
- **Validation:** enforce a max file size and duration server-side before
  running ffmpeg on it, and validate MIME/extension against an allowlist.
- **Scaling the app itself:** run multiple stateless app instances behind a
  load balancer (nothing in the current app holds server-side session
  state beyond flash messages, so this is a small change) — Render/Railway
  can autoscale horizontally if the app is stateless.

## Storage & cost, rough numbers
5,000 workers × 1 recording × ~30 seconds × ~128kbps ≈ 5,000 × ~0.5MB
≈ 2.5GB of audio for the weekend. Trivial for object storage cost-wise;
the real cost driver at this scale is compute for audio analysis, not
storage. If submissions spike (retries, multiple takes), budget for 3-5x
that raw estimate.

## Duplicates
Expect real double-submissions from flaky networks (mobile users retrying
uploads) — not fraud, just UX. Handle with a client-side "already
submitted, thank you" state after first success, plus a short server-side
window where a repeat phone number gets flagged rather than silently
stored twice.

## Failures
Assume some fraction of uploads will fail mid-transfer on 5,000 varied
devices/networks. The upload flow should be resumable or at minimum give a
clear retry path, and failed/partial uploads should never get silently
counted as "submitted" in whatever tracks completion for the weekend.
