# Recovering a batch job

This standalone example demonstrates a durable checkpoint for a batch job. It reads six fabricated records, commits them to SQLite in batches, and resumes by skipping saved record IDs. It illustrates the recovery pattern with an independent implementation.

Open [the interactive walkthrough](index.html) locally for a visual explanation. Run the commands below to see the checkpoint persist across separate processes.

## Run the example

Use Python 3.10 or later. Run these commands from this folder. The example uses only the standard library.

```sh
python batch_recovery.py sample.csv demo.sqlite --max-batches 1
python batch_recovery.py sample.csv demo.sqlite
python batch_recovery.py sample.csv demo.sqlite
```

| Invocation | Reused | New | Saved total |
|---|---:|---:|---:|
| Stop after one batch | 0 | 3 | 3 |
| Resume | 3 | 3 | 6 |
| Replay | 6 | 0 | 6 |

The SQLite file stores completed records and a fingerprint of the input. Each batch commits as a transaction. A checkpoint rejects an altered input so a restart cannot quietly mix snapshots. Pick a new SQLite filename to start a fresh example.
