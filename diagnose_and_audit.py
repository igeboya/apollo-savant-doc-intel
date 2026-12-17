#!/usr/bin/env python3
"""
diagnose_and_audit.py - QC Round 2 script per Claude's instructions:
1. Full 9-file failure diagnosis across ALL failed citations in answers/B3_attempts/
   using the exact same normalize() and FUZZY_THRESHOLD (90) as verify_citations.py v3.
   Classes:
     - exists_other_file (score >= 90 in another corpus file; records same_mission)
     - exists_same_file_far (score >= 90 in cited file, abs(found_page - cited_page) > 15)
     - not_found_anywhere (score < 90 in all 9 files; sub_class: multi_turn_joined / ocr_fixed / other)
2. Strict per-claim attribution audit across ALL final B3 claims mentioning
   CDR/CMP/LMP/CC/Capcom/commander/pilot or GET timestamps.
   Statuses:
     - clean (exact canonical speaker code and/or exact GET digits matched on line)
     - ocr_repaired (OCR-corrupted speaker code or GET digits matched via pattern tolerance)
     - unreadable (no readable speaker code/GET on matched line(s))
     - mismatch (readable speaker code/GET contradicts claim)
   Set-level role note included explicitly.
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import verify_citations as vc

CLAIM_ROLE_RE = re.compile(
    r"\b(CDR|CMP|LMP|CC|Capcom|commander|lunar module pilot|command module pilot)\b",
    re.IGNORECASE,
)
CLAIM_GET_RE = re.compile(r"\b(\d{2}:\d{2}:\d{2}(?::\d{2})?)\b")
LINE_PREFIX_RE = re.compile(r"^\s*([0-9A-Za-z_]{1,3}\s+[0-9A-Za-z_]{1,3}\s+[0-9A-Za-z_]{1,3}\s+[0-9A-Za-z_]{1,3})\s+([^\s]{1,12})\s+(.*)$")
CANONICAL_GET_RE = re.compile(r"^\d{2}\s+\d{2}\s+\d{2}\s+\d{2}$")
CANONICAL_SPEAKERS = {"CDR", "CMP", "LMP", "CC", "SC", "CAPCOM", "HORNET", "DECA"}


def mission_of(fname: str) -> str:
    return fname.split("-")[0] if fname else ""


def norm_role_token(tok: str) -> str:
    t = tok.strip().lower()
    if t in ("cdr", "commander"):
        return "CDR"
    if t in ("cmp", "command module pilot"):
        return "CMP"
    if t in ("lmp", "lunar module pilot"):
        return "LMP"
    if t in ("cc", "capcom"):
        return "CC"
    return tok.upper()


def classify_not_found(ix: vc.Index, fname: str, best_p: Optional[int], raw_quote: str, best_s: float) -> str:
    if not fname or best_p is None or best_s < 60.0:
        return "other"
    page_text = ix.pages.get((fname, best_p), "")
    lines = [ln for ln in page_text.splitlines() if ln.strip()]
    needle = vc.normalize(raw_quote)
    raw_words = set(re.findall(r"[a-z0-9]{3,}", raw_quote.lower()))
    page_words = set(re.findall(r"[a-z0-9]{3,}", page_text.lower()))
    overlap = len(raw_words & page_words) / max(1, len(raw_words))

    turns: List[str] = []
    cur: List[str] = []
    for ln in lines:
        if re.match(r"^\s*\d{2}\s+\d{2}", ln):
            if cur:
                turns.append(" ".join(cur))
            cur = [ln]
        else:
            cur.append(ln)
    if cur:
        turns.append(" ".join(cur))
    best_turn_s = max((vc.score(needle, vc.normalize(t), False) for t in turns), default=0.0)

    if best_s >= 72.0 and best_s - best_turn_s >= 8.0 and len(turns) >= 2:
        return "multi_turn_joined"
    if overlap >= 0.65:
        return "ocr_fixed"
    return "other"


def search_all_files(ix: vc.Index, needle: str, cited_file: str, cited_page: int) -> Tuple[str, Optional[str], Optional[int], float, bool]:
    thr = float(vc.FUZZY_THRESHOLD)
    # 1. Check cited file first (whole file) to catch same-file far matches
    same_best_s, same_best_p = 0.0, None
    if cited_file in ix.by_file:
        for p in ix.by_file[cited_file]:
            s = vc.score(needle, ix.norm(cited_file, p), False)
            if s > same_best_s:
                same_best_s, same_best_p = s, p
        if same_best_s < thr:
            # Check page spans inside cited file
            for p in ix.by_file[cited_file]:
                hay = ix.norm(cited_file, p) + " " + ix.norm(cited_file, p + 1)
                s = vc.score(needle, hay, False)
                if s > same_best_s:
                    same_best_s, same_best_p = s, p

    # 2. Search ALL other files
    other_best_s, other_best_f, other_best_p = 0.0, None, None
    for f in sorted(ix.by_file.keys()):
        if f == cited_file:
            continue
        for p in ix.by_file[f]:
            s = vc.score(needle, ix.norm(f, p), False)
            if s > other_best_s:
                other_best_s, other_best_f, other_best_p = s, f, p
        if other_best_s == 100.0:
            break

    # If not found >= thr in other files individually, also check page breaks of best candidate files
    if other_best_s < thr:
        for f in sorted(ix.by_file.keys()):
            if f == cited_file:
                continue
            for p in ix.by_file[f]:
                hay = ix.norm(f, p) + " " + ix.norm(f, p + 1)
                s = vc.score(needle, hay, False)
                if s > other_best_s:
                    other_best_s, other_best_f, other_best_p = s, f, p
            if other_best_s >= thr:
                break

    if same_best_s >= thr and same_best_p is not None and abs(same_best_p - cited_page) > vc.WINDOW:
        return "exists_same_file_far", cited_file, same_best_p, round(same_best_s, 1), True

    if other_best_s >= thr and other_best_f is not None and other_best_p is not None:
        return "exists_other_file", other_best_f, other_best_p, round(other_best_s, 1), (mission_of(other_best_f) == mission_of(cited_file))

    if same_best_s >= thr and same_best_p is not None:
        # Short quote within window that might have matched only via fuzzy/span check
        return "exists_same_file_near", cited_file, same_best_p, round(same_best_s, 1), True

    # Best overall below threshold
    if other_best_s > same_best_s:
        return "not_found_anywhere", other_best_f, other_best_p, round(other_best_s, 1), (mission_of(other_best_f or "") == mission_of(cited_file))
    return "not_found_anywhere", cited_file, same_best_p, round(same_best_s, 1), True


def run_failure_diagnosis(ix: vc.Index, out_dir: Path) -> Dict[str, Any]:
    att_dir = out_dir / "B3_attempts"
    counts = {
        "exists_other_file": 0,
        "exists_same_file_far": 0,
        "exists_same_file_near": 0,
        "not_found_anywhere": 0,
    }
    other_file_mission = {"same_mission": 0, "different_mission": 0}
    nf_sub = {"multi_turn_joined": 0, "ocr_fixed": 0, "other": 0}
    items: List[Dict[str, Any]] = []

    for fp in sorted(att_dir.glob("Q*_a*.json")):
        if fp.name.endswith("_raw.json"):
            continue
        ans = json.loads(fp.read_text(encoding="utf-8"))
        if ans.get("not_found") or "claims" not in ans:
            continue
        ver = vc.verify_answer(ix, ans, False)
        for claim, vclaim in zip(ans.get("claims", []), ver.get("claims", [])):
            for raw_ct, v_ct in zip(claim.get("citations", []), vclaim.get("citations", [])):
                if v_ct.get("ok"):
                    continue
                fname = str(v_ct.get("file", "")).strip().lower()
                cited_page = int(v_ct.get("cited_page") or 0)
                quote = str(raw_ct.get("quote", ""))
                needle = vc.normalize(quote)
                cls, found_f, found_p, best_s, same_m = search_all_files(ix, needle, fname, cited_page)
                counts[cls] += 1
                sub_class = None
                if cls == "exists_other_file":
                    other_file_mission["same_mission" if same_m else "different_mission"] += 1
                elif cls == "not_found_anywhere":
                    sub_class = classify_not_found(ix, found_f or "", found_p, quote, best_s)
                    nf_sub[sub_class] += 1
                items.append({
                    "source_file": fp.name,
                    "claim_id": claim.get("id"),
                    "cited_file": fname,
                    "cited_page": cited_page,
                    "verifier_why": v_ct.get("why"),
                    "quote": quote,
                    "classification": cls,
                    "sub_class": sub_class,
                    "best_match_file": found_f,
                    "best_match_page": found_p,
                    "best_match_score": best_s,
                    "same_mission": same_m if cls == "exists_other_file" else None,
                })

    report = {
        "search_scope": "all_9_corpus_files",
        "fuzzy_threshold": vc.FUZZY_THRESHOLD,
        "total_failed_citations": len(items),
        "class_counts": counts,
        "exists_other_file_breakdown": other_file_mission,
        "not_found_anywhere_subclasses": nf_sub,
        "items": items,
    }
    (out_dir / "failure_diagnosis.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("[diagnosis] class_counts:", json.dumps(counts))
    print("[diagnosis] exists_other_file_breakdown:", json.dumps(other_file_mission))
    print("[diagnosis] not_found_anywhere_subclasses:", json.dumps(nf_sub))
    return report


def fuzzy_speaker_match(raw_code: str) -> Tuple[Optional[str], bool]:
    """Return (canonical_role, is_ocr_repaired)."""
    c = raw_code.strip().upper().rstrip(".:;,")
    # Normalize spacecraft-suffixed speaker codes like LMP-LM, CDR-CM, CMP-CSM
    c = re.sub(r"-(?:LM|CM|CSM)$", "", c)
    if c in CANONICAL_SPEAKERS:
        return c, False
    # Common OCR corruptions for CMP, CDR, LMP, CC
    if re.match(r"^CM[A-Z0-9°|!lI]{1,2}$", c) or c in ("CMP", "CMI", "CM1", "CML", "CM°", "CWP", "OMP"):
        return "CMP", True
    if re.match(r"^CD[A-Z0-9°|!lI]$", c) or c in ("COR", "C0R", "CPR", "CDR"):
        return "CDR", True
    if re.match(r"^L[MA1I_][P0-9°|!lI]$", c) or c in ("IA_P", "LWP", "IMP", "LNP", "LMD"):
        return "LMP", True
    if c in ("CC", "CG", "CO", "EC", "0C"):
        return "CC", True
    return None, False


def find_quote_lines(page_text: str, quote: str) -> List[str]:
    needle_words = [w for w in vc.normalize(quote).split() if len(w) >= 3][:6]
    if not needle_words:
        return []
    hits = []
    for ln in page_text.splitlines():
        nln = vc.normalize(ln)
        if sum(1 for w in needle_words if w in nln) >= min(3, len(needle_words)):
            hits.append(ln.strip())
    return hits


def run_attribution_audit(ix: vc.Index, out_dir: Path) -> Dict[str, Any]:
    counts = {"clean": 0, "ocr_repaired": 0, "unreadable": 0, "mismatch": 0}
    claims_out: List[Dict[str, Any]] = []

    for qid in [f"Q{i:02d}" for i in range(1, 11)]:
        fp = out_dir / "B3" / f"{qid}.json"
        if not fp.exists():
            continue
        ans = json.loads(fp.read_text(encoding="utf-8"))
        if ans.get("not_found"):
            continue
        ver = vc.verify_answer(ix, ans, False)
        for claim, vclaim in zip(ans.get("claims", []), ver.get("claims", [])):
            ctext = claim.get("text", "")
            raw_roles = CLAIM_ROLE_RE.findall(ctext)
            claim_roles = sorted({norm_role_token(r) for r in raw_roles})
            claim_gets = CLAIM_GET_RE.findall(ctext)
            if not claim_roles and not claim_gets:
                continue

            exact_speakers = set()
            repaired_speakers = set()
            exact_gets = set()
            repaired_gets = set()
            raw_codes_seen = []
            raw_gets_seen = []
            evidence = []

            for raw_ct, v_ct in zip(claim.get("citations", []), vclaim.get("citations", [])):
                if not v_ct.get("ok"):
                    continue
                fname = v_ct["file"]
                rpage = v_ct["resolved_page"]
                ptext = ix.pages.get((fname, rpage), "")
                lines = find_quote_lines(ptext, raw_ct.get("quote", ""))
                line_details = []
                for ln in lines:
                    m = LINE_PREFIX_RE.match(ln)
                    if m:
                        g_raw, s_raw = m.group(1), m.group(2)
                        raw_gets_seen.append(g_raw)
                        raw_codes_seen.append(s_raw)
                        g_norm = re.sub(r"\s+", ":", g_raw.strip())
                        if CANONICAL_GET_RE.match(g_raw.strip()):
                            exact_gets.add(g_norm)
                        else:
                            repaired_gets.add(g_norm)
                        canon_s, is_rep = fuzzy_speaker_match(s_raw)
                        if canon_s:
                            if is_rep:
                                repaired_speakers.add(canon_s)
                            else:
                                exact_speakers.add(canon_s)
                        line_details.append({"line": ln[:120], "raw_get": g_raw, "raw_speaker": s_raw, "canon_speaker": canon_s, "ocr_repaired": is_rep or not bool(CANONICAL_GET_RE.match(g_raw.strip()))})
                    else:
                        # Line without clean prefix (continuation or heavy OCR)
                        sp_m = re.search(r"\b(CDR|CMP|LMP|CC|SC)\b", ln)
                        if sp_m:
                            exact_speakers.add(sp_m.group(1))
                        line_details.append({"line": ln[:120], "raw_get": None, "raw_speaker": sp_m.group(1) if sp_m else None, "canon_speaker": sp_m.group(1) if sp_m else None, "ocr_repaired": False})
                evidence.append({"file": fname, "resolved_page": rpage, "matched_lines": line_details[:3]})

            # Set-level status determination
            all_known_speakers = exact_speakers | repaired_speakers
            role_clean = all(r in exact_speakers for r in claim_roles) if claim_roles else True
            role_any = all(r in all_known_speakers for r in claim_roles) if claim_roles else True

            get_clean = True
            get_repaired = False
            if claim_gets:
                # Check if claimed GETs appear cleanly or as corrupted tokens
                exact_hits = sum(1 for g in claim_gets if g in exact_gets)
                if exact_hits == len(claim_gets):
                    get_clean = True
                elif repaired_gets or exact_hits < len(claim_gets):
                    get_clean = False
                    # Check if any raw GET has OCR alpha characters like B8, O0, l, etc.
                    if any(re.search(r"[A-Za-z_]", rg) for rg in raw_gets_seen):
                        get_repaired = True

            if claim_roles and not role_any:
                if not all_known_speakers:
                    status = "unreadable"
                else:
                    status = "mismatch"
            elif role_clean and get_clean:
                status = "clean"
            elif (role_any and not role_clean) or get_repaired:
                status = "ocr_repaired"
            else:
                status = "unreadable" if (not exact_gets and claim_gets) else "mismatch"

            counts[status] += 1
            claims_out.append({
                "question_id": qid,
                "claim_id": claim.get("id"),
                "roles_in_claim": claim_roles,
                "gets_in_claim": claim_gets,
                "corpus_speakers_exact": sorted(exact_speakers),
                "corpus_speakers_ocr_repaired": sorted(repaired_speakers),
                "corpus_gets_exact": sorted(exact_gets),
                "corpus_gets_ocr_repaired": sorted(repaired_gets),
                "raw_speaker_codes_seen": sorted(set(raw_codes_seen)),
                "status": status,
                "evidence": evidence,
            })

    report = {
        "note": "Role verification is set-level (whether the claimed role appears among the speaker codes of matched corpus lines), not exact quote-to-role mapping. Speaker roles and GET times in claim prose are NOT verified by verify_citations.py.",
        "total_claims_checked": len(claims_out),
        "summary": counts,
        "claims": claims_out,
    }
    (out_dir / "attribution_check.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("[attribution] total:", len(claims_out), "summary:", json.dumps(counts))
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", default="corpus_F.txt")
    ap.add_argument("--out-dir", default="answers")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    pages = vc.load_corpus(args.corpus)
    ix = vc.Index(pages)

    run_failure_diagnosis(ix, out_dir)
    run_attribution_audit(ix, out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())