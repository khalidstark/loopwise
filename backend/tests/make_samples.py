"""Write samples/loops-lecture.pdf and samples/loops-quiz.txt from the demo lesson, for trying the upload path."""
import re
from pathlib import Path

from fpdf import FPDF

from app.demo import QUESTIONS, SLIDES

out = Path(__file__).resolve().parent.parent.parent / "samples"
pdf = FPDF(orientation="L", format="A5")
pdf.set_auto_page_break(True, margin=12)
for title, body in SLIDES:
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 20)
    pdf.multi_cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    code = False
    for line in body.split("\n"):
        if line.startswith("```"):
            code = not code
            continue
        pdf.set_font("Courier" if code else "Helvetica", "", 11 if code else 12)
        text = line if code else re.sub(r"[*`]", "", line)
        pdf.multi_cell(0, 6, text or " ", new_x="LMARGIN", new_y="NEXT")
pdf.output(str(out / "loops-lecture.pdf"))

lines = ["Loops quiz", ""]
for number, q in enumerate(QUESTIONS, start=1):
    lines.append(f"{number}. " + q["prompt"].replace("```python\n", "").replace("```", ""))
    lines += [f"   {'abcd'[i]}) {o}" for i, o in enumerate(q["options"])]
    lines.append("")
lines.append("Answer key: " + ", ".join(f"{n}{'abcd'[q['correct_index']]}" for n, q in enumerate(QUESTIONS, start=1)))
(out / "loops-quiz.txt").write_text("\n".join(lines))
print("wrote", [p.name for p in out.iterdir()])
