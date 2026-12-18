"""Replay the two local detection rules, without sending log contents anywhere."""
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
RULES = HERE / "splunk" / "local" / "savedsearches.conf"


def scan(lines):
    queries = re.findall(r'^\[([^\]]+)\]\s*search = [^\n]*?match\(log,"([^"]+)"\)',
                         RULES.read_text(encoding="utf-8"), flags=re.M)
    if len(queries) != 2:
        raise ValueError("Expected two named detections in savedsearches.conf")
    checks = [(name, re.compile(pattern)) for name, pattern in queries]
    counts = {name: 0 for name, _ in checks}
    sources = Counter()
    for line in lines:
        if not line.strip():
            continue
        event = json.loads(line)
        match = re.search(r"/pods/lite_([^/_-]+)", event.get("source", ""))
        if not match:
            continue
        sources[match[1]] += 1
        for name, rule in checks:
            if rule.search(event.get("log", "")):
                counts[name] += 1
    return sources, counts


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / ".local/events.jsonl"
    with path.open(encoding="utf-8-sig") as src:
        sources, counts = scan(src)
    print("Offline pattern check, full file. No Splunk scheduler or delivery.")
    print("Log lines:", sources.total(), "  Sources:", len(sources))
    print("Sources:", ", ".join(sorted(sources)))
    for name, n in counts.items():
        print(f"{name}: {n} matching lines")
    if not sources or not all(counts.values()):
        raise SystemExit("Missing events for at least one check")
