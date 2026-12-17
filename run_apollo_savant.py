#!/usr/bin/env python3
"""
run_apollo_savant.py - Step 0 (sanity check), Step 1 (Q10 calibration),
and Step 2 (B3 / B2 / B1) for Entry 2: Apollo Mission Transcripts.
SAFETY: Defaults to --dry-run (0 API calls). Pass --execute to send live requests.
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

DEFAULT_BASE_URL = "https://api.subq.ai/v1/chat/completions"
DEFAULT_MODEL = "subq-savant-1.4"
CONTEXT_LIMIT = 4_194_304
CALIBRATION_THRESHOLD = int(0.97 * CONTEXT_LIMIT)  # ~4,068,475
CHARS_PER_TOKEN_EST = 2.85  # Calibrated from corpus_F.txt (9.63M chars / 3.38M prompt_tokens)

MARKER_RE = re.compile(r"^\[(as\d\d-(?:tec|cm|lm)) p\.(\d+)\]$")

APOLLO_SYSTEM_PROMPT = (
    "You answer questions using ONLY the Apollo mission transcript corpus provided in this context.\n"
    "The corpus is OCR text and contains errors. Do not use outside knowledge.\n\n"
    "Every factual claim must be supported by at least TWO distinct, non-overlapping verbatim quotes. They may come from the same page. Never cite a page you are unsure about; copy the marker line instead.\n"
    "Each citation has fields: \"file\", \"marker\", \"page\", \"quote\".\n"
    "- \"marker\" = copy EXACTLY the page marker line, e.g. [as11-tec p.314], that appears closest ABOVE the quote. "
    "Never use \"Page N\" header numbers. Do not estimate or count pages.\n"
    "- \"page\" = the integer from that marker.\n"
    "- Each quote must be ONE contiguous utterance from a single speaker turn, 8 to 40 words. "
    "Never join lines from different speaker turns into one quote. If you need several turns, make separate citations.\n"
    "- Copy the text exactly as it appears, including OCR errors. Do not fix spelling or OCR garbage. "
    "If a passage has too much garbage (underscores, broken words), choose a cleaner passage instead.\n"
    "- Do not include speaker tags like (EAGLE) or mission clock times in quotes.\n"
    "- Minimum quote length is 8 words.\n"
    'If the corpus does not contain the answer, say so and set "not_found": true. Never guess.\n'
    "Use type recurrence for a claim that something happened again in another mission; it needs quotes from at least two different missions.\n"
    "For comparison questions (onboard vs air-to-ground), one quote must come from an onboard file\n"
    "(as11-cm, as12-cm, as12-lm) and one from the matching air-to-ground file (as11-tec, as12-tec).\n"
    "Return valid JSON only, no markdown fences."
)

OUTPUT_SCHEMA_HINT = (
    "Return ONLY a single valid JSON object matching this exact schema:\n"
    '{\n'
    '  "question_id": "Q01",\n'
    '  "answer": "short prose answer",\n'
    '  "not_found": false,\n'
    '  "claims": [\n'
    '    {\n'
    '      "id": "c1",\n'
    '      "text": "one factual claim",\n'
    '      "type": "single | comparison | recurrence",\n'
    '      "citations": [\n'
    '        {"file": "as11-tec", "marker": "[as11-tec p.314]", "page": 314, "quote": "one contiguous speaker utterance 8 to 40 words"},\n'
    '        {"file": "as11-tec", "marker": "[as11-tec p.316]", "page": 316, "quote": "one contiguous speaker utterance 8 to 40 words"}\n'
    '      ]\n'
    '    }\n'
    '  ]\n'
    '}\n'
    'Set claim "type" to "single", "comparison" (onboard vs air-to-ground), or "recurrence" (cross-mission recurrence with quotes from >=2 different missions).'
)


def load_api_key() -> str:
    key = os.environ.get("SUBQ_API_KEY", "").strip()
    if key:
        return key
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("SUBQ_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def parse_apollo_questions(md_path: str) -> List[Dict[str, str]]:
    questions: List[Dict[str, str]] = []
    pat = re.compile(r"^\*\*(Q\d{2})\s*\(([^)]+)\)\.\*\*\s*(.+)$")
    with open(md_path, "r", encoding="utf-8") as f:
        for line in f:
            m = pat.match(line.strip())
            if m:
                questions.append({
                    "id": m.group(1),
                    "meta": m.group(2),
                    "question": m.group(3).strip(),
                })
    return questions


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_sanity_check(corpus_path: Path, out_dir: Path) -> Dict[str, Any]:
    by_file: Dict[str, List[int]] = defaultdict(list)
    total_lines = 0
    with corpus_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            total_lines += 1
            m = MARKER_RE.match(line.strip())
            if m:
                by_file[m.group(1)].append(int(m.group(2)))

    total_markers = sum(len(v) for v in by_file.values())
    problems: List[str] = []
    file_counts: Dict[str, int] = {}
    for fname in sorted(by_file.keys()):
        nums = sorted(by_file[fname])
        file_counts[fname] = len(nums)
        if nums != list(range(1, len(nums) + 1)):
            problems.append(f"{fname}: pages not sequential 1..{len(nums)}")

    digest = sha256_file(corpus_path)
    result = {
        "corpus_path": str(corpus_path),
        "sha256": digest,
        "bytes": corpus_path.stat().st_size,
        "lines": total_lines,
        "total_markers": total_markers,
        "file_counts": file_counts,
        "problems": problems,
        "passed": (total_markers == 6958 and not problems),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sanity_check.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"[sanity] sha256={digest}")
    print(f"[sanity] total_markers={total_markers} (expected 6958), files={len(file_counts)}, problems={len(problems)}")
    for fn, cnt in file_counts.items():
        print(f"  {fn}: {cnt} pages")
    if problems:
        for pr in problems:
            print(f"  PROBLEM: {pr}")
    return result


def drop_as10_tec(corpus_path: Path, out_path: Path) -> None:
    """Remove all lines from [as10-tec p.1] up to before the next file marker."""
    kept: List[str] = []
    skipping = False
    with corpus_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = MARKER_RE.match(line.strip())
            if m:
                fname = m.group(1)
                if fname == "as10-tec":
                    skipping = True
                    continue
                else:
                    skipping = False
            if not skipping:
                kept.append(line)
    out_path.write_text("".join(kept), encoding="utf-8")
    print(f"[drop-as10] Wrote {out_path} ({out_path.stat().st_size:,} bytes)")


def extract_json_payload(raw_text: str) -> Any:
    s = raw_text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", s)
    if m:
        s = m.group(1).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        for opener, closer in [("{", "}"), ("[", "]")]:
            i = s.find(opener)
            j = s.rfind(closer)
            if i != -1 and j > i:
                try:
                    return json.loads(s[i: j + 1])
                except json.JSONDecodeError:
                    pass
        raise


def call_savant(
    base_url: str,
    api_key: str,
    model: str,
    messages: List[Dict[str, str]],
    timeout_sec: int = 1800,
    max_retries: int = 3,
) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
    }

    last_err = None
    for attempt in range(1, max_retries + 1):
        t0 = time.time()
        try:
            resp = requests.post(
                base_url, headers=headers, json=payload, timeout=(30, timeout_sec), stream=True
            )
            if resp.status_code == 200:
                content_parts: List[str] = []
                reasoning_parts: List[str] = []
                usage: Dict[str, Any] = {}
                finish_reason: Optional[str] = None
                ttft_sec: Optional[float] = None
                chunks = 0
                for raw_line in resp.iter_lines(decode_unicode=True):
                    if not raw_line:
                        continue
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    chunks += 1
                    if ttft_sec is None:
                        ttft_sec = round(time.time() - t0, 3)
                    if chunks % 50 == 0:
                        print(".", end="", flush=True)
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    choices = chunk.get("choices") or []
                    if choices:
                        if choices[0].get("finish_reason"):
                            finish_reason = choices[0]["finish_reason"]
                        delta = choices[0].get("delta") or {}
                        if delta.get("content"):
                            content_parts.append(delta["content"])
                        if delta.get("reasoning"):
                            reasoning_parts.append(delta["reasoning"])
                if chunks >= 50:
                    print("", flush=True)
                latency = round(time.time() - t0, 3)
                return {
                    "ok": True,
                    "status_code": 200,
                    "latency_sec": latency,
                    "ttft_sec": ttft_sec,
                    "finish_reason": finish_reason,
                    "usage": usage,
                    "content": "".join(content_parts),
                    "reasoning_chars": sum(len(x) for x in reasoning_parts),
                    "stream_chunks": chunks,
                }
            latency = round(time.time() - t0, 3)
            last_err = f"HTTP {resp.status_code}: {resp.text[:400]}"
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                wait = min(60, 5 * attempt)
                print(f"  [retry {attempt}/{max_retries}] {last_err} -> sleeping {wait}s")
                time.sleep(wait)
                continue
            return {"ok": False, "status_code": resp.status_code, "latency_sec": latency, "error": last_err}
        except Exception as exc:
            latency = round(time.time() - t0, 3)
            last_err = str(exc)
            if attempt < max_retries:
                wait = min(60, 5 * attempt)
                print(f"  [retry {attempt}/{max_retries}] {last_err} -> sleeping {wait}s")
                time.sleep(wait)
                continue
            return {"ok": False, "status_code": 0, "latency_sec": latency, "error": last_err}
    return {"ok": False, "status_code": 0, "latency_sec": 0.0, "error": str(last_err)}


def load_pages_list(corpus_path: Path) -> List[Dict[str, Any]]:
    pages: List[Dict[str, Any]] = []
    cur_file = None
    cur_page = None
    buf: List[str] = []
    with corpus_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = MARKER_RE.match(line.strip())
            if m:
                if cur_file is not None:
                    pages.append({"file": cur_file, "page": cur_page, "text": "\n".join(buf)})
                cur_file = m.group(1)
                cur_page = int(m.group(2))
                buf = [line.rstrip("\n")]
            elif cur_file is not None:
                buf.append(line.rstrip("\n"))
    if cur_file is not None:
        pages.append({"file": cur_file, "page": cur_page, "text": "\n".join(buf)})
    return pages


def build_bm25_index(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    N = len(pages)
    doc_tf = []
    doc_len = []
    df: Counter = Counter()
    for p in pages:
        toks = re.findall(r"[a-z0-9]{2,}", p["text"].lower())
        tf = Counter(toks)
        doc_tf.append(tf)
        doc_len.append(len(toks))
        for t in tf:
            df[t] += 1
    avgdl = sum(doc_len) / N if N else 1.0
    return {"N": N, "doc_tf": doc_tf, "doc_len": doc_len, "df": df, "avgdl": avgdl}


def bm25_retrieve_budget(
    pages: List[Dict[str, Any]],
    bm25_idx: Dict[str, Any],
    query: str,
    target_tokens: int = 150_000,
    max_k: int = 450,
) -> Tuple[List[Dict[str, Any]], int]:
    """Retrieve page-bounded chunks [asXX-yyy p.N] up to target_tokens (fair 100k-200k B2 budget)."""
    q_toks = re.findall(r"[a-z0-9]{2,}", query.lower())
    N = bm25_idx["N"]
    doc_tf = bm25_idx["doc_tf"]
    doc_len = bm25_idx["doc_len"]
    df = bm25_idx["df"]
    avgdl = bm25_idx["avgdl"]

    scores: Dict[int, float] = defaultdict(float)
    for q in q_toks:
        if q not in df:
            continue
        idf = math.log((N - df[q] + 0.5) / (df[q] + 0.5) + 1.0)
        for i in range(N):
            tf = doc_tf[i].get(q, 0)
            if tf == 0:
                continue
            denom = tf + 1.5 * (1.0 - 0.75 + 0.75 * (doc_len[i] / avgdl))
            scores[i] += idf * (tf * 2.5) / denom

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    selected: List[Dict[str, Any]] = []
    est_tokens = 0
    for idx, _ in ranked[:max_k]:
        page = pages[idx]
        p_tokens = max(1, int(len(page["text"]) / CHARS_PER_TOKEN_EST))
        if selected and est_tokens + p_tokens > target_tokens:
            break
        selected.append(page)
        est_tokens += p_tokens
    return selected, est_tokens


def save_run_config(corpus_path: Path, out_dir: Path, model: str, b2_target_tokens: int) -> None:
    cfg: Dict[str, Any] = {
        "model": model,
        "temperature": "omitted (API default 1)",
        "max_tokens": "omitted (unbounded)",
        "system_prompt_sha256": sha256_text(APOLLO_SYSTEM_PROMPT),
        "corpus_file": str(corpus_path),
        "corpus_sha256": sha256_file(corpus_path),
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "b2_params": {
            "chunk_boundary": "1 PDF page per [asXX-yyy p.N] marker",
            "target_context_tokens": b2_target_tokens,
            "chars_per_token_est": CHARS_PER_TOKEN_EST,
        },
        "arms": {},
    }
    for arm_name in ["B3", "B2", "B1"]:
        raw_dir = out_dir / f"{arm_name}_raw"
        if not raw_dir.exists():
            continue
        arm_logs: Dict[str, Any] = {}
        for fp in sorted(raw_dir.glob("Q*.json")):
            try:
                d = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
            u = d.get("usage") or {}
            entry: Dict[str, Any] = {
                "ok": d.get("ok"),
                "prompt_tokens": u.get("prompt_tokens"),
                "completion_tokens": u.get("completion_tokens"),
                "latency_sec": d.get("latency_sec"),
            }
            if arm_name == "B2" and "b2_chunks_k" in d:
                entry["b2_chunks_k"] = d.get("b2_chunks_k")
                entry["b2_est_tokens"] = d.get("b2_est_tokens")
            arm_logs[fp.stem] = entry
        if arm_logs:
            cfg["arms"][arm_name] = arm_logs

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run_config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[config] Updated {out_dir / 'run_config.json'}")


def run_calibration(args, api_key: str, questions: List[Dict[str, str]], out_dir: Path) -> int:
    q10 = next((q for q in questions if q["id"] == "Q10"), None)
    if not q10:
        print("[error] Q10 not found in questions_apollo.md")
        return 1
    corpus_text = Path(args.corpus).read_text(encoding="utf-8", errors="replace")
    user_prompt = (
        f"CORPUS:\n{corpus_text}\n\n"
        f"QUESTION ({q10['id']}): {q10['question']}\n\n"
        f"{OUTPUT_SCHEMA_HINT}"
    )
    if not args.execute:
        print(f"[dry-run][CALIBRATE] Q10 full-corpus call, prompt chars={len(user_prompt):,}")
        return 0

    print(f"[exec][CALIBRATE] Sending Q10 with {args.corpus} to {args.model}...")
    res = call_savant(
        args.base_url, api_key, args.model,
        [{"role": "system", "content": APOLLO_SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}],
        timeout_sec=args.timeout,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    cal_path = out_dir / "calibration_q10.json"
    cal_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    if not res.get("ok"):
        print(f"[error][CALIBRATE] Failed: {res.get('error')}")
        return 1

    usage = res.get("usage") or {}
    pt = int(usage.get("prompt_tokens", 0) or 0)
    ct = int(usage.get("completion_tokens", 0) or 0)
    print(f"[CALIBRATE] prompt_tokens={pt:,}, completion_tokens={ct:,}, latency={res.get('latency_sec')}s")
    if pt + 60_000 > CALIBRATION_THRESHOLD:
        print(
            f"[ALERT][CALIBRATE] prompt_tokens + 60,000 ({pt + 60_000:,}) > 0.97 * 4,194,304 ({CALIBRATION_THRESHOLD:,}).\n"
            "  Per HANDOVER Step 1: run with --drop-as10 to create corpus_F_no10.txt and recalibrate!"
        )
        return 2
    print(f"[PASS][CALIBRATE] Fits safely inside 4M window (headroom={CONTEXT_LIMIT - pt:,} tokens).")
    return 0


def run_arm(args, api_key: str, questions: List[Dict[str, str]], out_dir: Path) -> int:
    arm_upper = args.arm.upper()
    ans_dir = out_dir / arm_upper
    raw_dir = out_dir / f"{arm_upper}_raw"
    ans_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    corpus_path = Path(args.corpus)
    if args.arm == "b3":
        corpus_text = corpus_path.read_text(encoding="utf-8", errors="replace")
        pages: List[Dict[str, Any]] = []
        bm25_idx = None
    else:
        corpus_text = ""
        pages = load_pages_list(corpus_path)
        bm25_idx = build_bm25_index(pages) if args.arm == "b2" else None

    only_set = {x.strip().upper() for x in args.only_qid.split(",") if x.strip()} if args.only_qid else None
    target_questions = [q for q in questions if not only_set or q["id"].upper() in only_set]

    for idx_q, q in enumerate(target_questions, 1):
        qid = q["id"]
        b2_k = None
        b2_est_tokens = None
        if args.arm == "b3":
            ctx = corpus_text
        elif args.arm == "b2":
            hits, b2_est_tokens = bm25_retrieve_budget(
                pages, bm25_idx, q["question"], target_tokens=args.b2_target_tokens
            )
            b2_k = len(hits)
            ctx = "\n\n".join(h["text"] for h in hits)
        else:
            ctx = "\n\n".join(p["text"] for p in pages[:1500])

        user_prompt = (
            f"CORPUS:\n{ctx}\n\n"
            f"QUESTION ({qid}): {q['question']}\n\n"
            f"{OUTPUT_SCHEMA_HINT}"
        )
        if not args.execute:
            extra = f", b2_k={b2_k} pages, est_tokens={b2_est_tokens:,}" if args.arm == "b2" else ""
            print(f"[dry-run][{arm_upper}] ({idx_q}/{len(target_questions)}) {qid}: prompt chars={len(user_prompt):,}{extra}")
            continue

        raw_path = raw_dir / f"{qid}.json"
        ans_path = ans_dir / f"{qid}.json"
        cached_ok = raw_path.exists() and json.loads(raw_path.read_text(encoding="utf-8")).get("ok") is True
        if cached_ok and not args.overwrite:
            print(f"[skip][{arm_upper}] {qid} already succeeded.")
            res = json.loads(raw_path.read_text(encoding="utf-8"))
        else:
            extra = f" (b2_k={b2_k} pages, est_tokens={b2_est_tokens:,})" if args.arm == "b2" else ""
            print(f"[exec][{arm_upper}] ({idx_q}/{len(target_questions)}) Sending {qid}{extra}...")
            res = call_savant(
                args.base_url, api_key, args.model,
                [{"role": "system", "content": APOLLO_SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}],
                timeout_sec=args.timeout,
            )
            if args.arm == "b2":
                res["b2_chunks_k"] = b2_k
                res["b2_est_tokens"] = b2_est_tokens
            raw_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
            if args.sleep > 0:
                time.sleep(args.sleep)

        if not res.get("ok"):
            print(f"[error][{arm_upper}] {qid} failed: {res.get('error')}")
            continue
        try:
            parsed = extract_json_payload(res["content"])
            if isinstance(parsed, list):
                parsed = parsed[0] if parsed else {}
            parsed["question_id"] = qid
            ans_path.write_text(json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            print(f"[parse_error][{arm_upper}] {qid}: {exc}")
            ans_path.write_text(json.dumps({"question_id": qid, "parse_error": str(exc), "raw": res["content"]}, indent=2), encoding="utf-8")

    if args.execute:
        save_run_config(corpus_path, out_dir, args.model, args.b2_target_tokens)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Apollo Mission Transcripts runner (dry-run default)")
    parser.add_argument("--corpus", required=True, help="Path to corpus_F.txt")
    parser.add_argument("--questions", default="questions_apollo.md")
    parser.add_argument("--out-dir", default="answers")
    parser.add_argument("--sanity-check", action="store_true", help="Step 0: verify 6,958 markers and SHA256")
    parser.add_argument("--drop-as10", default="", help="Write corpus without as10-tec to this path")
    parser.add_argument("--calibrate", action="store_true", help="Step 1: run Q10 calibration")
    parser.add_argument("--arm", choices=["b3", "b2", "b1"], default=None)
    parser.add_argument("--only-qid", default="", help="Comma-separated question IDs to run, e.g. Q01")
    parser.add_argument("--b2-target-tokens", type=int, default=150_000, help="Target token budget for B2 (100k-200k)")
    parser.add_argument("--export-config", action="store_true", help="Write answers/run_config.json from existing raw logs")
    parser.add_argument("--base-url", default=os.environ.get("SUBQ_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--sleep", type=float, default=2.0)
    parser.add_argument("--execute", action="store_true", help="Send live API requests (default is dry-run)")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    corpus_path = Path(args.corpus)

    if args.drop_as10:
        drop_as10_tec(corpus_path, Path(args.drop_as10))
        return 0

    if args.sanity_check:
        res = run_sanity_check(corpus_path, out_dir)
        return 0 if res["passed"] else 1

    if args.export_config:
        save_run_config(corpus_path, out_dir, args.model, args.b2_target_tokens)
        return 0

    questions = parse_apollo_questions(args.questions)
    print(f"[apollo] Parsed {len(questions)} questions from {args.questions}")

    api_key = load_api_key()
    if args.execute and not api_key:
        print("[error] SUBQ_API_KEY not found in environment or .env")
        return 1

    if args.calibrate:
        return run_calibration(args, api_key, questions, out_dir)

    if args.arm:
        return run_arm(args, api_key, questions, out_dir)

    print("Specify --sanity-check, --calibrate, --arm b3|b2|b1, or --export-config.")
    return 0


if __name__ == "__main__":
    sys.exit(main())