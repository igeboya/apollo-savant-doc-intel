#!/usr/bin/env python3
"""verify_citations.py v3

Checks that every quote Savant cites really exists in the cited source file of corpus_F.txt,
and RESOLVES the true PDF page of the quote (the model's page number is often off).

Usage:
  pip install rapidfuzz
  python verify_citations.py --corpus corpus_F.txt --answers answers/B3/*.json --out report.json

Changes vs v1:
- Quote is searched near the cited page (+-WINDOW pages), then in the whole cited file.
  The page found by the verifier is the RESOLVED page; the model's page error is reported, not hidden.
- Optional "marker" field in a citation (e.g. "[as11-tec p.314]") is preferred over "page".
- Normalization also drops parenthetical speaker tags like (EAGLE) and GET stamps like 04 06 38 30.
- v3: short quotes (under SHORT_WORDS normalized words) are only searched near the cited page
  (+-WINDOW), with no whole-file fallback, because short radio phrases repeat across the corpus.
  Long quotes keep fuzzy 90 and the whole-file fallback.
- v3: minimums relaxed to 6 words / 30 chars / 4 letter-words (2+ letters), safe because of the window rule.
- v3: a claim needs 2 DISTINCT quotes (not one inside the other); they may sit on the same page.
- v3: claim type "recurrence" additionally needs citations from at least 2 different missions.
"""
import argparse
import glob
import json
import re
import sys
from collections import defaultdict

from rapidfuzz import fuzz

MARKER = re.compile(r"^\[(as\d\d-(?:tec|cm|lm)) p\.(\d+)\]$")
MARKER_IN_TEXT = re.compile(r"(as\d\d-(?:tec|cm|lm)) p\.(\d+)")
TAG = re.compile(r"\(\s*[A-Z][A-Z0-9 \-]{1,20}\s*\)")
GET = re.compile(r"\b\d{2} \d{2} \d{2} \d{2}\b")

MIN_WORDS = 6
MIN_CHARS = 30
MIN_ALPHA_WORDS = 4
SHORT_WORDS = 12
FUZZY_THRESHOLD = 90
WINDOW = 15
ONBOARD_SUFFIXES = ("-cm", "-lm")
CONTROL_NOT_FOUND = {"Q09"}


def load_corpus(path):
    pages = defaultdict(list)
    current = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            stripped = line.rstrip("\n")
            m = MARKER.match(stripped.strip())
            if m:
                current = (m.group(1), int(m.group(2)))
                continue
            if current is not None:
                pages[current].append(stripped)
    return {k: "\n".join(v) for k, v in pages.items()}


def check_markers(pages):
    by_file = defaultdict(list)
    for (fname, p) in pages:
        by_file[fname].append(p)
    problems = []
    for fname, nums in by_file.items():
        nums.sort()
        if nums != list(range(1, len(nums) + 1)):
            problems.append(f"{fname}: pages not sequential 1..{len(nums)}")
    return len(pages), problems


def normalize(text):
    text = re.sub(r"-[ \t]*\n[ \t]*", "", text)   # join words hyphenated at line end
    text = TAG.sub(" ", text)                      # drop speaker tags like (EAGLE)
    text = GET.sub(" ", text)                      # drop GET stamps like 04 06 38 30
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def prepare_quote(quote):
    n = normalize(quote)
    words = n.split()
    alpha = [w for w in words if w.isalpha() and len(w) >= 2]
    if len(words) < MIN_WORDS or len(n) < MIN_CHARS:
        return None, "too_short"
    if len(alpha) < MIN_ALPHA_WORDS:
        return None, "too_few_words"
    return n, None


class Index:
    def __init__(self, pages):
        self.pages = pages
        self.cache = {}
        self.by_file = defaultdict(list)
        for (f, p) in pages:
            self.by_file[f].append(p)
        for f in self.by_file:
            self.by_file[f].sort()

    def norm(self, fname, page):
        k = (fname, page)
        if k not in self.cache:
            self.cache[k] = normalize(self.pages[k]) if k in self.pages else ""
        return self.cache[k]


def score(needle, hay, exact_only=False):
    if not hay:
        return 0.0
    if needle in hay:
        return 100.0
    if exact_only:
        return 0.0
    return float(fuzz.partial_ratio(needle, hay))


def best_match(ix, fname, needle, page_list, cited, thr, exact_only):
    """Return (score, page, span) of the best match among page_list; prefers pages near `cited`."""
    best = (0.0, None, "page")
    for p in page_list:
        s = score(needle, ix.norm(fname, p), exact_only)
        if (s, -abs(p - cited)) > (best[0], -abs((best[1] or cited) - cited)):
            best = (s, p, "page")
    if best[0] >= thr:
        return best
    for p in page_list:  # quote that crosses a page break
        hay = ix.norm(fname, p) + " " + ix.norm(fname, p + 1)
        s = score(needle, hay, exact_only)
        if s > best[0]:
            best = (s, p, "span")
    return best


def verify_citation(ix, c):
    marker_txt = str(c.get("marker", ""))
    m = MARKER_IN_TEXT.search(marker_txt)
    try:
        fname = str(c.get("file") or (m.group(1) if m else "")).strip().lower()
        cited = int(m.group(2)) if (m and m.group(1) == fname) else int(c["page"])
        quote = str(c["quote"])
    except (KeyError, ValueError, TypeError):
        return {"file": str(c.get("file")), "cited_page": c.get("page"), "ok": False,
                "why": "malformed_citation", "resolved_page": None, "page_error": None}
    needle, err = prepare_quote(quote)
    out = {"file": fname, "cited_page": cited, "ok": False, "why": err,
           "resolved_page": None, "page_error": None}
    if err:
        return out
    if fname not in ix.by_file:
        out["why"] = "file_not_in_corpus"
        return out
    allp = ix.by_file[fname]
    short = len(needle.split()) < SHORT_WORDS
    thr = FUZZY_THRESHOLD
    window = [p for p in range(cited - WINDOW, cited + WINDOW + 1) if (fname, p) in ix.pages]
    s, p, span = (best_match(ix, fname, needle, window, cited, thr, False)
                  if window else (0.0, None, "page"))
    scope = "window"
    if s < thr and not short:
        s, p, span = best_match(ix, fname, needle, allp, cited, thr, False)
        scope = "file"
    out["quote_norm"] = needle
    if s >= thr and p is not None:
        out.update(ok=True, why=f"{'exact' if s == 100.0 else 'fuzzy_' + str(int(s))}_{scope}",
                   resolved_page=p, page_error=p - cited)
    else:
        out["why"] = f"no_match_{int(s)}"
    return out


def mission_of(fname):
    return fname.split("-")[0]


def verify_claim(ix, claim, strict_page):
    results = [verify_citation(ix, c) for c in claim.get("citations", [])]
    reasons = []
    if len(results) < 2:
        reasons.append("fewer_than_2_citations")
    if not all(r["ok"] for r in results):
        reasons.append("quote_failed")
    qs = [r["quote_norm"] for r in results if r["ok"]]
    distinct = len(set(qs)) >= 2 and not any(a != b and a in b for a in qs for b in qs)
    if not distinct:
        reasons.append("fewer_than_2_distinct_quotes")
    if claim.get("type") == "recurrence":
        if len({mission_of(r["file"]) for r in results if r["ok"]}) < 2:
            reasons.append("recurrence_needs_2_missions")
    if strict_page and any(r["ok"] and abs(r["page_error"]) > 1 for r in results):
        reasons.append("page_off_strict")
    if claim.get("type") == "comparison":
        onboard = [r for r in results if r["file"].endswith(ONBOARD_SUFFIXES)]
        ground = [r for r in results if r["file"].endswith("-tec")]
        if not onboard or not ground:
            reasons.append("comparison_needs_onboard_and_ground")
        elif not any(mission_of(o["file"]) == mission_of(g["file"]) for o in onboard for g in ground):
            reasons.append("comparison_missions_do_not_match")
    return {"claim_id": claim.get("id"), "passed": not reasons, "reasons": reasons, "citations": results}


def verify_answer(ix, ans, strict_page):
    qid = ans.get("question_id")
    if ans.get("not_found"):
        ok = qid in CONTROL_NOT_FOUND
        return {"question_id": qid, "not_found": True, "passed": ok, "claims": [],
                "note": "correct abstention" if ok else "unexpected not_found"}
    claims = [verify_claim(ix, c, strict_page) for c in ans.get("claims", [])]
    return {"question_id": qid, "not_found": False,
            "passed": bool(claims) and all(c["passed"] for c in claims), "claims": claims}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--answers", nargs="+", required=True, help="json files or globs")
    ap.add_argument("--out", default="report.json")
    ap.add_argument("--strict-page", action="store_true",
                    help="also require model's page within +-1 of the resolved page")
    args = ap.parse_args()

    pages = load_corpus(args.corpus)
    n, problems = check_markers(pages)
    print(f"corpus pages: {n}")
    for p in problems:
        print("MARKER PROBLEM:", p)
    ix = Index(pages)

    files = []
    for pattern in args.answers:
        files.extend(glob.glob(pattern))
    report = {"corpus_pages": n, "marker_problems": problems, "answers": []}
    tc = pc = cit = cit_ok = exact = w1 = w5 = far = 0
    for fp in sorted(files):
        with open(fp, encoding="utf-8") as f:
            try:
                ans = json.load(f)
            except json.JSONDecodeError:
                report["answers"].append({"file": fp, "passed": False, "note": "invalid_json"})
                continue
        r = verify_answer(ix, ans, args.strict_page)
        r["file"] = fp
        report["answers"].append(r)
        for c in r.get("claims", []):
            tc += 1
            pc += 1 if c["passed"] else 0
            for ct in c["citations"]:
                cit += 1
                if ct["ok"]:
                    cit_ok += 1
                    e = abs(ct["page_error"])
                    exact += e == 0
                    w1 += e <= 1
                    w5 += e <= 5
                    far += e > 15
    report["summary"] = {
        "answers": len(report["answers"]),
        "answers_passed": sum(1 for a in report["answers"] if a.get("passed")),
        "claims": tc, "claims_passed": pc,
        "citations": cit, "citations_quote_found": cit_ok,
        "model_page_exact": exact, "model_page_within_1": w1,
        "model_page_within_5": w5, "model_page_far_over_15": far,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(json.dumps(report["summary"], indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
