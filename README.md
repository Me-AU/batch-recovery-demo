# Recovering a batch job after a process exits

<a name="recovering-a-batch-job"></a>

A multi-state research pipeline I built saved **4,210,184 rows** across two cohorts. The collector could skip URLs already on disk. I wanted to know exactly what a writer would lose if it stopped halfway through a transaction, so I built this separate SQLite experiment.

For [the client collection project](https://github.com/Me-AU/engineering-case-studies/blob/main/cases/batch-recovery.md), I split inputs by state and ran requests concurrently. On restart I read the URLs in that state’s output file and queued the outstanding work. A response still in memory could require a second request. The row count measures saved records across files that can overlap.

I built a **separate SQLite experiment** to test what survives a process exit. I interrupted a writer, restarted it and compared all **1,000,000 synthetic rows** against a clean run. Every key and value matched. Running the job again added zero rows.

**[See how the client datasets were assembled](https://me-au.github.io/engineering-case-studies/story-data.html)** · [Try an interruption](https://me-au.github.io/engineering-case-studies/batch.html) · [Inspect the benchmark results](results/million.json)

[![Python tests](https://github.com/Me-AU/batch-recovery-demo/actions/workflows/tests.yml/badge.svg)](https://github.com/Me-AU/batch-recovery-demo/actions/workflows/tests.yml)

The restart reused 495,000 committed rows and wrote 505,000. Those 505,000 **include** the 2,500 inserts the writer attempted just before it exited. Counting the retries as additional output would overstate the result.

## Run the example

Use Python 3.10 or later from this directory. Both examples use only the standard library. Start with an unused SQLite filename. [Open the interactive walkthrough](index.html) by saving it and opening it in a browser, or use these commands to try a real checkpoint.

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

The six-row example fingerprints the CSV and commits IDs with partition names in groups of three. A different input is rejected against the same checkpoint. The HTML walkthrough illustrates how an in-memory record is lost at interruption.

## Interrupt a transaction

The [benchmark](benchmark.py) takes a different approach for generated, ordered data. A single writer works through multiple partitions in turn. It buffers a batch, writes its rows and advances the corresponding partition cursor in **one SQLite transaction**. Each row has a composite primary key of partition and ordinal, plus a deterministic payload derived from the seed.

In the measured run, the writer committed 99 batches of 5,000 rows. During batch 100, a child process exited abruptly after 2,500 inserts, before commit. Partition 3 still pointed at ordinal 60,000. The restart generated those 2,500 rows again as part of its first unfinished batch for that partition.

![Eight partitions, with 495,000 rows committed before exit and 505,000 rows written on restart. A hatched section marks the 2,500 retried inserts in partition 3.](results/recovery.svg)

The final comparison streams both databases in key order and checks every payload after recovery and again after replay. Both comparisons found **zero missing keys, extra keys or mismatched values**. The database enforces unique keys. A negative test changes one key and one value to check that the comparison catches both.

### Reproduce the runs

```sh
python -m unittest -v
python benchmark.py
python benchmark.py --partitions 8 --per-partition 125000 --batch 5000 --seed 731
```

The default is a **400-row smoke test** with 4 partitions of 100 rows. The writer commits 180 rows before interruption and resumes with 220. Each benchmark prints JSON and removes its two temporary databases. To place them on a specific drive, append `--scratch` followed by an existing directory on that drive. Use a whole number of batches per partition.

| Synthetic run | Control | Interrupted writer | Resume | Replay | New on replay |
|---|---:|---:|---:|---:|---:|
| [400 rows](results/smoke.json) | 0.266 s | 0.206 s | 0.237 s | 0.177 s | 0 |
| [1,000,000 rows](results/million.json) | 3.317 s | 1.706 s | 1.755 s | 0.177 s | 0 |

Each timing is one local measurement including child startup and exit. Schema creation and result comparisons are excluded. The interrupted writer covers only the first portion of the workload. I used Windows 11, an Intel Core i5-11400H, 16 GB RAM, NVMe storage, Python 3.12.3 and SQLite 3.46.0. Timings vary with hardware and load. Regenerate the figure with `python render_report.py results/million.json results/recovery.svg`.

### Scope

I built this independent experiment to illustrate recovery decisions from my [data collection work](https://github.com/Me-AU/engineering-case-studies/blob/main/cases/batch-recovery.md). The benchmark uses local generated data, a fixed input order, a single writer and a forced process exit. It measures SQLite work on this machine. It does not test power loss, network throughput, concurrent writers or external delivery guarantees.
