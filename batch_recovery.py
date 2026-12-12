"""Replay a fixed input snapshot using a durable SQLite checkpoint."""

import argparse
import csv
import hashlib
import io
import sqlite3
from contextlib import closing
from pathlib import Path


def read_snapshot(path: Path) -> tuple[str, list[tuple[str, str]]]:
    source = path.read_bytes()
    reader = csv.DictReader(io.StringIO(source.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != ["record_id", "partition"]:
        raise ValueError("Input must have record_id and partition columns")

    records = []
    record_ids = set()
    for row in reader:
        record_id, partition = row["record_id"], row["partition"]
        if not record_id or not partition or None in row:
            raise ValueError(f"Invalid input at CSV line {reader.line_num}")
        if record_id in record_ids:
            raise ValueError(f"Duplicate record ID at CSV line {reader.line_num}")
        record_ids.add(record_id)
        records.append((record_id, partition))
    return hashlib.sha256(source).hexdigest(), records


def replay(
    source: Path, checkpoint: Path, batch_size: int, max_batches: int | None
) -> tuple[int, int, int]:
    fingerprint, records = read_snapshot(source)
    with closing(sqlite3.connect(checkpoint)) as db:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS snapshot (id INTEGER PRIMARY KEY CHECK(id = 1), fingerprint TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS saved (record_id TEXT PRIMARY KEY, partition TEXT NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO snapshot VALUES (1, ?)", (fingerprint,))
            stored_fingerprint, = db.execute("SELECT fingerprint FROM snapshot WHERE id = 1").fetchone()
            if stored_fingerprint != fingerprint:
                raise ValueError("Checkpoint belongs to a different input snapshot")

        saved = {record_id for record_id, in db.execute("SELECT record_id FROM saved")}
        pending = [record for record in records if record[0] not in saved]
        if max_batches is not None:
            pending = pending[: batch_size * max_batches]
        changes_before_replay = db.total_changes
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            with db:
                db.executemany("INSERT OR IGNORE INTO saved VALUES (?, ?)", batch)

        new_count = db.total_changes - changes_before_replay
        total, = db.execute("SELECT COUNT(*) FROM saved").fetchone()
        return len(saved), new_count, total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--batch-size", default=3, type=int)
    parser.add_argument("--max-batches", type=int)
    args = parser.parse_args()
    if args.batch_size < 1 or (args.max_batches is not None and args.max_batches < 1):
        parser.error("batch size and batch limit must be positive")
    try:
        reused, new_count, total = replay(
            args.source, args.checkpoint, args.batch_size, args.max_batches
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")
    print(f"Reused: {reused} | New: {new_count} | Saved total: {total}")


if __name__ == "__main__":
    main()
