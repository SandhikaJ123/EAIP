import pypdfium2 as pdfium
p = "/app/data/uploads/sharepoint/HR/sp_25f6480d-fd40-4898-b29a-17175bfd40df_01DMMB3KRPWVK7XS2BNBCLS4MROWYVPGWJ.pdf"
doc = pdfium.PdfDocument(p)
print("pages:", len(doc))
total = 0
for i in range(min(3, len(doc))):
    t = doc[i].get_textpage().get_text_range()
    total += len(t)
    print("page", i, "chars:", len(t))
    print(repr(t[:200]))
print("total chars in first pages:", total)
