"""
Checks whether a PDF's pages actually contain font/text objects,
or whether they're built from vector paths/shapes with no real text data.
Run with: uv run python check_pdf_fonts.py "path\to\file.pdf"
"""
import sys
import fitz  # PyMuPDF

if len(sys.argv) < 2:
    print("Usage: uv run python check_pdf_fonts.py <path_to_pdf>")
    sys.exit(1)

pdf_path = sys.argv[1]
doc = fitz.open(pdf_path)

print(f"File: {pdf_path}")
print(f"Pages: {len(doc)}\n")

for i, page in enumerate(doc):
    fonts = page.get_fonts()
    words = page.get_text("words")
    drawings = page.get_drawings()
    images = page.get_images()
    print(f"--- Page {i+1} ---")
    print(f"  Fonts embedded on this page: {len(fonts)}")
    for f in fonts:
        print(f"    {f}")
    print(f"  Extractable word count: {len(words)}")
    print(f"  Vector drawing objects (paths/shapes): {len(drawings)}")
    print(f"  Embedded images: {len(images)}")
    print()

print("Interpretation:")
print("- If Fonts = 0 and Vector drawings is high -> text was converted to shapes (outlined), OCR needed.")
print("- If Fonts > 0 but word count = 0 -> broken/non-standard font encoding, still likely needs OCR.")
print("- If Images > 0 and covers most of page -> scanned/photographed page, OCR needed.")