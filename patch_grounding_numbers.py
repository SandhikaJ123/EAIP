r"""
patch_grounding_numbers.py - stop false "Some details may require verification" /
"Low confidence" warnings on correct answers.

Bug: _verify_grounding_heuristic() in agent/src/eaip/core/hallucination_detection.py
removes spaces from numbers found in the answer ("14 days" -> "14days") and then
looks for that in the source, which still says "14 days". So almost every answer
with "N days / lakhs / hours" was flagged as possibly made up.

Changes (only in hallucination_detection.py):
  1. The number check compares the NUMBER itself, ignoring commas and spacing,
     on both sides. Single-digit numbers are still checked when they have a
     unit (e.g. "2%", "5 days"). A number that really is not in the source is
     still flagged.
  2. verify_response_grounding() uses the full text of each source chunk
     (was: only the first 1000 characters). The LLM path already trims to 3000.

Safety: backup first (*.backup_grounding), stops without writing if anything
looks unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_grounding_numbers.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/core/hallucination_detection.py")

OLD_NUM = [
    "    # Check for numbers (potential policy figures)",
    "    numbers_in_response = re.findall(r'\\b\\d+(?:,\\d{3})*(?:\\.\\d+)?\\s*(?:lakhs?|crores?|days?|hours?|%|percent)?\\b', response_lower)",
    "    for num in numbers_in_response:",
    "        num_clean = re.sub(r'[,\\s]', '', num)",
    "        if num_clean not in source_lower and len(num_clean) > 1:",
    "            hallucinated.append(f\"Number '{num}' not found in sources\")",
]

NEW_NUM = [
    "    # Check for numbers (potential policy figures).",
    "    # Compare the NUMBER itself, ignoring thousands separators and spacing, on both",
    "    # sides. The old check turned \"14 days\" into \"14days\" and looked for that in the",
    "    # source (which says \"14 days\"), so most correct answers were flagged.",
    "    response_nc = response_lower.replace(\",\", \"\")",
    "    source_nc = source_lower.replace(\",\", \"\")",
    "    _unit_re = r'\\s*(%|percent|lakhs?|crores?|days?|hours?|weeks?|months?|years?)?'",
    "    _seen_numbers = set()",
    "    for m in re.finditer(r'(?<![\\d.])(\\d+(?:\\.\\d+)?)(?![\\d.])' + _unit_re, response_nc):",
    "        num, unit = m.group(1), m.group(2)",
    "        if len(num) < 2 and not unit:",
    "            continue  # bare single digits (e.g. \"[Source 1]\") are too common to check",
    "        if num in _seen_numbers:",
    "            continue",
    "        _seen_numbers.add(num)",
    "        if not re.search(r'(?<![\\d.])' + re.escape(num) + r'(?![\\d.])', source_nc):",
    "            hallucinated.append(f\"Number '{m.group(0).strip()}' not found in sources\")",
]

OLD_SRC = '        chunk.get("text", "")[:1000]'
NEW_SRC = '        chunk.get("text", "")  # full chunk (was [:1000], which hid numbers later in a chunk)'


def fail(msg):
    print(f"STOPPED - nothing was changed.\n  Reason: {msg}")
    sys.exit(1)


def main():
    if not PATH.exists():
        fail(f"{PATH} not found. Run this from the project root folder.")
    try:
        with open(PATH, encoding="utf-8", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        fail(f"{PATH} is not a UTF-8 text file, so it was not touched.")

    if "_seen_numbers = set()" in text:
        print("Nothing to do - the number check is already fixed.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)

    # 1. Find the 6-line number check block (exact match, ignoring trailing spaces)
    stripped = [l.rstrip() for l in lines]
    starts = [i for i in range(len(lines) - len(OLD_NUM) + 1)
              if stripped[i:i + len(OLD_NUM)] == OLD_NUM]
    if len(starts) != 1:
        fail(f"expected the number-check block exactly once in _verify_grounding_heuristic(), found {len(starts)}")
    s = starts[0]

    # 2. The [:1000] slice inside verify_response_grounding()
    src_idx = [i for i, l in enumerate(lines) if l.rstrip() == OLD_SRC]
    if len(src_idx) != 1:
        fail(f"expected the line '{OLD_SRC.strip()}' exactly once, found {len(src_idx)}")

    # Apply (the source slice comes BEFORE the number block in the file; replacing
    # a single line keeps indexes stable, then replace the block)
    lines[src_idx[0]] = NEW_SRC
    lines[s:s + len(OLD_NUM)] = NEW_NUM

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"hallucination_detection.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_grounding")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    print("DONE - the number check no longer flags correct answers.")
    print(f"  - full source text is now checked (line {src_idx[0] + 1})")
    print(f"  - number check replaced (from line {s + 1 + (len(NEW_NUM) - len(NEW_NUM))})")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
