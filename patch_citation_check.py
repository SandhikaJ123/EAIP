r"""
patch_citation_check.py - stop false "One claim in this response may not be directly
supported" warnings on correct answers.

Problems in generate_inline_citations() (agent/src/eaip/core/citation_extraction.py):
  1. Honest sentences such as "The document does not state X" count as factual
     claims (they contain "the document") and can never be "supported".
  2. Support is measured with Jaccard similarity against the WHOLE chunk, so a
     sentence whose words all appear in a long chunk still scores very low.

Changes (only in citation_extraction.py):
  1. Add helpers _is_absence_statement() and _is_contained_in() just above
     generate_inline_citations().
  2. Absence statements are not counted as factual claims.
  3. A sentence is ALSO supported when >= 75% of its key words are in one source
     chunk AND every number in it appears in that chunk. The old similarity
     check is kept, so nothing that passed before can fail now.

Safety: backup first (*.backup_citation), stops without writing if anything looks
unexpected, syntax check before saving, safe to run twice.

Run from the project root:
    .\.venv\Scripts\python.exe patch_citation_check.py
"""

import shutil
import sys
from pathlib import Path

PATH = Path("agent/src/eaip/core/citation_extraction.py")

OLD_FACTUAL = [
    "    for idx, sentence in enumerate(sentences):",
    "        is_factual = _is_factual_sentence(sentence)",
    "        if is_factual:",
    "            factual_count += 1",
]
NEW_FACTUAL = [
    "    for idx, sentence in enumerate(sentences):",
    "        is_factual = _is_factual_sentence(sentence)",
    "        # An honest \"the document does not state X\" is not a claim that needs a source",
    "        if is_factual and _is_absence_statement(sentence):",
    "            is_factual = False",
    "        if is_factual:",
    "            factual_count += 1",
]

OLD_SUPPORT = "        has_support = len(supporting) > 0"
NEW_SUPPORT = [
    "        has_support = len(supporting) > 0",
    "        # Jaccard similarity punishes long chunks (a 20-word sentence vs a 300-word",
    "        # chunk scores low even when every word is in the chunk), so ALSO accept a",
    "        # sentence whose key words and numbers are all contained in one source chunk.",
    "        if not has_support and any(_is_contained_in(sentence, s.get(\"text\", \"\")) for s in sources):",
    "            has_support = True",
]

HELPERS = r'''# ─────────────────────────────────────────────────────────────────────────────
# Helpers for generate_inline_citations (false-warning fixes)
# ─────────────────────────────────────────────────────────────────────────────

# Honest statements about what the documents do NOT say. Only reporting verbs are
# matched, so "is not permitted, as stated in the policy" is still a real claim.
_ABSENCE_PATTERNS = [
    re.compile(
        r"\b(?:does|do|did|is|are|was|were)\s*(?:not|n't)\s+"
        r"(?:(?:explicitly|specifically|clearly|directly|further|otherwise)\s+)?"
        r"(?:state|states|stated|mention|mentions|mentioned|specify|specifies|specified|"
        r"address|addresses|addressed|cover|covers|covered|say|says|detail|details|detailed|"
        r"define|defines|defined|clarify|clarifies|clarified|indicate|indicates|indicated|found)\b"
    ),
    re.compile(
        r"\bno\s+(?:\w+\s+){0,6}(?:is|are|was|were)\s+"
        r"(?:(?:explicitly|specifically|clearly)\s+)?"
        r"(?:mentioned|stated|specified|found|provided|given|defined)\b"
    ),
    re.compile(r"\bnot\s+(?:found|mentioned|stated|specified|covered|addressed)\s+in\b"),
    re.compile(r"\bno\s+(?:specific\s+|further\s+|additional\s+)?(?:information|details?)\s+(?:is|are|was|were|about|on|regarding)\b"),
]

_STOPWORDS = {
    "this", "that", "these", "those", "with", "from", "into", "onto", "upon", "have", "having",
    "been", "being", "were", "will", "would", "shall", "should", "could", "about", "above",
    "after", "before", "also", "only", "such", "than", "then", "there", "their", "them",
    "they", "what", "when", "where", "which", "while", "whom", "whose", "your", "within",
    "under", "over", "more", "most", "some", "same", "other", "each", "both", "either",
    "neither", "does", "done", "make", "made", "must", "source", "sources", "document",
    "documents", "policy", "strong", "span", "class", "table", "thead", "tbody",
}


def _is_absence_statement(sentence: str) -> bool:
    """True for honest 'the document does not state X' style sentences."""
    s = re.sub(r"<[^>]+>", " ", sentence).lower()
    return any(p.search(s) for p in _ABSENCE_PATTERNS)


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def _key_words(text: str) -> set:
    t = re.sub(r"<[^>]+>", " ", text.lower())
    t = re.sub(r"\[source[^\]]*\]", " ", t)
    return {_stem(w) for w in re.findall(r"[a-z]{4,}", t) if w not in _STOPWORDS}


def _numbers(text: str) -> set:
    t = re.sub(r"<[^>]+>", " ", text.lower())
    t = re.sub(r"\[source[^\]]*\]", " ", t).replace(",", "")
    return set(re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])", t))


def _is_contained_in(sentence: str, source_text: str, min_ratio: float = 0.75) -> bool:
    """
    True when at least min_ratio of the sentence's key words appear in source_text
    AND every number in the sentence also appears in source_text.
    """
    if not source_text:
        return False
    words = _key_words(sentence)
    if len(words) < 3:
        return False
    src_words = _key_words(source_text)
    if len(words & src_words) / len(words) < min_ratio:
        return False
    return _numbers(sentence) <= _numbers(source_text)


'''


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

    if "def _is_absence_statement(" in text:
        print("Nothing to do - citation_extraction.py is already patched.")
        return

    eol = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(eol)
    stripped = [l.rstrip() for l in lines]

    fn = [i for i, l in enumerate(lines) if l.startswith("def generate_inline_citations(")]
    if len(fn) != 1:
        fail(f"expected 'def generate_inline_citations(' exactly once, found {len(fn)}")
    fs = fn[0]
    fe = next((i for i in range(fs + 1, len(lines))
               if lines[i].startswith("def ") or lines[i].startswith("async def ")), len(lines))

    fact = [i for i in range(fs, fe - len(OLD_FACTUAL) + 1)
            if stripped[i:i + len(OLD_FACTUAL)] == OLD_FACTUAL]
    if len(fact) != 1:
        fail(f"expected the 'is_factual' block once in generate_inline_citations(), found {len(fact)}")
    sup = [i for i in range(fs, fe) if stripped[i] == OLD_SUPPORT]
    if len(sup) != 1:
        fail(f"expected '{OLD_SUPPORT.strip()}' once in generate_inline_citations(), found {len(sup)}")

    # Edit from the bottom up so earlier indexes stay valid
    s = sup[0]
    lines[s:s + 1] = NEW_SUPPORT
    f0 = fact[0]
    lines[f0:f0 + len(OLD_FACTUAL)] = NEW_FACTUAL
    lines[fs:fs] = HELPERS.split("\n")[:-1]

    new_text = eol.join(lines)
    try:
        compile(new_text, str(PATH), "exec")
    except SyntaxError as e:
        fail(f"citation_extraction.py would have a syntax error after patching: {e}")

    backup = PATH.with_name(PATH.name + ".backup_citation")
    if not backup.exists():
        shutil.copy2(PATH, backup)
    with open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)

    where = lambda needle: ", ".join(str(i + 1) for i, l in enumerate(new_text.split(eol)) if needle in l)
    print("DONE - honest 'not stated' sentences and fully-supported sentences are no longer flagged.")
    print(f"  - helpers added (line {where('def _is_absence_statement(')})")
    print(f"  - absence check added (line {where('if is_factual and _is_absence_statement(sentence):')})")
    print(f"  - containment check added (line {where('_is_contained_in(sentence, s.get(')})")
    print(f"  Backup of the original: {backup}")


if __name__ == "__main__":
    main()
