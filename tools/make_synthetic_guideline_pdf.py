"""Create a SYNTHETIC 3-page guideline PDF for the 'administrator uploads a guideline' demo and tests.
It is clearly labelled as not real guidance. Usage: python tools/make_synthetic_guideline_pdf.py [out.pdf]"""
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

PAGES = [
    ("SYNTHETIC DEMO DOCUMENT - NOT OFFICIAL GUIDANCE",
     ["Demo District Field Note for ASHA Vaani (synthetic).", "Publisher: ASHA Vaani demo team. Version: demo-1.",
      "This document exists only to demonstrate PDF upload and page citations.", "Do not use it for patient care."]),
    ("Section 2. Monsoon household visit checklist",
     ["During the monsoon household visit, check that stored drinking water is covered.",
      "Ask whether anyone in the household has had fever in the last week and tell the ANM.",
      "Remind the family to sleep under a mosquito net and to remove standing water near the house.",
      "Record the checklist in the visit notes."]),
    ("Section 3. Paper registers",
     ["Visits recorded in ASHA Vaani replace the duplicate entry in the paper visit register for this demo district.",
      "The ANM prints the monthly summary from the reports screen."]),
]


def make(out: Path) -> Path:
    c = canvas.Canvas(str(out), pagesize=A4)
    c.setTitle("Demo District Field Note (SYNTHETIC)")
    for title, lines in PAGES:
        c.setFont("Helvetica-Bold", 15)
        c.drawString(60, 780, title)
        c.setFont("Helvetica", 11)
        for i, ln in enumerate(lines):
            c.drawString(60, 745 - i * 20, ln)
        c.setFont("Helvetica-Oblique", 9)
        c.drawString(60, 40, "SYNTHETIC - for demonstration only")
        c.showPage()
    c.save()
    return out


if __name__ == "__main__":
    print(make(Path(sys.argv[1] if len(sys.argv) > 1 else "backend/knowledge/demo/synthetic_guideline.pdf")))
