r"""
query_timing.py - show where time goes in the last EAIP query.

Reads data/logs/eaip.log, finds the last question asked, and prints every
log event after it with the time gap since the previous event.
A large gap means the step BEFORE that line was slow.

Usage (from the project root):
    .\.venv\Scripts\python.exe query_timing.py
    .\.venv\Scripts\python.exe query_timing.py path\to\other.log
"""

import ast
import json
import re
import sys
from datetime import datetime
from pathlib import Path

LOG_PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/logs/eaip.log")

# This event is logged right before Claude is asked to understand the question,
# so it marks the start of each query.
START_MARKER = "query_understanding_prompt"
LOOKBACK_SECONDS = 3      # also show events just before the start marker
MAX_LINES = 250           # stop after this many events
SLOW_GAP = 1.0            # gaps above this (seconds) are flagged

ANSI = re.compile(r"\x1b\[[0-9;]*m")
TS = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:[.,](\d+))?")


def parse_time(line):
    m = TS.search(line)
    if not m:
        return None
    frac = (m.group(3) or "0")[:6].ljust(6, "0")
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)}.{frac}", "%Y-%m-%d %H:%M:%S.%f")
    except ValueError:
        return None


def event_name(line):
    """Get the event name from a JSON or plain-text structlog line."""
    stripped = line.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            return str(obj.get("event", ""))[:45], obj
        except json.JSONDecodeError:
            pass
    # EAIP format: "<time> <logger>: {'event': ..., ...}" (a Python dict)
    brace = stripped.find("{")
    if brace != -1 and stripped.rstrip().endswith("}"):
        try:
            obj = ast.literal_eval(stripped[brace:])
            if isinstance(obj, dict) and "event" in obj:
                prefix = stripped[:brace].rstrip().rstrip(":").split()
                module = prefix[-1].split(".")[-1] if prefix else ""
                return f"{module}: {obj['event']}"[:45], obj
        except (ValueError, SyntaxError):
            pass
    rest = TS.sub("", stripped, count=1)
    rest = re.sub(r"^\s*Z?\s*", "", rest)
    rest = re.sub(r"^\[[^\]]*\]\s*", "", rest)       # drop [info     ]
    rest = re.sub(r"^(INFO|DEBUG|WARNING|ERROR)\s*[:\-]?\s*", "", rest)
    return (rest.split() or [""])[0][:45], None


def detail(line, obj):
    """A short, useful snippet of the rest of the line."""
    if obj is not None:
        keep = {k: v for k, v in obj.items() if k not in ("event", "timestamp", "level", "logger")}
        text = ", ".join(f"{k}={str(v)[:40]}" for k, v in list(keep.items())[:4])
    else:
        text = TS.sub("", line.strip(), count=1)
        text = re.sub(r"^\s*Z?\s*(\[[^\]]*\]\s*)?", "", text)
        text = re.sub(r"^(INFO|DEBUG|WARNING|ERROR)\s*[:\-]?\s*", "", text)
        text = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
    return text[:90]


def main():
    if not LOG_PATH.exists():
        print(f"Log file not found: {LOG_PATH.resolve()}")
        print("Run this from the project root, or pass the log path as an argument.")
        return

    lines = [ANSI.sub("", l.rstrip("\n"))
             for l in LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()]

    starts = [i for i, l in enumerate(lines) if START_MARKER in l]
    if not starts:
        print(f"No '{START_MARKER}' found in {LOG_PATH}. Ask a question in the app first.")
        return
    start = starts[-1]

    # Include a few events logged just before the marker (request received, etc.)
    start_time = parse_time(lines[start])
    first = start
    while first > 0 and start_time:
        t = parse_time(lines[first - 1])
        if t is None or (start_time - t).total_seconds() > LOOKBACK_SECONDS:
            break
        first -= 1

    rows = []
    for line in lines[first:first + MAX_LINES]:
        t = parse_time(line)
        if t is None:
            continue
        name, obj = event_name(line)
        rows.append((t, name, detail(line, obj)))

    if not rows:
        print("Found the query but no timestamps on the log lines - cannot measure gaps.")
        return

    print(f"\nLast query in {LOG_PATH}  (started {rows[0][0]:%Y-%m-%d %H:%M:%S})\n")
    print(f"{'at (s)':>7}  {'gap (s)':>7}  {'event':<45}  details")
    print("-" * 150)
    t0 = prev = rows[0][0]
    prev_name = rows[0][1]
    slow = []
    for t, name, info in rows:
        at = (t - t0).total_seconds()
        gap = (t - prev).total_seconds()
        flag = "  <== SLOW" if gap >= SLOW_GAP else ""
        print(f"{at:7.1f}  {gap:7.1f}  {name:<45}  {info}{flag}")
        if gap >= SLOW_GAP:
            slow.append((gap, prev_name, name))
        prev, prev_name = t, name
    total = (rows[-1][0] - t0).total_seconds()

    print("-" * 150)
    print(f"Total: {total:.1f}s over {len(rows)} events\n")
    if slow:
        print("Slowest steps (time spent between these two events):")
        for gap, before, after in sorted(slow, reverse=True)[:8]:
            print(f"  {gap:6.1f}s   {before}  ->  {after}")
    print()


if __name__ == "__main__":
    main()
