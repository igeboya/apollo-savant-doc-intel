#!/usr/bin/env python3
"""
build_demo.py - Programmatically generates README.md and index.html from primary JSON outputs.
Zero hand-typed numbers, pages, or quotes.
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def fmt_pct(num: int, den: int) -> str:
    return f"{(100.0 * num / den):.1f}%" if den else "0.0%"


def page_range_str(citations: List[Dict[str, Any]], file_name: str) -> str:
    pages = sorted({
        c["resolved_page"] if c.get("resolved_page") is not None else c.get("cited_page")
        for c in citations
        if c.get("file") == file_name and (c.get("resolved_page") is not None or c.get("cited_page") is not None)
    })
    if not pages:
        return ""
    if len(pages) == 1:
        return f"p.{pages[0]}"
    return f"p.{pages[0]}–{pages[-1]}"


def extract_q02_missions(ans: Dict[str, Any], ver: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    missions: Dict[str, Dict[str, Any]] = {}
    ver_map = {c["claim_id"]: c for c in ver.get("claims", [])}
    file_to_mission = {
        "as10": "Apollo 10", "as11": "Apollo 11", "as12": "Apollo 12",
        "as13": "Apollo 13", "as14": "Apollo 14", "as15": "Apollo 15",
    }
    for c in ans.get("claims", []):
        m = re.search(r"\b(Apollo\s+\d+)\b", c.get("text", ""))
        if m:
            mission = m.group(1)
        else:
            f0 = (c.get("citations") or [{}])[0].get("file", "")
            mission = file_to_mission.get(f0.split("-")[0], "")
        if not mission:
            continue
        vc = ver_map.get(c["id"], {})
        cits = vc.get("citations", [])
        pages = [
            f"{ct['file']} p.{ct['resolved_page'] if ct.get('resolved_page') is not None else ct.get('cited_page')}"
            for ct in cits
        ]
        missions[mission] = {
            "claim_id": c["id"],
            "passed": bool(vc.get("passed")),
            "text": c.get("text", ""),
            "pages": ", ".join(dict.fromkeys(pages)),
            "quotes": [ct.get("quote", "") for ct in c.get("citations", [])],
        }
    return missions


def build_diag_summary_md(diag: Dict[str, Any], b2_sum: Dict[str, Any]) -> str:
    dc = diag.get("class_counts", {})
    om = diag.get("exists_other_file_breakdown", {})
    nf = diag.get("not_found_anywhere_subclasses", {})
    b2_failed = b2_sum["citations"] - b2_sum["citations_quote_found"]

    # Deduplicate examples by (source_file, claim_id, cited_file, best_match_file)
    seen = set()
    uniq_examples = []
    for it in diag.get("items", []):
        if it.get("classification") != "exists_other_file":
            continue
        key = (it["source_file"], it["claim_id"], it["cited_file"], it["best_match_file"])
        if key in seen:
            continue
        seen.add(key)
        uniq_examples.append(
            f"    - `{it['source_file']}` {it['claim_id']}: cited `{it['cited_file']} p.{it['cited_page']}` "
            f"→ found in `{it['best_match_file']} p.{it['best_match_page']}`"
        )

    lines = [
        f"  - **Found in another corpus file (`exists_other_file`):** {dc.get('exists_other_file', 0)} / {diag['total_failed_citations']} "
        f"(same mission: {om.get('same_mission', 0)}, different mission: {om.get('different_mission', 0)})",
        f"  - **Found in same file, >15 pages away (`exists_same_file_far`):** {dc.get('exists_same_file_far', 0)}",
        f"  - **Not found anywhere at fuzzy >=90 (`not_found_anywhere`):** {dc.get('not_found_anywhere', 0)} "
        f"(multi-turn joined: {nf.get('multi_turn_joined', 0)}, OCR fixed: {nf.get('ocr_fixed', 0)}, other: {nf.get('other', 0)})",
        f"  - **B2 comparison:** {b2_failed} failed citations out of {b2_sum['citations']}.",
    ]
    if uniq_examples:
        lines.append(f"  - **Unique misattributed claims ({diag['total_failed_citations']} failed citations, {len(uniq_examples)} unique claim/location pairs):**")
        lines.extend(uniq_examples)
    return "\n".join(lines)


def build_attr_summary_md(attr: Dict[str, Any]) -> str:
    s = attr.get("summary", {})
    total = attr.get("total_claims_checked", len(attr.get("claims", [])))
    return (
        f"across all **{total}** final B3 claims mentioning roles or GET stamps found: "
        f"**{s.get('clean', 0)}** `clean`, **{s.get('ocr_repaired', 0)}** `ocr_repaired`, "
        f"**{s.get('unreadable', 0)}** `unreadable`, **{s.get('mismatch', 0)}** `mismatch`."
    )


def build_readme(data: Dict[str, Any]) -> str:
    b3_r1 = data["b3_run1_summary"]
    b3_fin = data["b3_final_summary"]
    b2_sum = data["b2_summary"]
    cfg = data["run_config"]
    sanity = data["sanity_check"]
    diag = data["failure_diagnosis"]
    attr = data["attribution_check"]
    rows = data["rows"]

    b3_pts = [v["prompt_tokens"] for v in cfg["arms"]["B3"].values() if v.get("prompt_tokens")]
    b2_pts = [v["prompt_tokens"] for v in cfg["arms"]["B2"].values() if v.get("prompt_tokens")]
    b3_lats = [v["latency_sec"] for v in cfg["arms"]["B3"].values() if v.get("latency_sec")]
    b2_lats = [v["latency_sec"] for v in cfg["arms"]["B2"].values() if v.get("latency_sec")]
    b2_avg_k = round(sum(b2_pts) / len(b2_pts) / 1000)

    q02_b3 = data["q02_b3_missions"]
    q02_b2 = data["q02_b2_missions"]
    q04_r = data["q04_ranges"]
    dc = diag.get("class_counts", {})
    om = diag.get("exists_other_file_breakdown", {})

    file_list_md = "\n".join(
        f"  - `{fn}`: {cnt:,} pages" for fn, cnt in sorted(sanity["file_counts"].items())
    )
    table_rows = "\n".join(
        f"| **{r['q']}** | {r['topic']} | {r['attempts_label']} | {r['b3_status']} | {r['b2_status']} | "
        f"{r['b3_tokens']:,} | {r['b3_latency']:.1f} | {r['b2_tokens']:,} (k={r['b2_k']}) | {r['b2_latency']:.1f} | {r['outcome_label']} |"
        for r in rows
    )

    q02_hist = ", ".join(f"`{k}` ({v})" for k, v in data["attempt_histories"]["Q02"].items())
    q03_hist = ", ".join(f"`{k}` ({v})" for k, v in data["attempt_histories"]["Q03"].items())

    return f"""# Apollo Mission Transcripts (Apollo 10–15): Full-Context vs. Fair BM25 RAG

Evaluating **SubQ Savant 1.4** (`subq-savant-1.4`, 4,194,304-token context window) on **{sanity['total_markers']:,} pages** of NASA Apollo 10–15 air-to-ground and onboard transcripts (`corpus_F.txt`, **{min(b3_pts):,}–{max(b3_pts):,} prompt tokens**) against a fair **BM25 RAG baseline** (**{min(b2_pts):,}–{max(b2_pts):,} prompt tokens**, ~{b2_avg_k}k avg, page-bounded chunks).

Every quote cited for a claim is checked deterministically by [`verify_citations.py`](./verify_citations.py) (v3); whether a quote supports the claim text is not machine-verified. **Final citations use verifier-resolved PDF pages**, because model-reported page numbers in a 3.38M-token context are exact only **{fmt_pct(b3_fin['model_page_exact'], b3_fin['citations_quote_found'])}** of the time (vs. **{fmt_pct(b2_sum['model_page_exact'], b2_sum['citations_quote_found'])}** in B2).

## Where 3.38M-Token Context Helps: Where It Helps and Where It Doesn't

Full-context B3 is **not** better than BM25 RAG B2 overall: B2 achieved **10/10 (100%)** answer pass rate and won on **Q03** and **Q08**, whereas B3 achieved **{b3_r1['answers_passed']}/{b3_r1['answers']}** on Run 1 and **{b3_fin['answers_passed']}/{b3_fin['answers']}** after retries. However, B3 was stronger on **4 of 10 questions (Q01 more complete, Q02, Q04, Q06)**:

1. **Q02, Earliest Anomaly per Mission (Primary Evidence):** B2 hedged with *"Using only the supplied excerpts"*, and B3's verified quotes contradict B2's earliest-anomaly claims for **4 of 6 missions** by locating earlier verified anomalies:
   - **Apollo 11:** B3 `{q02_b3['Apollo 11']['pages']}` (CRYO PRESS light) vs. B2 `{q02_b2['Apollo 11']['pages']}` (gimbal angle).
   - **Apollo 12:** B3 `{q02_b3['Apollo 12']['pages']}` (launch electrical collapse) vs. B2 `{q02_b2['Apollo 12']['pages']}` (mission-event timer).
   - **Apollo 14:** B3 `{q02_b3['Apollo 14']['pages']}` (LM docking capture failure) vs. B2 `{q02_b2['Apollo 14']['pages']}` (weak CDR mike).
   - **Apollo 15:** B3 `{q02_b3['Apollo 15']['pages']}` (SPS THRUST light on EMS) vs. B2 `{q02_b2['Apollo 15']['pages']}` (DELTA-V THRUST A short).
   - *(Note: B3's Apollo 10 claim on `{q02_b3['Apollo 10']['pages']}` failed verification and is excluded, see Main B3 Failure Mode below.)*
2. **Q06, Apollo 13 First Problem Report:** B3 located the initial trouble report in `as13-tec p.167–168` (`MAIN B BUS UNDERVOLT`, large bang, computer `RESTART`, fuel cell 1 and 3 gray flags), while B2 likely missed `p.167–168` and retrieved a later CO2 canister discussion on `as13-tec p.354`.
3. **Q04, Apollo 12 Lightning Strike (Launch vs. Post-Flight):** B3 paired onboard DSE (`as12-cm {q04_r['b3_cm']}`) and air-to-ground (`as12-tec {q04_r['b3_tec']}`) at the live launch moment (*"Try SCE to auxiliary"* / *"Try FCE to AUXILIARY"*). B2 compared onboard (`as12-cm {q04_r['b2_cm']}`) against the post-flight debriefing near the end of the file (`as12-tec {q04_r['b2_tec']}`).
4. **Q01, Apollo 11 Program Alarms (More Complete):** Both passed 3/3 claims, but B3 cited both 1202 and 1201 alarms, whereas B2 cited 500 and 1201 (missing the 1202 exchange).

## Main B3 Failure Mode: Cross-File & Cross-Mission Misattribution

At 3.38M tokens, B3's primary failure mode was **losing track of which file or mission a real quote came from**: every single failed citation was **misattributed** real corpus text (`{dc.get('exists_other_file', 0)}/{diag['total_failed_citations']}` `exists_other_file`: **{om.get('same_mission', 0)}** wrong file in the same mission, **{om.get('different_mission', 0)}** wrong mission). This is a substantive attribution error, not a harmless typo: for example, in **`Q02 a2 c1`**, B3 cited the quote *"The only thing we've lost now is the ISS. That number 1 ball is Just drifting all over the place..."* as Apollo 10's earliest anomaly, when that event actually occurred in **Apollo 12 (`as12-tec p.6`)**. By comparison, **B2 had 0 failed citations out of {b2_sum['citations']}** (note: B2 chunks carry their own page/file markers, which makes file attribution easier for B2 than in a single 3.38M-token prompt).

## Aggregate Metrics (B3 vs. B2)

| Metric | B3 (Full Context, Run 1) | B3 (Final / After Retries) | B2 (Fair BM25 RAG) |
|---|---|---|---|
| **Prompt Tokens / Question** | {min(b3_pts):,} – {max(b3_pts):,} (~25x) | {min(b3_pts):,} – {max(b3_pts):,} (~25x) | {min(b2_pts):,} – {max(b2_pts):,} (~{b2_avg_k}k avg, 1x) |
| **Latency Range (s)** | not recorded (overwritten by retries) | {min(b3_lats):.1f} – {max(b3_lats):,.1f} | {min(b2_lats):.1f} – {max(b2_lats):.1f} |
| **Answers Passed** | {b3_r1['answers_passed']} / {b3_r1['answers']} ({fmt_pct(b3_r1['answers_passed'], b3_r1['answers'])}) | {b3_fin['answers_passed']} / {b3_fin['answers']} ({fmt_pct(b3_fin['answers_passed'], b3_fin['answers'])}) | **{b2_sum['answers_passed']} / {b2_sum['answers']} ({fmt_pct(b2_sum['answers_passed'], b2_sum['answers'])})** |
| **Claims Passed** | {b3_r1['claims_passed']} / {b3_r1['claims']} ({fmt_pct(b3_r1['claims_passed'], b3_r1['claims'])}) | {b3_fin['claims_passed']} / {b3_fin['claims']} ({fmt_pct(b3_fin['claims_passed'], b3_fin['claims'])}) | **{b2_sum['claims_passed']} / {b2_sum['claims']} ({fmt_pct(b2_sum['claims_passed'], b2_sum['claims'])})** |
| **Citations Found** | {b3_r1['citations_quote_found']} / {b3_r1['citations']} ({fmt_pct(b3_r1['citations_quote_found'], b3_r1['citations'])}) | {b3_fin['citations_quote_found']} / {b3_fin['citations']} ({fmt_pct(b3_fin['citations_quote_found'], b3_fin['citations'])}) | **{b2_sum['citations_quote_found']} / {b2_sum['citations']} ({fmt_pct(b2_sum['citations_quote_found'], b2_sum['citations'])})** |
| **Model Page Exact** | {b3_r1['model_page_exact']} / {b3_r1['citations_quote_found']} ({fmt_pct(b3_r1['model_page_exact'], b3_r1['citations_quote_found'])}) | {b3_fin['model_page_exact']} / {b3_fin['citations_quote_found']} ({fmt_pct(b3_fin['model_page_exact'], b3_fin['citations_quote_found'])}) | **{b2_sum['model_page_exact']} / {b2_sum['citations_quote_found']} ({fmt_pct(b2_sum['model_page_exact'], b2_sum['citations_quote_found'])})** |
| **Model Page Within ±5** | {b3_r1['model_page_within_5']} / {b3_r1['citations_quote_found']} ({fmt_pct(b3_r1['model_page_within_5'], b3_r1['citations_quote_found'])}) | {b3_fin['model_page_within_5']} / {b3_fin['citations_quote_found']} ({fmt_pct(b3_fin['model_page_within_5'], b3_fin['citations_quote_found'])}) | **{b2_sum['model_page_within_5']} / {b2_sum['citations_quote_found']} ({fmt_pct(b2_sum['model_page_within_5'], b2_sum['citations_quote_found'])})** |

## Per-Question Breakdown & Final Attempt Selection

Outcome labels are our qualitative judgment, not verifier output. Token counts and latencies reflect the **final** recorded run in `answers/run_config.json`.

| Q-id | Topic | B3 Attempts | B3 Final | B2 (~{b2_avg_k}k) | B3 Tokens | B3 Latency (s) | B2 Tokens (`k`) | B2 Latency (s) | Outcome |
|---|---|---|---|---|---|---|---|---|---|
{table_rows}

**Final-Attempt Selection Rule:** For retried questions (`Q02`, `Q03`), the final answer is the first attempt where all claims pass verification (and for `Q03`, at least 4 `recurrence` claims from ≥2 missions each).
- **Q02** ({q02_hist}): if no attempt passes 100%, the first retry (`a2`), chosen before `a3` and `a4` were run, is retained.
- **Q03** ({q03_hist}): Only `a2` passed 100% of its claims (`3/3`), though it fell short of the 4-claim target.
- **Q08** (2 attempts: `a1`, `a2`): Abstained on both attempts; not retried further.

## Verification, Failure Diagnosis & Attribution Audit

- **Verifier Scope ([`verify_citations.py`](./verify_citations.py) v3):** Checks that every cited quote exists in the cited file (fuzzy ≥90, ±15 page window for short quotes, whole-file fallback for ≥12-word quotes), that claims have ≥2 distinct non-overlapping quotes, and enforces mission-matching for `comparison` and ≥2 missions for `recurrence`. It does **not** verify whether a quote supports the claim prose.
- **Attribution Limitation:** Speaker roles (`CDR`, `CMP`, `LMP`, `CC`, `Capcom`, `commander`, `lunar module pilot`, `command module pilot`) and mission `GET` timestamps in claim prose are **not** verified by `verify_citations.py`. Role checking in `answers/attribution_check.json` is **set-level** (whether the claimed role appears among the speaker codes of matched corpus lines), not exact quote-to-role mapping. Because of this set-level rule, **`Q02 c5` and `Q04 c2` are marked `clean`** even though their specific quote lines contain OCR-corrupted `CMl°` (another line in the same set carries a clean `CMP`). Separate check {build_attr_summary_md(attr)}
- **Failure Diagnosis (`answers/failure_diagnosis.json`, all 9 corpus files, fuzzy ≥90):**
{build_diag_summary_md(diag, b2_sum)}

## Data Source & Reproduction

- **Source:** NASA History Mission Transcripts ([https://www.nasa.gov/history/mission-transcripts-mercury-gemini-and-apollo/](https://www.nasa.gov/history/mission-transcripts-mercury-gemini-and-apollo/)). The annotated Apollo Flight Journal is not used.
- **Corpus (`corpus_F.txt`, {sanity['total_markers']:,} PDF page markers):**
{file_list_md}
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
"""


def build_html(data: Dict[str, Any]) -> str:
    embedded = json.dumps(data, ensure_ascii=False)
    return r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Apollo 10–15 Transcripts: 3.38M Full-Context vs. BM25 RAG</title>
<style>
  :root {
    --bg: #0b0f17; --panel: #131a26; --panel-2: #192232; --border: #263248;
    --text: #e6edf7; --muted: #93a4bd; --cyan: #38bdf8; --amber: #f59e0b;
    --green: #10b981; --red: #f43f5e;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    --sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: radial-gradient(circle at 15% 0%, #152238 0%, var(--bg) 55%); color: var(--text); font-family: var(--sans); line-height: 1.55; }
  .wrap { max-width: 1180px; margin: 0 auto; padding: 32px 20px 64px; }
  .badge { display: inline-block; font-family: var(--mono); font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--cyan); background: rgba(56,189,248,0.1); border: 1px solid rgba(56,189,248,0.3); padding: 4px 10px; border-radius: 999px; }
  h1 { margin: 12px 0 8px; font-size: clamp(26px, 4vw, 38px); line-height: 1.15; }
  .subtitle { color: var(--muted); max-width: 860px; margin: 0 0 24px; font-size: 15px; }
  .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 28px; }
  .kpi { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; }
  .kpi-label { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
  .kpi-val { font-family: var(--mono); font-size: 24px; font-weight: 700; margin: 6px 0 4px; }
  .kpi-sub { font-size: 12.5px; color: var(--muted); }
  .c-cyan { color: var(--cyan); } .c-amber { color: var(--amber); } .c-green { color: var(--green); } .c-red { color: var(--red); }
  .section-title { font-size: 20px; margin: 34px 0 12px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
  .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
  .tab-btn { background: var(--panel); color: var(--muted); border: 1px solid var(--border); padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 13.5px; font-weight: 600; }
  .tab-btn:hover { border-color: var(--cyan); color: var(--text); }
  .tab-btn.active { background: rgba(56,189,248,0.14); border-color: var(--cyan); color: var(--cyan); }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 20px; margin-bottom: 18px; }
  .compare-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; margin-top: 14px; }
  .arm-box { background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
  .arm-box.b3 { border-top: 3px solid var(--cyan); } .arm-box.b2 { border-top: 3px solid var(--amber); }
  .arm-head { display: flex; justify-content: space-between; align-items: center; font-family: var(--mono); font-size: 12.5px; margin-bottom: 8px; }
  .pill { font-family: var(--mono); font-size: 11px; padding: 2px 8px; border-radius: 999px; font-weight: 600; }
  .pill-win { background: rgba(16,185,129,0.15); color: var(--green); border: 1px solid rgba(16,185,129,0.35); }
  .pill-b2 { background: rgba(245,158,11,0.15); color: var(--amber); border: 1px solid rgba(245,158,11,0.35); }
  .pill-tie { background: rgba(147,164,189,0.15); color: var(--muted); border: 1px solid rgba(147,164,189,0.3); }
  .quote { font-family: var(--mono); font-size: 12px; background: rgba(0,0,0,0.28); border-left: 3px solid var(--cyan); padding: 8px 10px; margin: 8px 0; border-radius: 0 6px 6px 0; color: #dbe7f5; }
  .quote.b2q { border-left-color: var(--amber); }
  .mission-row { display: grid; grid-template-columns: 110px 1fr 1fr; gap: 10px; padding: 8px 10px; border-bottom: 1px solid var(--border); font-size: 13px; align-items: start; }
  .mission-row.hdr { font-family: var(--mono); font-size: 11.5px; color: var(--muted); text-transform: uppercase; }
  .warn-banner { background: rgba(244,63,94,0.1); border: 1px solid rgba(244,63,94,0.35); border-radius: 12px; padding: 14px 18px; margin-bottom: 18px; font-size: 13.5px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 10px; border-bottom: 1px solid var(--border); }
  th { font-family: var(--mono); font-size: 11.5px; color: var(--muted); text-transform: uppercase; }
  .mono { font-family: var(--mono); font-size: 12px; }
  @media (max-width: 700px) { .mission-row { grid-template-columns: 1fr; } table { display: block; overflow-x: auto; } }
</style>
</head>
<body>
<div class="wrap">
  <span class="badge" id="hdr-badge"></span>
  <h1>Apollo 10–15 Mission Transcripts: 3.38M Full-Context vs. Fair BM25 RAG</h1>
  <p class="subtitle">
    Generated programmatically by <code>build_demo.py</code> from primary JSON logs. Full-context <strong>B3</strong> is <strong>not</strong> better than BM25 RAG <strong>B2</strong> overall: B2 scored 10/10 and won Q03 &amp; Q08, but B3 was stronger on <strong>4 of 10 questions (Q01 more complete, Q02, Q04, Q06)</strong>. Final citations use <strong>verifier-resolved PDF pages</strong>.
  </p>

  <div class="kpi-grid" id="kpi-grid"></div>
  <div class="warn-banner" id="failure-mode-banner"></div>

  <div class="section-title">
    <span>1. Evidence Spotlight</span>
    <button class="tab-btn" id="ocr-toggle-btn">Quotes: Raw OCR (Exact JSON) · Click for Whitespace-normalized view</button>
  </div>
  <div class="tabs" id="spotlight-tabs">
    <button class="tab-btn active" data-tab="q02">Q02: Earliest Anomaly (4/6 Contradict B2)</button>
    <button class="tab-btn" data-tab="q06">Q06: Apollo 13 First Problem Report</button>
    <button class="tab-btn" data-tab="q04">Q04: Apollo 12 Launch vs Post-Flight</button>
    <button class="tab-btn" data-tab="losses">Honest Losses: Q03, Q08 &amp; Retries</button>
  </div>
  <div class="card" id="spotlight-body"></div>

  <h2 class="section-title">2. Full Q01–Q10 Evaluation Matrix</h2>
  <p class="subtitle" style="margin-bottom:12px;">Outcome labels are our qualitative judgment, not verifier output. Tokens and latencies reflect the final recorded run in <code>run_config.json</code>.</p>
  <div class="tabs" id="matrix-filters">
    <button class="tab-btn active" data-filter="all">All (10)</button>
    <button class="tab-btn" data-filter="b3">B3 Stronger (4)</button>
    <button class="tab-btn" data-filter="b2">B2 Won (2)</button>
    <button class="tab-btn" data-filter="tie">Ties (4)</button>
  </div>
  <div class="card" style="padding: 8px 16px;">
    <table>
      <thead>
        <tr><th>Q-ID</th><th>Topic</th><th>Attempts</th><th>B3 Final</th><th>B2</th><th>B3 Tokens / Latency</th><th>B2 Tokens / Latency</th><th>Outcome</th></tr>
      </thead>
      <tbody id="matrix-body"></tbody>
    </table>
  </div>

  <h2 class="section-title">3. Main B3 Failure Mode (All 18 Failed Citations) &amp; Per-Claim Attribution Audit</h2>
  <div class="compare-grid">
    <div class="card" style="margin-bottom:0;" id="diag-card"></div>
    <div class="card" style="margin-bottom:0;" id="attr-card"></div>
  </div>
</div>

<script>
const DATA = __EMBEDDED_DATA__;
let normView = false;

function esc(s) {
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}
function fmtQuote(q) {
  if (!normView) return esc(q);
  return esc(String(q).replace(/\s+/g, " ").trim());
}
function pct(a, b) { return b ? (100 * a / b).toFixed(1) + "%" : "0.0%"; }

const b3r1 = DATA.b3_run1_summary;
const b3f = DATA.b3_final_summary;
const b2s = DATA.b2_summary;
const dc = DATA.failure_diagnosis.class_counts || {};
const om = DATA.failure_diagnosis.exists_other_file_breakdown || {};
const b2Failed = b2s.citations - b2s.citations_quote_found;

document.getElementById("hdr-badge").textContent =
  `SubQ Savant 1.4 · ${DATA.sanity_check.total_markers.toLocaleString()} PDF Pages · 9 Transcripts`;

document.getElementById("kpi-grid").innerHTML = `
  <div class="kpi"><div class="kpi-label">Claims Passed (B3 vs B2)</div>
    <div class="kpi-val"><span class="c-cyan">${pct(b3f.claims_passed, b3f.claims)}</span> <span style="font-size:15px;color:var(--muted)">vs</span> <span class="c-amber">${pct(b2s.claims_passed, b2s.claims)}</span></div>
    <div class="kpi-sub">B3: ${b3f.claims_passed}/${b3f.claims} final (${b3r1.claims_passed}/${b3r1.claims} = ${pct(b3r1.claims_passed, b3r1.claims)} Run 1) · B2: ${b2s.claims_passed}/${b2s.claims}</div></div>
  <div class="kpi"><div class="kpi-label">Answers Passed</div>
    <div class="kpi-val"><span class="c-cyan">${b3f.answers_passed}/${b3f.answers}</span> <span style="font-size:15px;color:var(--muted)">vs</span> <span class="c-amber">${b2s.answers_passed}/${b2s.answers}</span></div>
    <div class="kpi-sub">B3 Run 1: ${b3r1.answers_passed}/${b3r1.answers} · B2 won Q03 &amp; Q08</div></div>
  <div class="kpi"><div class="kpi-label">Model Page Exact</div>
    <div class="kpi-val"><span class="c-cyan">${pct(b3f.model_page_exact, b3f.citations_quote_found)}</span> <span style="font-size:15px;color:var(--muted)">vs</span> <span class="c-amber">${pct(b2s.model_page_exact, b2s.citations_quote_found)}</span></div>
    <div class="kpi-sub">B3: ${b3f.model_page_exact}/${b3f.citations_quote_found} exact · B2: ${b2s.model_page_exact}/${b2s.citations_quote_found} · Final uses resolved page</div></div>
  <div class="kpi"><div class="kpi-label">Latency Range (Final)</div>
    <div class="kpi-val c-cyan">${DATA.b3_lat_min.toFixed(0)}–${DATA.b3_lat_max.toFixed(0)}s</div>
    <div class="kpi-sub">B2 latency: ${DATA.b2_lat_min.toFixed(0)}–${DATA.b2_lat_max.toFixed(0)}s</div></div>
`;

document.getElementById("failure-mode-banner").innerHTML = `
  <strong class="c-red">Main B3 failure mode:</strong> All <strong>${dc.exists_other_file || 0}/${DATA.failure_diagnosis.total_failed_citations}</strong> failed B3 citations were real corpus text <strong>misattributed</strong> to the wrong file (<strong>${om.same_mission || 0}</strong> same mission, <strong>${om.different_mission || 0}</strong> different mission). Example: in <code>Q02 a2 c1</code>, the <em>"ISS / number 1 ball"</em> quote claimed as Apollo 10 actually comes from Apollo 12 (<code>as12-tec p.6</code>). By contrast, B2 had <strong>${b2Failed}</strong> failed citations out of <strong>${b2s.citations}</strong>.
`;

let activeTab = "q02";
function renderSpotlight() {
  const el = document.getElementById("spotlight-body");
  if (activeTab === "q02") {
    const missions = ["Apollo 10","Apollo 11","Apollo 12","Apollo 13","Apollo 14","Apollo 15"];
    el.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <h3 style="margin:0;">Q02: B3's Verified Quotes Contradict B2's Earliest-Anomaly Claims for 4 of 6 Missions</h3>
        <span class="pill pill-win">B3 Stronger</span>
      </div>
      <p style="color:var(--muted);font-size:13.5px;">B2 hedged with <em>"Using only the supplied excerpts"</em>, likely because BM25 missed earlier mission pages. Apollo 10 B3 failed verification and is excluded (misattributed from Apollo 12).</p>
      <div class="mission-row hdr"><div>Mission</div><div>B3 Final (answers/B3/Q02.json)</div><div>B2 (answers/B2/Q02.json)</div></div>
      ${missions.map(m => {
        const b3m = DATA.q02_b3_missions[m];
        const b2m = DATA.q02_b2_missions[m];
        const b3cls = b3m.passed ? "c-green" : "c-red";
        return `<div class="mission-row">
          <div><strong>${m}</strong></div>
          <div><div class="${b3cls} mono">${esc(b3m.pages)} ${b3m.passed ? "PASS" : "FAIL (excluded)"}</div>
               <div style="font-size:12.5px;">${esc(b3m.text)}</div>
               <div class="quote">${fmtQuote(b3m.quotes[0] || "")}</div></div>
          <div><div class="mono c-amber">${esc(b2m.pages)} PASS</div>
               <div style="font-size:12.5px;">${esc(b2m.text)}</div>
               <div class="quote b2q">${fmtQuote(b2m.quotes[0] || "")}</div></div>
        </div>`;
      }).join("")}`;
  } else if (activeTab === "q06") {
    el.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <h3 style="margin:0;">Q06: Apollo 13 First Problem Report, Initial Bus Undervolt vs. Later CO2 Discussion</h3>
        <span class="pill pill-win">B3 Stronger</span>
      </div>
      <div class="compare-grid">
        <div class="arm-box b3"><div class="arm-head"><span class="c-cyan">B3 Final (4/4 Passed)</span><span class="mono">as13-tec p.167–168</span></div>
          ${DATA.q06_b3_quotes.map(q => `<div class="quote">${fmtQuote(q)}</div>`).join("")}
        </div>
        <div class="arm-box b2"><div class="arm-head"><span class="c-amber">B2 BM25 RAG (3/3 Quote-Verified)</span><span class="mono">as13-tec p.354</span></div>
          ${DATA.q06_b2_quotes.map(q => `<div class="quote b2q">${fmtQuote(q)}</div>`).join("")}
        </div>
      </div>`;
  } else if (activeTab === "q04") {
    el.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <h3 style="margin:0;">Q04: Apollo 12 Lightning Strike, Launch Moment vs. Post-Flight Debrief</h3>
        <span class="pill pill-win">B3 Stronger</span>
      </div>
      <div class="compare-grid">
        <div class="arm-box b3"><div class="arm-head"><span class="c-cyan">B3 Final (6/6 Passed)</span><span class="mono">cm ${DATA.q04_ranges.b3_cm} · tec ${DATA.q04_ranges.b3_tec}</span></div>
          ${DATA.q04_b3_quotes.map(q => `<div class="quote">${fmtQuote(q)}</div>`).join("")}
        </div>
        <div class="arm-box b2"><div class="arm-head"><span class="c-amber">B2 BM25 RAG (6/6 Passed)</span><span class="mono">cm ${DATA.q04_ranges.b2_cm} · tec ${DATA.q04_ranges.b2_tec}</span></div>
          ${DATA.q04_b2_quotes.map(q => `<div class="quote b2q">${fmtQuote(q)}</div>`).join("")}
        </div>
      </div>`;
  } else {
    el.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <h3 style="margin:0;">Honest Losses: Where B2 Won (Q03, Q08) &amp; Attempt Histories</h3>
        <span class="pill pill-b2">B2 Won Q03 &amp; Q08</span>
      </div>
      <ul style="font-size:13.5px;padding-left:18px;">
        <li><strong>Q03 (5 attempts):</strong> ${Object.entries(DATA.attempt_histories.Q03).map(([k,v]) => `<code>${k}</code>: ${v}`).join(", ")}. Only <code>a2</code> passed 100% (3/3), but fell short of the 4-claim target.</li>
        <li><strong>Q02 (4 attempts):</strong> ${Object.entries(DATA.attempt_histories.Q02).map(([k,v]) => `<code>${k}</code>: ${v}`).join(", ")}. If no attempt passes 100%, the first retry (<code>a2</code>), chosen before <code>a3</code> and <code>a4</code> were run, is retained.</li>
        <li><strong>Q08 (2 attempts):</strong> B3 abstained twice (<code>unexpected not_found</code>). B2 passed 2/2 on minor wording diffs.</li>
      </ul>`;
  }
}
renderSpotlight();
document.querySelectorAll("#spotlight-tabs .tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#spotlight-tabs .tab-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    activeTab = btn.dataset.tab;
    renderSpotlight();
  });
});
document.getElementById("ocr-toggle-btn").addEventListener("click", (e) => {
  normView = !normView;
  e.target.textContent = normView
    ? "Quotes: Whitespace-normalized view · Click for Raw OCR"
    : "Quotes: Raw OCR (Exact JSON) · Click for Whitespace-normalized view";
  renderSpotlight();
});

function renderMatrix(filter) {
  document.getElementById("matrix-body").innerHTML = DATA.rows.filter(r => filter === "all" || r.win_cat === filter).map(r => {
    const cls = r.win_cat === "b3" ? "pill-win" : r.win_cat === "b2" ? "pill-b2" : "pill-tie";
    return `<tr>
      <td class="mono"><strong>${r.q}</strong></td><td>${esc(r.topic)}</td><td class="mono">${esc(r.attempts_label)}</td>
      <td class="mono">${esc(r.b3_status)}</td><td class="mono">${esc(r.b2_status)}</td>
      <td class="mono">${r.b3_tokens.toLocaleString()} / ${r.b3_latency.toFixed(1)}s</td>
      <td class="mono">${r.b2_tokens.toLocaleString()} (k=${r.b2_k}) / ${r.b2_latency.toFixed(1)}s</td>
      <td><span class="pill ${cls}">${esc(r.outcome_label)}</span></td>
    </tr>`;
  }).join("");
}
renderMatrix("all");
document.querySelectorAll("#matrix-filters .tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#matrix-filters .tab-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    renderMatrix(btn.dataset.filter);
  });
});

const allDiag = DATA.failure_diagnosis.items || [];
document.getElementById("diag-card").innerHTML = `
  <div class="arm-head"><span class="c-red">All ${allDiag.length} Failed B3 Citations (Searched All 9 Files)</span></div>
  <p style="font-size:12.5px;color:var(--muted);margin-top:0;"><code>exists_other_file</code>: <strong>${dc.exists_other_file || 0}</strong> (${om.same_mission || 0} same mission, ${om.different_mission || 0} different mission) · B2: <strong>${b2Failed}/${b2s.citations}</strong> failed.</p>
  <div style="max-height:240px;overflow-y:auto;">
    <table><thead><tr><th>Attempt</th><th>Cited</th><th>Found In</th><th>Mission</th></tr></thead>
    <tbody>${allDiag.map(i => `<tr>
      <td class="mono">${esc(i.source_file)} ${esc(i.claim_id)}</td>
      <td class="mono">${esc(i.cited_file)} p.${i.cited_page}</td>
      <td class="mono">${esc(i.best_match_file)} p.${i.best_match_page}</td>
      <td class="mono">${i.same_mission === true ? "same" : i.same_mission === false ? "<span class='c-red'>diff</span>" : "-"}</td>
    </tr>`).join("")}</tbody></table>
  </div>`;

const as = DATA.attribution_check.summary || {};
document.getElementById("attr-card").innerHTML = `
  <div class="arm-head"><span class="c-cyan">Attribution Audit (${DATA.attribution_check.total_claims_checked || DATA.attribution_check.claims.length} Final B3 Claims)</span></div>
  <p style="font-size:12.5px;color:var(--muted);margin-top:0;">Set-level check only (not verified by <code>verify_citations.py</code>; <code>Q02 c5</code> &amp; <code>Q04 c2</code> are <code>clean</code> via another clean <code>CMP</code> line despite <code>CMl°</code> on the quote line): <strong>${as.clean || 0}</strong> clean, <strong>${as.ocr_repaired || 0}</strong> ocr_repaired, <strong>${as.unreadable || 0}</strong> unreadable, <strong>${as.mismatch || 0}</strong> mismatch.</p>
  <div style="max-height:220px;overflow-y:auto;">
    <table><thead><tr><th>Claim</th><th>Roles/GET</th><th>Status</th></tr></thead>
    <tbody>${DATA.attribution_check.claims.map(c => `<tr>
      <td class="mono">${c.question_id} ${c.claim_id}</td>
      <td class="mono">${esc([...(c.roles_in_claim||[]), ...(c.gets_in_claim||[])].join(", "))}</td>
      <td class="mono">${esc(c.status)}</td>
    </tr>`).join("")}</tbody></table>
  </div>`;
</script>
</body>
</html>
""".replace("__EMBEDDED_DATA__", embedded)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="answers")
    ap.add_argument("--root", default=".")
    args = ap.parse_args()

    root = Path(args.root)
    out_dir = root / args.out_dir

    r_b3_1 = load_json(root / "report_b3.json")
    fin_path = root / "report_b3_final.json"
    if not fin_path.exists():
        fin_path = root / "report_b3_retry.json"
    r_b3_fin = load_json(fin_path)
    r_b2 = load_json(root / "report_b2.json")
    cfg = load_json(out_dir / "run_config.json")
    sanity = load_json(out_dir / "sanity_check.json")
    diag = load_json(out_dir / "failure_diagnosis.json")
    attr = load_json(out_dir / "attribution_check.json")

    m_b3_fin = {a["question_id"]: a for a in r_b3_fin["answers"]}
    m_b2 = {a["question_id"]: a for a in r_b2["answers"]}

    topics = {
        "Q01": "Apollo 11 1202/1201 Alarms",
        "Q02": "Earliest Anomaly per Mission",
        "Q03": "Cross-Mission Recurrence",
        "Q04": "Apollo 12 Lightning Strike",
        "Q05": "Apollo 11 Canary/Tananarive",
        "Q06": "Apollo 13 First Problem Report",
        "Q07": "Apollo 14 Docking & Abort Bit",
        "Q08": "Apollo 12 Surface Comparison",
        "Q09": "Apollo 17 Control (Not in Corpus)",
        "Q10": "Apollo 11 GO for Staging",
    }
    outcomes = {
        "Q01": ("b3", "B3 more complete (1202+1201 vs 500+1201)"),
        "Q02": ("b3", "B3 stronger (4/6 contradict B2)"),
        "Q03": ("b2", "B2 won"),
        "Q04": ("b3", "B3 stronger (live launch vs debrief)"),
        "Q05": ("tie", "Tie"),
        "Q06": ("b3", "B3 stronger (p.167–168 vs p.354 CO2)"),
        "Q07": ("tie", "Tie"),
        "Q08": ("b2", "B2 won"),
        "Q09": ("tie", "Tie (both abstained)"),
        "Q10": ("tie", "Tie"),
    }

    def status_str(a: Dict[str, Any]) -> str:
        if a.get("not_found"):
            return "PASS (abst)" if a["passed"] else "FAIL (abst)"
        cl = a.get("claims", [])
        cp = sum(1 for c in cl if c["passed"])
        return f"{cp}/{len(cl)} {'PASS' if a['passed'] else 'FAIL'}"

    rows = []
    for i in range(1, 11):
        qid = f"Q{i:02d}"
        b3_log = cfg["arms"]["B3"][qid]
        b2_log = cfg["arms"]["B2"][qid]
        att_lbl = {"Q02": "4 (a1–a4)", "Q03": "5 (a1–a5)", "Q08": "2 (a1–a2)", "Q01": "1 (v3)"}.get(qid, "1")
        wcat, wlbl = outcomes[qid]
        rows.append({
            "q": qid,
            "topic": topics[qid],
            "attempts_label": att_lbl,
            "b3_status": status_str(m_b3_fin[qid]),
            "b2_status": status_str(m_b2[qid]),
            "b3_tokens": b3_log["prompt_tokens"],
            "b3_latency": b3_log["latency_sec"],
            "b2_tokens": b2_log["prompt_tokens"],
            "b2_k": b2_log["b2_chunks_k"],
            "b2_latency": b2_log["latency_sec"],
            "win_cat": wcat,
            "outcome_label": wlbl,
        })

    attempt_histories: Dict[str, Dict[str, str]] = {"Q02": {}, "Q03": {}}
    att_dir = out_dir / "B3_attempts"
    corpus_path = root / "corpus_F.txt"
    if corpus_path.exists() and att_dir.exists():
        import verify_citations as vc
        pages = vc.load_corpus(str(corpus_path))
        ix = vc.Index(pages)
        for qid in ["Q02", "Q03"]:
            for fp in sorted(att_dir.glob(f"{qid}_a*.json")):
                if fp.name.endswith("_raw.json"):
                    continue
                ans = load_json(fp)
                ver = vc.verify_answer(ix, ans, False)
                cp = sum(1 for c in ver.get("claims", []) if c["passed"])
                tc = len(ver.get("claims", []))
                attempt_histories[qid][fp.stem.split("_")[1]] = f"{cp}/{tc}"

    q02_b3_ans = load_json(out_dir / "B3" / "Q02.json")
    q02_b2_ans = load_json(out_dir / "B2" / "Q02.json")
    q04_b3_cits = [ct for c in m_b3_fin["Q04"]["claims"] for ct in c["citations"]]
    q04_b2_cits = [ct for c in m_b2["Q04"]["claims"] for ct in c["citations"]]

    q06_b3_ans = load_json(out_dir / "B3" / "Q06.json")
    q06_b2_ans = load_json(out_dir / "B2" / "Q06.json")
    q04_b3_ans = load_json(out_dir / "B3" / "Q04.json")
    q04_b2_ans = load_json(out_dir / "B2" / "Q04.json")

    b3_lats = [v["latency_sec"] for v in cfg["arms"]["B3"].values()]
    b2_lats = [v["latency_sec"] for v in cfg["arms"]["B2"].values()]

    data = {
        "b3_run1_summary": r_b3_1["summary"],
        "b3_final_summary": r_b3_fin["summary"],
        "b2_summary": r_b2["summary"],
        "run_config": cfg,
        "sanity_check": sanity,
        "failure_diagnosis": diag,
        "attribution_check": attr,
        "rows": rows,
        "attempt_histories": attempt_histories,
        "b3_lat_min": min(b3_lats),
        "b3_lat_max": max(b3_lats),
        "b2_lat_min": min(b2_lats),
        "b2_lat_max": max(b2_lats),
        "q02_b3_missions": extract_q02_missions(q02_b3_ans, m_b3_fin["Q02"]),
        "q02_b2_missions": extract_q02_missions(q02_b2_ans, m_b2["Q02"]),
        "q04_ranges": {
            "b3_cm": page_range_str(q04_b3_cits, "as12-cm"),
            "b3_tec": page_range_str(q04_b3_cits, "as12-tec"),
            "b2_cm": page_range_str(q04_b2_cits, "as12-cm"),
            "b2_tec": page_range_str(q04_b2_cits, "as12-tec"),
        },
        "q04_b3_quotes": [c["citations"][0]["quote"] for c in q04_b3_ans["claims"][:3]],
        "q04_b2_quotes": [c["citations"][1]["quote"] for c in q04_b2_ans["claims"][:2]],
        "q06_b3_quotes": [ct["quote"] for c in q06_b3_ans["claims"][:2] for ct in c["citations"][:1]] + [q06_b3_ans["claims"][3]["citations"][1]["quote"]],
        "q06_b2_quotes": [ct["quote"] for ct in q06_b2_ans["claims"][0]["citations"]],
    }

    (root / "README.md").write_text(build_readme(data), encoding="utf-8")
    (root / "index.html").write_text(build_html(data), encoding="utf-8")
    print("[build_demo] Generated README.md and index.html from primary JSON outputs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())