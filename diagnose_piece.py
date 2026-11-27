r"""
diagnose_piece.py - READ-ONLY. Why does Ollama fail on one piece of a document?

Cuts the document into pieces exactly like the app does, shows the chosen piece,
and sends it (and shorter versions of it) straight to Ollama, printing Ollama's
FULL answer, including its error message. Nothing is changed.

Run from the project root:
    .\.venv\Scripts\python.exe diagnose_piece.py                       (Leave policy - 2026, piece 1)
    .\.venv\Scripts\python.exe diagnose_piece.py "Document title" 3   (another document / piece)
"""

import os
import sys

sys.path.insert(0, os.getcwd())

TITLE = sys.argv[1] if len(sys.argv) > 1 else "Leave policy - 2026"
PIECE = int(sys.argv[2]) if len(sys.argv) > 2 else 1


def fail(msg):
    print(f"STOPPED - {msg}")
    sys.exit(1)


try:
    from agent.src.eaip.config import get_settings
    from agent.src.eaip.services.document_processor import extract_text_from_file, chunk_text
except Exception as e:
    fail(f"could not load the app code ({e}). Run this from the project root folder.")
import httpx
from sqlalchemy import create_engine, inspect, text as sql

settings = get_settings()
db_url = next((str(getattr(settings, n)) for n in
               ("database_url", "db_url", "sqlalchemy_database_url", "sqlalchemy_database_uri", "postgres_url")
               if getattr(settings, n, None)), None)
engine = create_engine(db_url)
insp = inspect(engine)
table = next((t for t in insp.get_table_names()
              if {"doc_id", "title", "file_path"} <= {c["name"] for c in insp.get_columns(t)}), None)
with engine.connect() as c:
    row = c.execute(sql(f"SELECT file_path FROM {table} WHERE title = :t"), {"t": TITLE}).fetchone()
if not row:
    fail(f"no document titled '{TITLE}'")
path = row[0]
print(f"Document : {TITLE}\nFile     : {path}")
if not os.path.exists(path):
    fail("the file does not exist on disk")

text = extract_text_from_file(path)
pieces = chunk_text(text, chunk_size=512, chunk_overlap=50)   # same settings as the indexer
print(f"Pieces   : {len(pieces)}")
if PIECE >= len(pieces):
    fail(f"there is no piece {PIECE}")
p = pieces[PIECE]["text"]
print(f"\nPiece {PIECE}: {len(p)} characters, {len(p.split())} words")
print("First 400 characters (special characters shown as codes):")
print("  " + repr(p[:400]))
odd = sorted({ch for ch in p if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\n\t")})
print(f"Unusual characters in the piece: {[f'{ch!r} (U+{ord(ch):04X})' for ch in odd][:20] or 'none'}")
import re
longest_run = max((len(m.group(0)) for m in re.finditer(r"(.)\1*", p)), default=0)
print(f"Longest run of the same character: {longest_run}")

base = str(getattr(settings, "ollama_embed_base_url", None) or getattr(settings, "ollama_base_url", "http://localhost:11434")).rstrip("/")
model = str(getattr(settings, "local_embed_model", "mxbai-embed-large")).replace("ollama/", "")
print(f"\nOllama   : {base}  model={model}")


def try_embed(label, t):
    try:
        r = httpx.post(f"{base}/api/embeddings", json={"model": model, "prompt": t}, timeout=60)
        if r.status_code == 200:
            emb = r.json().get("embedding") or []
            print(f"  {label:34s} -> OK ({len(emb)} numbers)")
        else:
            print(f"  {label:34s} -> ERROR {r.status_code}: {r.text[:300]}")
    except Exception as e:
        print(f"  {label:34s} -> FAILED: {e}")


try_embed(f"whole piece ({len(p)} chars)", p)
for n in (800, 400, 200, 100):
    if len(p) > n:
        try_embed(f"first {n} characters", p[:n])
try_embed("last 200 characters", p[-200:])
try_embed("a normal sentence (control test)", "Employees are entitled to annual leave.")
print("\nNothing was changed.")
