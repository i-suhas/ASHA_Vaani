Put official guideline PDFs here (e.g. MoHFW ANC guidelines, HBNC, Immunization Handbook), each with an
optional sidecar `<same-name>.meta.json`:

    {"title": "Guidelines for Antenatal Care ... ", "version": "2010", "publisher": "MoHFW", "programs": ["ANC"], "lang": "en"}

Then call POST /api/rag/reindex (ANM/supervisor) or restart the server. Answers will cite title, version and page.
No PDFs are bundled with this repository — download them from the official source yourself.
