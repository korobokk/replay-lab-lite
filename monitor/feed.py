"""A bounded, sanitized file shared read-only with standalone analytics."""

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / ".local" / "feed"
SECRET = re.compile(
    r"password|cookie|bearer |authorization:|postgresql://|redis://|token=|private key|[^\s]+@[^\s]+[.][a-z]+",
    re.I,
)
JOB = re.compile(r"\bcsv (?:complete|published)\s+(\d+)\b")


def normalized(event):
    msg = event.get("log", "")
    match = re.search(r"/pods/lite_([^/_-]+)", event.get("source", ""))
    if not match or not msg or SECRET.search(msg):
        return None
    msg = re.sub(r"^\S+ (stdout|stderr) [FP] ", "", msg)[:3500].strip()
    if not msg:
        return None
    # Strip request query strings and ephemeral K8s names from the analysis feed.
    msg = re.sub(r"(/[^ ?]*)\?\S+", r"\1", msg)
    t = float(event.get("date", time.time()))
    export = JOB.search(msg)
    return dict(
        timestamp=datetime.fromtimestamp(t, timezone.utc).isoformat(),
        epoch=t,
        component=match[1],
        message=msg,
        event_id=hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest(),
        export_id=export[1] if export else "none",
    )


def stream():
    FOLDER.mkdir(parents=True, exist_ok=True)
    sink = logging.getLogger("analysis")
    if not sink.handlers:
        sink.propagate = False
        sink.setLevel(logging.INFO)
        sink.addHandler(
            RotatingFileHandler(
                FOLDER / "events.jsonl",
                maxBytes=32_000_000,
                backupCount=3,
                encoding="utf-8",
            )
        )
    return sink


def forward(sink, event):
    doc = normalized(event)
    if doc:
        sink.info(json.dumps(doc, ensure_ascii=False))


if __name__ == "__main__":
    # Seed once from the local lab journal. Never upload to a remote endpoint.
    path = FOLDER / "events.jsonl"
    original = FOLDER.parent / "events.jsonl"
    if original.exists() and not path.exists():
        target = stream()
        with original.open(encoding="utf-8-sig") as src:
            for line in src:
                forward(target, json.loads(line))
