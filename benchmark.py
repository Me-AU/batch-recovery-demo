"""Force a writer to exit before commit, recover the database and verify every row."""
import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import sqlite3
import tempfile
import time


CRASH_CODE = 67


@dataclass(frozen=True)
class Workload:
    partitions: int = 4
    per_partition: int = 100
    batch: int = 20
    seed: int = 731

    def __post_init__(self):
        if self.partitions < 2 or self.batch < 2 or self.per_partition < self.batch:
            raise ValueError("Use at least two partitions and a batch size in [2, per_partition].")
        if self.per_partition % self.batch:
            raise ValueError("Use a whole number of batches per partition.")

    @property
    def rows(self):
        return self.partitions * self.per_partition

    @property
    def crash_after(self):
        # Leave partitions at different offsets when the writer exits.
        return (self.rows // self.batch - 1) // 2

    def values(self, part, start):
        for ordinal in range(start, start + self.batch):
            message = f"{self.seed}/{part}/{ordinal}".encode("ascii")
            yield part, ordinal, hashlib.blake2b(message, digest_size=8).digest()


def initialize(path, spec):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE offsets (part INTEGER PRIMARY KEY, next_id INTEGER NOT NULL)")
        db.execute("""CREATE TABLE items (
            part INTEGER, ordinal INTEGER, value BLOB NOT NULL, PRIMARY KEY (part, ordinal)
        ) WITHOUT ROWID""")
        db.executemany("INSERT INTO offsets VALUES (?, 0)", [(p,) for p in range(spec.partitions)])


def write(path, spec, interrupt=False):
    """One writer per experiment, with a separate durable cursor per partition."""
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        offsets = dict(db.execute("SELECT part, next_id FROM offsets"))
        count = 0
        while min(offsets.values()) < spec.per_partition:
            for part in range(spec.partitions):
                start = offsets[part]
                if start == spec.per_partition:
                    continue
                buffer = list(spec.values(part, start))
                with db:
                    if interrupt and count == spec.crash_after:
                        db.executemany("INSERT INTO items VALUES (?,?,?)", buffer[:spec.batch // 2])
                        # Child process only. Skip context manager cleanup and COMMIT.
                        os._exit(CRASH_CODE)
                    db.executemany("INSERT INTO items VALUES (?,?,?)", buffer)
                    db.execute("UPDATE offsets SET next_id=? WHERE part=?", (start + len(buffer), part))
                offsets[part] += len(buffer)
                count += 1


def run_writer(path, spec, interrupt=False):
    process = multiprocessing.get_context("spawn").Process(
        target=write, args=(path, spec, interrupt)
    )
    start = time.perf_counter()
    process.start()
    process.join()
    seconds = time.perf_counter() - start
    if process.exitcode != (CRASH_CODE if interrupt else 0):
        raise RuntimeError(f"Writer exited unexpectedly with code {process.exitcode}")
    return round(seconds, 6)


def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        offsets = [row[0] for row in db.execute("SELECT next_id FROM offsets ORDER BY part")]
        total, = db.execute("SELECT count(*) FROM items").fetchone()
        if sum(offsets) != total:
            raise RuntimeError("Checkpoint and row count disagree")
        return offsets, total


def compare(clean, recovered, expected):
    """Merge two ordered streams with bounded memory. The composite PK enforces uniqueness."""
    with closing(sqlite3.connect(clean)) as left, closing(sqlite3.connect(recovered)) as right:
        query = "SELECT part, ordinal, value FROM items ORDER BY part, ordinal"
        expected_rows = left.execute(query)
        actual_rows = right.execute(query)
        a, b = next(expected_rows, None), next(actual_rows, None)
        missing = extra = wrong_value = matches = 0
        while a is not None or b is not None:
            if b is None or (a is not None and a[:2] < b[:2]):
                missing += 1
                a = next(expected_rows, None)
            elif a is None or b[:2] < a[:2]:
                extra += 1
                b = next(actual_rows, None)
            else:
                if a[2] == b[2]:
                    matches += 1
                else:
                    wrong_value += 1
                a, b = next(expected_rows, None), next(actual_rows, None)
        if matches != expected or missing or extra or wrong_value:
            raise RuntimeError(f"Comparison failed: {matches=}, {missing=}, {extra=}, {wrong_value=}")
        return dict(matching=matches, missing=missing, extra=extra, wrong_value=wrong_value,
                    duplicate_keys=0)


def benchmark(spec, scratch=None):
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        clean, recovered = Path(tmp) / "control.sqlite", Path(tmp) / "recover.sqlite"
        initialize(clean, spec)
        initialize(recovered, spec)
        control_seconds = run_writer(clean, spec)
        interrupted_seconds = run_writer(recovered, spec, interrupt=True)
        offsets, committed = snapshot(recovered)
        full_rounds, remainder = divmod(spec.crash_after, spec.partitions)
        expected_offsets = [(full_rounds + int(i < remainder)) * spec.batch
                            for i in range(spec.partitions)]
        if offsets != expected_offsets:
            raise RuntimeError("Unexpected partition cursors after process exit")
        resume_seconds = run_writer(recovered, spec)
        final_offsets, resumed = snapshot(recovered)
        if final_offsets != [spec.per_partition] * spec.partitions:
            raise RuntimeError("Incomplete recovery")
        after_resume = compare(clean, recovered, spec.rows)
        replay_seconds = run_writer(recovered, spec)
        replay_offsets, replay_total = snapshot(recovered)
        if replay_total != resumed or replay_offsets != final_offsets:
            raise RuntimeError("Replay changed committed state")
        after_replay = compare(clean, recovered, spec.rows)
        return {
            "workload": asdict(spec), "rows": spec.rows,
            "environment": dict(os=platform.system(), release=platform.release(),
                                machine=platform.machine(), logical_cpus=os.cpu_count(),
                                python=platform.python_version(), sqlite=sqlite3.sqlite_version),
            "seconds": dict(control=control_seconds, interrupted=interrupted_seconds,
                            resume=resume_seconds, replay=replay_seconds),
            "crash": dict(committed_batches=spec.crash_after,
                          interrupted_partition=spec.crash_after % spec.partitions,
                          uncommitted_inserts=spec.batch // 2,
                          committed_rows=committed, partition_offsets=offsets),
            "new_on_resume": resumed - committed,
            "new_on_replay": replay_total - resumed,
            "after_resume": after_resume, "after_replay": after_replay,
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scratch", type=Path, help="Existing directory for two temporary databases")
    p.add_argument("--partitions", type=int, default=4)
    p.add_argument("--per-partition", type=int, default=100)
    p.add_argument("--batch", type=int, default=20)
    p.add_argument("--seed", type=int, default=731)
    args = p.parse_args()
    try:
        spec = Workload(args.partitions, args.per_partition, args.batch, args.seed)
        print(json.dumps(benchmark(spec, args.scratch), indent=2))
    except (ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
        p.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
