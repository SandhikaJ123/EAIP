mods = ["markdown2","structlog","bcrypt","jose","PyPDF2","pdfplumber","celery",
        "cohere","qdrant_client","redis","sqlalchemy","anthropic","fitz",
        "pytesseract","camelot","passlib","langchain","langgraph","fastapi",
        "weasyprint","duckdb","pandas","numpy","bs4","httpx","jinja2"]
missing = []
for m in mods:
    try:
        __import__(m)
    except Exception as e:
        missing.append((m, type(e).__name__))
print("MISSING:", missing if missing else "none")
