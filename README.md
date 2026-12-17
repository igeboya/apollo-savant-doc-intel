# Apollo Mission Transcripts (Apollo 10–15): Full-Context vs. Fair BM25 RAG

Evaluating **SubQ Savant 1.4** (`subq-savant-1.4`, 4,194,304-token context window) on **6,958 pages** of NASA Apollo 10–15 air-to-ground and onboard transcripts (`corpus_F.txt`, **3,380,812–3,380,895 prompt tokens**) against a fair **BM25 RAG baseline** (**128,389–141,375 prompt tokens**, ~137k avg, page-bounded chunks).

Every quote cited for a claim is checked deterministically by [`verify_citations.py`](./verify_citations.py) (v3); whether a quote supports the claim text is not machine-verified. **Final citations use verifier-resolved PDF pages**, because model-reported page numbers in a 3.38M-token context are exact only **52.9%** of the time (vs. **96.3%** in B2).

## Where 3.38M-Token Context Helps: Where It Helps and Where It Doesn't

Full-context B3 is **not** better than BM25 RAG B2 overall: B2 achieved **10/10 (100%)** answer pass rate and won on **Q03** and **Q08**, whereas B3 achieved **7/10** on Run 1 and **8/10** after retries. However, B3 was stronger on **4 of 10 questions (Q01 more complete, Q02, Q04, Q06)**:

1. **Q02, Earliest Anomaly per Mission (Primary Evidence):** B2 hedged with *"Using only the supplied excerpts"*, and B3's verified quotes contradict B2's earliest-anomaly claims for **4 of 6 missions** by locating earlier verified anomalies:
   - **Apollo 11:** B3 `as11-tec p.26` (CRYO PRESS light) vs. B2 `as11-tec p.36` (gimbal angle).
   - **Apollo 12:** B3 `as12-tec p.4, as12-tec p.5` (launch electrical collapse) vs. B2 `as12-tec p.40` (mission-event timer).
   - **Apollo 14:** B3 `as14-tec p.27` (LM docking capture failure) vs. B2 `as14-tec p.92` (weak CDR mike).
   - **Apollo 15:** B3 `as15-tec p.27` (SPS THRUST light on EMS) vs. B2 `as15-tec p.60` (DELTA-V THRUST A short).
   - *(Note: B3's Apollo 10 claim on `as10-tec p.5` failed verification and is excluded, see Main B3 Failure Mode below.)*
2. **Q06, Apollo 13 First Problem Report:** B3 located the initial trouble report in `as13-tec p.167–168` (`MAIN B BUS UNDERVOLT`, large bang, computer `RESTART`, fuel cell 1 and 3 gray flags), while B2 likely missed `p.167–168` and retrieved a later CO2 canister discussion on `as13-tec p.354`.
3. **Q04, Apollo 12 Lightning Strike (Launch vs. Post-Flight):** B3 paired onboard DSE (`as12-cm p.5–14`) and air-to-ground (`as12-tec p.4–9`) at the live launch moment (*"Try SCE to auxiliary"* / *"Try FCE to AUXILIARY"*). B2 compared onboard (`as12-cm p.28–31`) against the post-flight debriefing near the end of the file (`as12-tec p.899–902`).
4. **Q01, Apollo 11 Program Alarms (More Complete):** Both passed 3/3 claims, but B3 cited both 1202 and 1201 alarms, whereas B2 cited 500 and 1201 (missing the 1202 exchange).

## Main B3 Failure Mode: Cross-File & Cross-Mission Misattribution

At 3.38M tokens, B3's primary failure mode was **losing track of which file or mission a real quote came from**: every single failed citation was **misattributed** real corpus text (`18/18` `exists_other_file`: **5** wrong file in the same mission, **13** wrong mission). This is a substantive attribution error, not a harmless typo: for example, in **`Q02 a2 c1`**, B3 cited the quote *"The only thing we've lost now is the ISS. That number 1 ball is Just drifting all over the place..."* as Apollo 10's earliest anomaly, when that event actually occurred in **Apollo 12 (`as12-tec p.6`)**. By comparison, **B2 had 0 failed citations out of 82** (note: B2 chunks carry their own page/file markers, which makes file attribution easier for B2 than in a single 3.38M-token prompt).

## Aggregate Metrics (B3 vs. B2)

| Metric | B3 (Full Context, Run 1) | B3 (Final / After Retries) | B2 (Fair BM25 RAG) |
|---|---|---|---|
| **Prompt Tokens / Question** | 3,380,812 – 3,380,895 (~25x) | 3,380,812 – 3,380,895 (~25x) | 128,389 – 141,375 (~137k avg, 1x) |
| **Latency Range (s)** | not recorded (overwritten by retries) | 91.0 – 1,212.4 | 16.1 – 467.5 |
| **Answers Passed** | 7 / 10 (70.0%) | 8 / 10 (80.0%) | **10 / 10 (100.0%)** |
| **Claims Passed** | 33 / 36 (91.7%) | 34 / 35 (97.1%) | **39 / 39 (100.0%)** |
| **Citations Found** | 67 / 72 (93.1%) | 68 / 70 (97.1%) | **82 / 82 (100.0%)** |
| **Model Page Exact** | 30 / 67 (44.8%) | 36 / 68 (52.9%) | **79 / 82 (96.3%)** |
| **Model Page Within ±5** | 53 / 67 (79.1%) | 58 / 68 (85.3%) | **81 / 82 (98.8%)** |

## Per-Question Breakdown & Final Attempt Selection

Outcome labels are our qualitative judgment, not verifier output. Token counts and latencies reflect the **final** recorded run in `answers/run_config.json`.

| Q-id | Topic | B3 Attempts | B3 Final | B2 (~137k) | B3 Tokens | B3 Latency (s) | B2 Tokens (`k`) | B2 Latency (s) | Outcome |
|---|---|---|---|---|---|---|---|---|---|
| **Q01** | Apollo 11 1202/1201 Alarms | 1 (v3) | 3/3 PASS | 3/3 PASS | 3,380,812 | 386.4 | 137,932 (k=290) | 285.1 | B3 more complete (1202+1201 vs 500+1201) |
| **Q02** | Earliest Anomaly per Mission | 4 (a1–a4) | 5/6 FAIL | 6/6 PASS | 3,380,886 | 493.6 | 134,756 (k=258) | 389.0 | B3 stronger (4/6 contradict B2) |
| **Q03** | Cross-Mission Recurrence | 5 (a1–a5) | 3/3 PASS | 6/6 PASS | 3,380,891 | 1212.4 | 128,389 (k=242) | 179.5 | B2 won |
| **Q04** | Apollo 12 Lightning Strike | 1 | 6/6 PASS | 6/6 PASS | 3,380,895 | 658.5 | 135,629 (k=263) | 467.5 | B3 stronger (live launch vs debrief) |
| **Q05** | Apollo 11 Canary/Tananarive | 1 | 3/3 PASS | 3/3 PASS | 3,380,878 | 668.2 | 136,709 (k=264) | 347.6 | Tie |
| **Q06** | Apollo 13 First Problem Report | 1 | 4/4 PASS | 3/3 PASS | 3,380,877 | 359.6 | 139,373 (k=282) | 85.1 | B3 stronger (p.167–168 vs p.354 CO2) |
| **Q07** | Apollo 14 Docking & Abort Bit | 1 | 9/9 PASS | 9/9 PASS | 3,380,875 | 610.8 | 138,418 (k=286) | 276.7 | Tie |
| **Q08** | Apollo 12 Surface Comparison | 2 (a1–a2) | FAIL (abst) | 2/2 PASS | 3,380,883 | 726.4 | 135,100 (k=283) | 91.7 | B2 won |
| **Q09** | Apollo 17 Control (Not in Corpus) | 1 | PASS (abst) | PASS (abst) | 3,380,885 | 91.0 | 141,375 (k=272) | 16.1 | Tie (both abstained) |
| **Q10** | Apollo 11 GO for Staging | 1 | 1/1 PASS | 1/1 PASS | 3,380,876 | 125.2 | 140,273 (k=306) | 86.1 | Tie |

**Final-Attempt Selection Rule:** For retried questions (`Q02`, `Q03`), the final answer is the first attempt where all claims pass verification (and for `Q03`, at least 4 `recurrence` claims from ≥2 missions each).
- **Q02** (`a1` (5/6), `a2` (5/6), `a3` (5/6), `a4` (4/6)): if no attempt passes 100%, the first retry (`a2`), chosen before `a3` and `a4` were run, is retained.
- **Q03** (`a1` (2/4), `a2` (3/3), `a3` (3/4), `a4` (1/4), `a5` (2/4)): Only `a2` passed 100% of its claims (`3/3`), though it fell short of the 4-claim target.
- **Q08** (2 attempts: `a1`, `a2`): Abstained on both attempts; not retried further.

## Verification, Failure Diagnosis & Attribution Audit

- **Verifier Scope ([`verify_citations.py`](./verify_citations.py) v3):** Checks that every cited quote exists in the cited file (fuzzy ≥90, ±15 page window for short quotes, whole-file fallback for ≥12-word quotes), that claims have ≥2 distinct non-overlapping quotes, and enforces mission-matching for `comparison` and ≥2 missions for `recurrence`. It does **not** verify whether a quote supports the claim prose.
- **Attribution Limitation:** Speaker roles (`CDR`, `CMP`, `LMP`, `CC`, `Capcom`, `commander`, `lunar module pilot`, `command module pilot`) and mission `GET` timestamps in claim prose are **not** verified by `verify_citations.py`. Role checking in `answers/attribution_check.json` is **set-level** (whether the claimed role appears among the speaker codes of matched corpus lines), not exact quote-to-role mapping. Because of this set-level rule, **`Q02 c5` and `Q04 c2` are marked `clean`** even though their specific quote lines contain OCR-corrupted `CMl°` (another line in the same set carries a clean `CMP`). Separate check across all **14** final B3 claims mentioning roles or GET stamps found: **12** `clean`, **2** `ocr_repaired`, **0** `unreadable`, **0** `mismatch`.
- **Failure Diagnosis (`answers/failure_diagnosis.json`, all 9 corpus files, fuzzy ≥90):**
  - **Found in another corpus file (`exists_other_file`):** 18 / 18 (same mission: 5, different mission: 13)
  - **Found in same file, >15 pages away (`exists_same_file_far`):** 0
  - **Not found anywhere at fuzzy >=90 (`not_found_anywhere`):** 0 (multi-turn joined: 0, OCR fixed: 0, other: 0)
  - **B2 comparison:** 0 failed citations out of 82.
  - **Unique misattributed claims (18 failed citations, 14 unique claim/location pairs):**
    - `Q02_a1.json` c3: cited `as12-tec p.4` → found in `as12-cm p.5`
    - `Q02_a2.json` c1: cited `as10-tec p.5` → found in `as12-tec p.6`
    - `Q02_a3.json` c3: cited `as12-tec p.4` → found in `as12-cm p.5`
    - `Q02_a4.json` c1: cited `as10-tec p.3` → found in `as12-tec p.6`
    - `Q02_a4.json` c3: cited `as12-tec p.4` → found in `as12-cm p.5`
    - `Q03_a1.json` c3: cited `as12-tec p.29` → found in `as14-tec p.29`
    - `Q03_a1.json` c4: cited `as14-tec p.575` → found in `as12-lm p.256`
    - `Q03_a1.json` c4: cited `as15-tec p.567` → found in `as12-lm p.391`
    - `Q03_a3.json` c2: cited `as12-tec p.27` → found in `as14-tec p.27`
    - `Q03_a4.json` c2: cited `as12-tec p.26` → found in `as14-tec p.27`
    - `Q03_a4.json` c3: cited `as15-tec p.330` → found in `as14-tec p.338`
    - `Q03_a4.json` c4: cited `as13-tec p.204` → found in `as11-tec p.206`
    - `Q03_a5.json` c1: cited `as12-tec p.861` → found in `as10-tec p.859`
    - `Q03_a5.json` c2: cited `as12-tec p.27` → found in `as14-tec p.27`

## Data Source & Reproduction

- **Source:** NASA History Mission Transcripts ([https://www.nasa.gov/history/mission-transcripts-mercury-gemini-and-apollo/](https://www.nasa.gov/history/mission-transcripts-mercury-gemini-and-apollo/)). The annotated Apollo Flight Journal is not used.
- **Corpus (`corpus_F.txt`, 6,958 PDF page markers):**
  - `as10-tec`: 867 pages
  - `as11-cm`: 248 pages
  - `as11-tec`: 626 pages
  - `as12-cm`: 447 pages
  - `as12-lm`: 452 pages
  - `as12-tec`: 1,067 pages
  - `as13-tec`: 765 pages
  - `as14-tec`: 1,008 pages
  - `as15-tec`: 1,478 pages
- **API Key Handling:** Provided via the `SUBQ_API_KEY` environment variable (`.env` is excluded in `.gitignore`).

```bash
pip install rapidfuzz requests
python run_apollo_savant.py --corpus corpus_F.txt --sanity-check --out-dir answers
python run_apollo_savant.py --corpus corpus_F.txt --questions questions_apollo.md --out-dir answers --arm b3 --execute
python run_apollo_savant.py --corpus corpus_F.txt --questions questions_apollo.md --out-dir answers --arm b2 --execute
python verify_citations.py --corpus corpus_F.txt --answers answers/B3/*.json --out report_b3_final.json
python verify_citations.py --corpus corpus_F.txt --answers answers/B2/*.json --out report_b2.json
python diagnose_and_audit.py --corpus corpus_F.txt --out-dir answers
python build_demo.py --out-dir answers --root .
```
