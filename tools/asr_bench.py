#!/usr/bin/env python3
"""H6255 — ASR benchmark over MG's own recordings: WER/CER vs manual transcripts.

Measures, never builds: hypothesis text comes either from a precomputed
hyp file or from a local whisper.cpp run (whisper-cli + ggml model) when the
row carries an audio path. Audio NEVER leaves the machine and is never copied
into the repo — only metrics and the report land in git.

Usage:
    python tools/asr_bench.py --manifest recordings.csv [--json out.json]

Manifest columns (CSV, header required):
    recording_id   stable key
    title          human label
    audio_path     local audio file (optional; absolute path)
    hyp_path       hypothesis text file (ASR output), if precomputed
    ref_path       reference text file (manual transcript / gold quotes)
    status         gold | no_gold | audio_absent | gold_absent | no_audio
    notes          free text

Segments: ref/hyp lines starting with "[lang:" tag the language bucket of
that segment —  sa  (Sanskrit: Devanagari or IAST tokens) or  ru  (Cyrillic).
Untagged text is bucketed per token at scoring time.

Exit code 0 = the run completed and the printed numbers are authoritative
for the paired rows found; with <2 gold rows the verdict line is
INCONCLUSIVE (handoff H6255 Fail-condition), never PASS.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
CYRILLIC = re.compile(r"[Ѐ-ӿ]")
IAST = re.compile(
    r"[āīūṛṝḷḹṅñṭḍṇśṣḥṁṃṭḍṇľČčáéíóúýňťďšžćł]"
    r"|[AIUFRCaiufrc][aeiouyAIUFRC]*[ḥṃṁṅñṭḍṇśṣṛṝḷḹ]"
)
PUNCT = re.compile(r"[^\w\sऀ-ॿЀ-ӿāīūṛṝḷḹṅñṭḍṇśṣḥṁṃ]", re.UNICODE)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("ё", "е").replace("Ё", "Е")
    text = PUNCT.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def bucket(token: str) -> str:
    if CYRILLIC.search(token):
        return "ru"
    if DEVANAGARI.search(token) or IAST.search(token):
        return "sa"
    return "other"


def edit_distance(a: list[str], b: list[str]) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ta in enumerate(a, 1):
        cur = [i]
        for j, tb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ta != tb)))
        prev = cur
    return prev[-1]


def wer(ref: list[str], hyp: list[str]) -> float:
    if not ref:
        return 0.0
    return edit_distance(ref, hyp) / len(ref)


def cer(ref: str, hyp: str) -> float:
    r, h = normalize(ref), normalize(hyp)
    if not r:
        return 0.0
    return edit_distance(list(r), list(h)) / len(r)


def segment_buckets(text: str) -> tuple[list[str], list[str]]:
    """Split a transcript into (sa_tokens, ru_tokens): lines tagged [sa]/[ru]
    go to their bucket whole; untagged text is bucketed per token by script."""
    sa: list[str] = []
    ru: list[str] = []
    for line in text.splitlines():
        m = re.match(r"\s*\[(sa|ru)\]\s*(.*)$", line)
        if m:
            (sa if m.group(1) == "sa" else ru).extend(tokens(m.group(2)))
            continue
        for tok in tokens(line):
            (ru if bucket(tok) == "ru" else sa if bucket(tok) == "sa" else ru).append(tok)
    return sa, ru


def run_whisper(audio: Path, model: Path) -> str:
    """Local whisper.cpp pass. Output stays local; only text is used."""
    proc = subprocess.run(
        ["whisper-cli", "-m", str(model), "-f", str(audio), "-nt", "-np"],
        capture_output=True, text=True, timeout=1800,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"whisper-cli failed: {proc.stderr[:400]}")
    return proc.stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--json", default=None, help="write machine-readable results here")
    ap.add_argument("--model", default=str(Path.home() / ".whisper/models/ggml-large-v3-turbo.bin"))
    args = ap.parse_args()

    manifest = Path(args.manifest)
    if not manifest.is_file():
        sys.exit(f"manifest not found: {manifest}")

    rows: list[dict] = []
    with manifest.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            rows.append(row)

    results = []
    n_gold = 0
    print(f"# asr_bench — {len(rows)} manifest rows\n")

    for row in rows:
        rid = row.get("recording_id", "?")
        status = (row.get("status") or "").strip()
        ref_path = Path(row.get("ref_path") or "")
        hyp_path = Path(row.get("hyp_path") or "")
        audio_path = Path(row.get("audio_path") or "")

        # ASR is never burned on rows that cannot be scored: no gold, no point
        # transcribing a 177 MB recording we would then throw away.
        if status != "gold" or not ref_path.is_file():
            results.append({"recording_id": rid, "status": status or "unmarked",
                            "gold": False, "note": row.get("notes", "")})
            print(f"| {rid} | SKIP ({status or 'no gold pair'}) | {row.get('notes', '')} |")
            continue

        hyp_text = None
        if hyp_path.is_file():
            hyp_text = hyp_path.read_text(encoding="utf-8", errors="replace")
        elif audio_path.is_file() and Path(args.model).is_file():
            hyp_text = run_whisper(audio_path, Path(args.model))
            if hyp_path.parent and not hyp_path.is_absolute():
                hyp_path.parent.mkdir(parents=True, exist_ok=True)
                hyp_path.write_text(hyp_text, encoding="utf-8")  # local side, never committed

        if hyp_text is None:
            results.append({"recording_id": rid, "status": "hyp_unavailable",
                            "gold": False, "note": row.get("notes", "")})
            print(f"| {rid} | SKIP (hyp_unavailable) | {row.get('notes', '')} |")
            continue

        ref_text = ref_path.read_text(encoding="utf-8", errors="replace")
        ref_all, hyp_all = tokens(ref_text), tokens(hyp_text)
        w, c = wer(ref_all, hyp_all), cer(ref_text, hyp_text)

        ref_sa, ref_ru = segment_buckets(ref_text)
        hyp_sa, hyp_ru = segment_buckets(hyp_text)
        w_sa = wer(ref_sa, hyp_sa) if ref_sa else None
        w_ru = wer(ref_ru, hyp_ru) if ref_ru else None
        n_gold += 1
        results.append({"recording_id": rid, "status": "gold", "gold": True,
                        "wer": round(w, 4), "cer": round(c, 4),
                        "wer_sa": round(w_sa, 4) if w_sa is not None else None,
                        "wer_ru": round(w_ru, 4) if w_ru is not None else None,
                        "ref_tokens": len(ref_all)})
        def fmt(v: float | None) -> str:
            return "n/a" if v is None else f"{v:.3f}"

        print(f"| {rid} | WER {w:.3f} | CER {c:.3f} | "
              f"SA-WER {fmt(w_sa)} | RU-WER {fmt(w_ru)} |")

    verdict = "PASS-CANDIDATE" if n_gold >= 2 else "INCONCLUSIVE"
    print(f"\ngold_rows={n_gold}/{len(rows)}  verdict={verdict}")
    if verdict == "INCONCLUSIVE":
        print("H6255 Fail-condition: fewer than 2 recordings with a manual "
              "transcript — result is INCONCLUSIVE, never PASS.")

    if args.json:
        out = {"rows": len(rows), "gold_rows": n_gold, "verdict": verdict,
               "results": results}
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
