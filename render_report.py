"""Render the checked benchmark chart from a captured JSON run."""
import argparse
import json
from pathlib import Path


def chart(data):
    crash = data["crash"]
    offsets = crash["partition_offsets"]
    size = data["workload"]["per_partition"]
    cut = crash["interrupted_partition"]
    height = 304 + 35 * len(offsets)
    parts = [f'''<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" viewBox="0 0 960 {height}" role="img" aria-labelledby="title desc">
<title id="title">Recovery by partition for {data['rows']:,} synthetic SQLite rows</title>
<desc id="desc">The writer stops after {crash['committed_rows']:,} committed rows. The restart recovers {data['new_on_resume']:,}. The hatched interruption segment is retried as part of recovery.</desc>
<defs>
<pattern id="retry" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(30)">
<rect width="6" height="6" fill="#f9dc94"/><path d="M0 0 V6" stroke="#9c471c" stroke-width="3"/>
</pattern>
</defs>
<rect width="960" height="{height}" rx="18" fill="#f4f7fa"/>
<g font-family="Segoe UI, Arial, sans-serif" fill="#143047">
<text x="42" y="43" font-size="15" letter-spacing="2" font-weight="700" fill="#006b64">SYNTHETIC WORKLOAD  /  SQLITE</text>
<text x="42" y="90" font-size="35" font-weight="700">{data['rows']:,} rows after restart</text>
<text x="42" y="124" font-size="18">A process exit interrupted partition {cut} with {crash['uncommitted_inserts']:,} inserts still uncommitted.</text>
<rect x="42" y="149" width="18" height="18" rx="2" fill="#123c53"/>
<text x="68" y="164" font-size="16">Committed before exit</text>
<rect x="295" y="149" width="18" height="18" rx="2" fill="#2ca89b"/>
<text x="321" y="164" font-size="16">Written on restart</text>
<rect x="550" y="149" width="18" height="18" rx="2" fill="url(#retry)"/>
<text x="576" y="164" font-size="16">Retried within restart</text>''']
    for i, offset in enumerate(offsets):
        y = 193 + 35 * i
        w = 606 * offset / size
        parts += [f'<text x="42" y="{y+15}" font-size="16">P{i}</text>',
                  f'<rect x="88" y="{y}" width="606" height="19" fill="#2ca89b"/>',
                  f'<rect x="88" y="{y}" width="{w}" height="19" fill="#123c53"/>',
                  f'<text x="718" y="{y+15}" font-size="16" font-family="Consolas, monospace">{offset:,} + {size-offset:,}</text>']
        if i == cut:
            parts.append(f'<rect x="{88+w}" y="{y}" width="{606*crash["uncommitted_inserts"]/size}" height="19" fill="url(#retry)"/>')
    y = height - 89
    parts.append(f'<path d="M42 {y} H918" stroke="#ccd7dc"/>')
    for x, label, count in [(42, "Already committed", crash["committed_rows"]),
                            (337, "Added on restart", data["new_on_resume"]),
                            (646, "Added on replay", data["new_on_replay"])]:
        parts.append(f'<text x="{x}" y="{y+30}" font-size="16">{label}</text>')
        parts.append(f'<text x="{x}" y="{y+66}" font-size="28" font-weight="700">{count:,}</text>')
    return "\n".join(parts) + "\n</g>\n</svg>\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    result = json.loads(args.input.read_text(encoding="utf-8-sig"))
    args.output.write_text(chart(result), encoding="utf-8", newline="\n")
