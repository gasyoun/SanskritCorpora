"""Isolated CLI fixtures: never read or write the repository's review queue."""

import csv
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "gretil_corrections/tools/build_queue.py"


class BuildQueueTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.script = self.root / "tools" / SCRIPT.name
        self.script.parent.mkdir()
        shutil.copyfile(SCRIPT, self.script)
        self.report = self.root / "synthetic-report.md"
        self.tsv = self.root / "QUEUE.tsv"
        self.view = self.root / "QUEUE.md"
        self.source()

    def source(self, verified=range(1, 61)):
        table = ["## 1. \u0060sample.txt\u0060", "| Locus | Fixture |", "| --- | --- |"]
        table += [f"| 1.{n} | synthetic |" for n in verified]
        table += ["", "Anomalous: " + ", ".join(f"2.{n}" for n in range(1, 12)), ""]
        self.report.write_text("\n".join(table), encoding="utf-8")

    def run_builder(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(self.script), str(self.report), *map(str, args)],
            capture_output=True, encoding="utf-8", timeout=20,
        )

    def rows(self, path=None):
        with (path or self.tsv).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f, delimiter="\t"))

    def write_rows(self, rows):
        with self.tsv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, list(rows[0]), delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    def initialize(self):
        result = self.run_builder()
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.snapshot()

    def snapshot(self):
        return self.tsv.read_bytes(), self.view.read_bytes()

    def test_new_queue_and_existing_canary(self):
        original = self.initialize()
        rows = self.rows()
        self.assertEqual(len(rows), 71)
        self.assertEqual(sum(row["class"] == "verified" for row in rows), 60)
        self.assertTrue(all(row["status"] == "draft-unsent" for row in rows))
        self.source(verified=range(1, 60))
        self.assertNotEqual(self.run_builder().returncode, 0)
        self.assertEqual(self.snapshot(), original)

    def test_rerun_preserves_review_state_and_stable_ids(self):
        self.initialize()
        rows = self.rows()
        rows[0].update(
            status="fixed-upstream", reported_ref="fixture-reference",
            gretil_reply="Synthetic\treply\nwith a continuation", last_touch="2000-01-01",
        )
        rows[-1].update(status="awaiting-gretil", last_touch="2001-02-03")
        self.write_rows(rows)
        self.view.write_text("Synthetic editorial note\n", encoding="utf-8")
        original = self.snapshot()

        self.source(verified=reversed(range(1, 61)))
        result = self.run_builder()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.rows(), rows)

    def test_same_counts_different_keys_does_not_reassign_ids(self):
        original = self.initialize()
        self.source(verified=[*range(1, 60), 601])

        result = self.run_builder()
        self.assertEqual(self.snapshot(), original)
        self.assertNotEqual(result.returncode, 0)

    def test_incomplete_existing_queue_is_not_rebuilt(self):
        self.view.write_bytes(b"existing notes\n")
        result = self.run_builder()
        self.assertEqual(self.view.read_bytes(), b"existing notes\n")
        self.assertFalse(self.tsv.exists())
        self.assertNotEqual(result.returncode, 0)

    def test_ambiguous_existing_ids_are_not_repaired_by_overwrite(self):
        self.initialize()
        rows = self.rows()
        rows[1]["locus_id"] = rows[0]["locus_id"]
        self.write_rows(rows)
        original = self.snapshot()

        result = self.run_builder()
        self.assertEqual(self.snapshot(), original)
        self.assertNotEqual(result.returncode, 0)

    def test_fresh_preview_leaves_existing_queue_unchanged(self):
        original = self.initialize()
        self.source(verified=[*range(1, 60), 601])
        preview = self.root / "preview"
        result = self.run_builder("--out-dir", preview)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.snapshot(), original)
        self.assertTrue((preview / "QUEUE.md").is_file())
        self.assertIn("1.601", {row["locus"] for row in self.rows(preview / "QUEUE.tsv")})


if __name__ == "__main__":
    unittest.main()
