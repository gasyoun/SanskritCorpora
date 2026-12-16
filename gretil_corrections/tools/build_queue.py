#!/usr/bin/env python3
"""build_queue.py — initialize or check QUEUE.tsv + QUEUE.md from the canonical upstream report.

Source of truth: SanskritSpellCheck detectors/meter/GRETIL_UPSTREAM_REPORT.md
(60 verified loci + 11 anomalous across 7 e-texts, human-adjudicated 10-07-2026).
The queue never duplicates the readings' payload — it tracks locus + status + reply.

Usage: build_queue.py [path-to-GRETIL_UPSTREAM_REPORT.md] [--out-dir NEW_DIR]
The 60+11 source canary still runs. A matching existing queue is checked
without rewriting it. For changed loci, create a fresh preview with --out-dir.
"""
import argparse
import csv
import re, sys, datetime, pathlib

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

REPORT_DEFAULT = "/Users/mac/Documents/GitHub/SanskritSpellCheck/detectors/meter/GRETIL_UPSTREAM_REPORT.md"
EXPECTED_VERIFIED, EXPECTED_ANOMALOUS = 60, 11
KEY_COLUMNS = ("gretil_file", "class", "locus")
QUEUE_COLUMNS = ("locus_id", *KEY_COLUMNS, "status", "reported_ref", "gretil_reply", "last_touch")
OUTREACH_REF = "OUTREACH_2026-07-10_gretil_etext_corrections.md"
OUTREACH_URL = "https://github.com/gasyoun/Uprava/blob/main/handoffs/OUTREACH_2026-07-10_gretil_etext_corrections.md"
REPORT_URL = "https://github.com/drdhaval2785/SanskritSpellCheck/blob/master/detectors/meter/GRETIL_UPSTREAM_REPORT.md"


def parse(src: str):
    rows = []  # (gretil_file, class, locus)
    cur_file = None
    table_class = None
    lines = src.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^## \d+\. `([^`]+)`", line)
        if m:
            cur_file, table_class, seen_header = m.group(1), None, False
            continue
        if line.startswith("## "):
            cur_file, table_class = None, None
            continue
        if not cur_file:
            continue
        if line.startswith("| Locus"):
            header = line.lower()
            table_class = "anomalous" if "note" in header else "verified"
            seen_header = True
            continue
        if line.startswith("|"):
            first = line.strip("|").split("|")[0].strip()
            if not first or set(first) <= set("- "):
                continue
            cls = table_class or "verified"  # headerless continuation rows inherit
            rows.append((cur_file, cls, first))
            continue
        if line.startswith("Anomalous:"):
            block = [line]
            # the inline anomaly list wraps onto following lines until a blank line
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    break
                block.append(nxt)
            for loc in re.findall(r"\b(\d+\.\d+)\b", " ".join(block)):
                rows.append((cur_file, "anomalous", loc))
    return rows


def check_existing(folder, rows):
    """Verify identity without rewriting either file or changing editorial state."""
    tsv, view = folder / "QUEUE.tsv", folder / "QUEUE.md"
    if not tsv.exists() and not view.exists():
        return False
    if not tsv.is_file() or not view.is_file():
        raise ValueError("incomplete queue: both QUEUE.tsv and QUEUE.md must exist")
    with tsv.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t", strict=True)
        if reader.fieldnames != list(QUEUE_COLUMNS):
            raise ValueError("unexpected QUEUE.tsv columns")
        existing = list(reader)
    if any(None in row or None in row.values() for row in existing):
        raise ValueError("invalid QUEUE.tsv row")
    keys = {tuple(row[name] for name in KEY_COLUMNS) for row in existing}
    ids = {row["locus_id"] for row in existing}
    if len(keys) != len(existing) or len(ids) != len(existing) or "" in ids:
        raise ValueError("duplicate loci or missing/non-unique locus identifiers")
    if keys != set(rows):
        raise ValueError("source loci differ from the existing queue")
    return True


def main():
    parser = argparse.ArgumentParser(description="Initialize or check a GRETIL correction queue.")
    parser.add_argument("report", nargs="?", type=pathlib.Path, default=REPORT_DEFAULT)
    parser.add_argument("--out-dir", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1],
                        help="Generate a separate preview in an unused directory")
    args = parser.parse_args()
    src = args.report.read_text(encoding="utf-8")
    raw = parse(src)
    seen, rows = set(), []
    for gf, cls, loc in raw:
        key = (gf, cls, loc)
        if key in seen:
            continue
        seen.add(key)
        rows.append((gf, cls, loc))
    nv = sum(1 for r in rows if r[1] == "verified")
    na = len(rows) - nv
    if (nv, na) != (EXPECTED_VERIFIED, EXPECTED_ANOMALOUS):
        sys.exit(f"CANARY FAIL: parsed {nv} verified + {na} anomalous, "
                 f"expected {EXPECTED_VERIFIED}+{EXPECTED_ANOMALOUS} — report format drifted, fix the parser")
    here = args.out_dir
    try:
        if check_existing(here, rows):
            print(f"OK: existing queue matches {nv}+{na} source loci; files left unchanged")
            return
    except (OSError, ValueError, csv.Error) as exc:
        sys.exit(f"Queue left unchanged: {exc}. Use --out-dir NEW_DIR for a separate preview.")

    here.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    with (here / "QUEUE.tsv").open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(QUEUE_COLUMNS)
        for i, (gf, cls, loc) in enumerate(rows, 1):
            writer.writerow((f"G{i:03d}", gf, cls, loc, "draft-unsent", OUTREACH_REF, "", today))
    files = sorted(set(r[0] for r in rows))
    view = f"""# GRETIL corrections queue — trackable loop

_Created: {today} · Last updated: {today}_

Trackable loop for the GRETIL e-text corrections pipeline: one row per reported locus,
status lifecycle, and a column for GRETIL's reply links. Generated from the canonical
[SanskritSpellCheck GRETIL_UPSTREAM_REPORT.md]({REPORT_URL})
by [tools/build_queue.py](tools/build_queue.py). Reruns verify the existing queue without changing it.
Readings' payload stays in the canonical report; the queue tracks only locus + status + reply.

**Gate (row 0): the OUTREACH email itself — DRAFT, UNSENT**
([Uprava/handoffs/OUTREACH_2026-07-10_gretil_etext_corrections.md]({OUTREACH_URL}),
agent never sends; MG @DO). Every locus row sits in `draft-unsent` until that email goes out.

## Snapshot ({today})

- {len(rows)} loci queued: {nv} verified + {na} anomalous (no fix proposed), across {len(files)} e-texts
- statuses: draft-unsent {len(rows)} · sent 0 · awaiting-gretil 0 · fixed-upstream 0 · wontfix-gretil 0

## Status lifecycle

`draft-unsent` → `sent` (email went out; stamp date in last_touch) → `awaiting-gretil`
(default after send; reply overdue >90d → ping MG) → `fixed-upstream` / `wontfix-gretil`
(link GRETIL's reply URL or quote in `gretil_reply`, flip `last_touch`).

## Files

- [QUEUE.tsv](QUEUE.tsv) — the machine-tractable queue (8 columns, TSV)
- [QUEUE.md](QUEUE.md) — this view (snapshot + protocol)
- [tools/build_queue.py](tools/build_queue.py) — initialize or check the queue (canary: 60+11)

_Гасунс_
"""
    with (here / "QUEUE.md").open("x", encoding="utf-8") as f:
        f.write(view)
    print(f"OK: {len(rows)} rows ({nv} verified + {na} anomalous), {len(files)} e-texts")


if __name__ == "__main__":
    main()
