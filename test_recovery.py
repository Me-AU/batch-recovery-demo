"""Test both the six-row quick start and the partitioned workload."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import benchmark as bench
from batch_recovery import replay


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_six_row_example_and_stale_checkpoint(self):
        source = self.folder / "source.csv"
        source.write_bytes(Path(__file__).with_name("sample.csv").read_bytes())
        checkpoint = self.folder / "checkpoint.sqlite"
        self.assertEqual(replay(source, checkpoint, 3, 1), (0, 3, 3))
        self.assertEqual(replay(source, checkpoint, 3, None), (3, 3, 6))
        self.assertEqual(replay(source, checkpoint, 3, None), (6, 0, 6))
        with source.open("a", encoding="utf8") as f:
            f.write("\nS-04,South\n")
        with self.assertRaisesRegex(ValueError, "different input"):
            replay(source, checkpoint, 3, None)

    def test_crash_rollback_and_replay(self):
        result = bench.benchmark(bench.Workload(), self.folder)
        self.assertEqual(result["crash"]["partition_offsets"], [60, 40, 40, 40])
        self.assertEqual(result["crash"]["uncommitted_inserts"], 10)
        self.assertEqual(result["new_on_resume"], 220)
        self.assertEqual(result["new_on_replay"], 0)
        self.assertEqual(result["after_resume"]["matching"], 400)
        self.assertEqual(result["after_replay"], result["after_resume"])

    def test_mismatched_values_and_keys(self):
        spec = bench.Workload(2, 6, 3)
        left, right = self.folder / "a", self.folder / "b"
        for path in (left, right):
            bench.initialize(path, spec)
            bench.write(path, spec)
        with closing(sqlite3.connect(right)) as db:
            with db:
                db.execute("UPDATE items SET value=x'03' WHERE part=0 AND ordinal=1")
                db.execute("UPDATE items SET ordinal=20 WHERE part=1 AND ordinal=2")
            with self.assertRaisesRegex(RuntimeError, "missing=1, extra=1, wrong_value=1"):
                bench.compare(left, right, spec.rows)
            with self.assertRaises(sqlite3.IntegrityError), db:
                db.execute("INSERT INTO items VALUES (0, 0, x'00')")

    def test_reject_partial_final_batches(self):
        with self.assertRaises(ValueError):
            bench.Workload(3, 11, 5)


if __name__ == "__main__":
    unittest.main()
