"""
Diagnostic script: tries extracting text from a PDF using several
different libraries, so we can see which ones succeed vs fail.
Run with: uv run python test_pdf_extraction.py "path\to\AMEX_report.pdf"
"""
import sys

if len(sys.argv) < 2:
    print("Usage: uv run python test_pdf_extraction.py <path_to_pdf>")
    sys.exit(1)

pdf_path = sys.argv[1]

print(f"Testing extraction on: {pdf_path}\n")
print("=" * 60)

# Method 1: PyPDF2 (what the app currently uses)
print("\n--- PyPDF2 ---")
try:
    from PyPDF2 import PdfReader
    reader = PdfReader(pdf_path)
    text = ""
    for page in reader.pages:
        text += page.extract_text() or ""
    print(f"Characters extracted: {len(text)}")
    print(f"First 200 chars: {text[:200]!r}")
except Exception as e:
    print(f"FAILED: {e}")

# Method 2: pdfplumber
print("\n--- pdfplumber ---")
try:
    import pdfplumber
    text = ""
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text += page.extract_text() or ""
    print(f"Characters extracted: {len(text)}")
    print(f"First 200 chars: {text[:200]!r}")
except Exception as e:
    print(f"FAILED: {e}")

# Method 3: PyMuPDF (fitz)
print("\n--- PyMuPDF (fitz) ---")
try:
    import fitz
    doc = fitz.open(pdf_path)
    text = ""
    for page in doc:
        text += page.get_text()
    print(f"Characters extracted: {len(text)}")
    print(f"First 200 chars: {text[:200]!r}")
except Exception as e:
    print(f"FAILED: {e}")

print("\n" + "=" * 60)
print("Done. Whichever method got real characters is a viable replacement.")