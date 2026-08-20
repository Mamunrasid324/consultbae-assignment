# Data Issues Report

All issues below were found by inspecting the 3 source files and are handled in
`db/build_db.py`. Issues marked **(logged)** are also written to the `data_issues`
table at pipeline run time so they're queryable, not just documented here.

## 1. No shared ID across all 3 files
`source1` has email + phone, `source2` has email only, `source3` has phone only.
There is no single column common to all three. **Fix:** matched people using
union-find over normalized email OR normalized phone — two rows become one
person if they share either key, not name (see #7 for why).

## 2. Inconsistent phone number formats
Same number appears as `9000000268`, `+919000000268`, `919000000268`,
`09000000268`, `+91-9000000131`. **Fix:** strip all non-digits and keep the
last 10 digits as the matching key.

## 3. Inconsistent city names / casing / whitespace
`Bangalore` vs `Bengaluru`, `Gurgaon` vs `Gurugram`, `Delhi` vs `New Delhi` vs
`Delhi NCR`, plus case variance (`NOIDA`/`Noida`/`noida`) and trailing spaces
(`"Noida "`). **Fix:** lowercase, trim, collapse whitespace, then map known
aliases to one canonical city name.

## 4. Inconsistent date formats (`Applied Date`, source1)
Four different formats appear in the same column: `24-07-2026` (DD-MM-YYYY),
`2026-08-08` (ISO), `7 Jul 2026` (D Mon YYYY), `07/13/2026` (MM/DD/YYYY).
**Fix:** try each known format in turn; log **(logged)** anything that still
fails to parse.

## 5. Mixed units in `Current CTC` (source1)
Some values are plain rupees (`417964`), others are lakhs (`4.2`, `8.3`,
`11.2`). A CTC of "4.2" is not ₹4.20 — it's ₹4.2 lakh. **Fix:** heuristic —
any value under 100 is treated as lakhs and multiplied by 100,000. This is a
heuristic, not a certainty, and is called out as a limitation in the README.

## 6. Mixed units in `rate` (source2)
Values are either `<n>/hr` or `<n>k/month`, not directly comparable.
**Fix:** normalized both to an estimated monthly INR figure
(hourly × 8 hrs × 22 days; `k/month` × 1000) so rates can be compared/ranked.

## 7. Same person, different name spelling — AND — different people, same name
- **Rohit Verma / R. Verma** (source1): two rows, same email + phone,
  name written two different ways. Matching on name would have missed this;
  matching on email/phone caught it and merged them into one person.
- **Two "Deepak Nair"s** (source1+source3 vs. source2 only): same first+last
  name, but different email, no shared phone, different city, different
  skill set. These are two different humans who happen to share a name.
  Matching on name alone would have **wrongly merged** them; keying off
  contact fields correctly keeps them as two separate people.
This pair is the clearest planted trap in the dataset and is the reason the
pipeline deliberately never uses name as a matching key, only for display.

## 8. Duplicate submission via a second email alias
"Nikhil Chopra" appears twice in source1 with the same phone/city/skills but
two different emails (`nikhil.chopra70@example.com` and
`alt.nikhil.chopra70@example.com`). Phone-based matching correctly merges
these into one person.

## 9. Completely blank row (source2, row 12) **(logged)**
An empty CSV line with no values in any column. Skipped rather than ingested
as a fake person.

## 10. Column-shifted / rotated row (source2, row 20) **(logged)**
One row has its fields rotated out of the header's order — the `email_id`
column holds `"react, javascript, mysql"` (a skills string) instead of an
email, and the real email/rate/status/skills are scattered across the wrong
columns. **Fix:** detect rows where `email_id` doesn't contain `@`, then
re-align by content (find the field that looks like an email, the field
matching `\d+/hr` or `\d+k/month` for rate, the field matching
active/inactive/paused for status, and treat the remaining comma-containing
field as skills). This row turned out to be a duplicate submission for
Isha Chopra, who already appears earlier in the same file.

## 11. Header row duplicated mid-file (source3, row 16) **(logged)**
The literal header line `Name,Phone Number,City,Verified,Projects Completed`
reappears as a data row partway through the file (looks like two exports got
concatenated without stripping the second header). **Fix:** skip any row
where `Name == "Name"` rather than ingesting a fake contact.

## 12. Inconsistent boolean encodings
`Verified` (source3) uses `Y`/`N`/`Yes`/`No`/`yes`/`No` inconsistently;
`status` (source2) uses `Active`/`ACTIVE`/`active`/`Inactive`/`paused` with
inconsistent casing. **Fix:** normalize to lowercase before comparing;
`Verified` maps to a proper boolean, `status`/`gig_status` is title-cased.

## 13. Inconsistent skill tag casing/naming (source1 `Skills` vs source2
`skill_tags`)
Same skill written as `REST APIs` vs `rest apis`, `n8n` vs `N8N`-style
variants, etc. across the two files. **Fix:** normalize casing/spacing and
apply an alias map for the known tools so the same skill collapses to one
canonical tag when merged into `person_skills`.

## Known limitations (not "fixed", flagged honestly)
- The CTC lakhs-vs-rupees heuristic (#5) is a guess, not a certain rule — a
  real CTC of exactly ₹80 would be misread as ₹80 lakh. In a real pipeline
  I'd flag these for manual review instead of silently converting.
- City aliasing (#3) is a hand-built lookup table; it would miss any city
  name variant not already in the map.
- Phone matching truncates to the last 10 digits, which would incorrectly
  merge two different people if a landline/extension happened to share the
  same last 10 digits (very unlikely here, but worth stating).
