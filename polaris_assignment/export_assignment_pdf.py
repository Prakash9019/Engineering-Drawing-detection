"""Export the current assignment Markdown into the committed PDF path."""
from pathlib import Path
import re
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Preformatted
ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/"POLARIS_ASSIGNMENT.md"
OUTPUT=ROOT/"Loka_Surya_Prakash_Pentakota_Polaris_Aviation_RAG_Assignment.pdf"
def inline(value):
 text=escape(value).replace(chr(96),"")
 text=re.sub(r"\*\*(.+?)\*\*",r"<b>\1</b>",text)
 text=re.sub(r"\*(.+?)\*",r"<i>\1</i>",text)
 return text
def export():
 styles=getSampleStyleSheet()
 styles.add(ParagraphStyle(name="BodyCompact",parent=styles["BodyText"],fontSize=7.3,leading=8.7,spaceAfter=2.4))
 styles.add(ParagraphStyle(name="H1Compact",parent=styles["Heading1"],fontSize=11.2,leading=13,spaceBefore=6,spaceAfter=3,textColor=colors.HexColor("#1e3a8a")))
 styles.add(ParagraphStyle(name="H2Compact",parent=styles["Heading2"],fontSize=9,leading=10,spaceBefore=4,spaceAfter=2,textColor=colors.HexColor("#334155")))
 styles.add(ParagraphStyle(name="CodeCompact",fontName="Courier",fontSize=5.8,leading=7,leftIndent=7,spaceAfter=3))
 story=[]; para=[]; code=False; code_lines=[]; fence=chr(96)*3
 def flush():
  nonlocal para
  if para:
   story.append(Paragraph(inline(" ".join(para)),styles["BodyCompact"])); para=[]
 for line in SOURCE.read_text(encoding="utf-8").splitlines():
  if line.strip().startswith(fence):
   flush()
   if code:
    if code_lines: story.append(Preformatted("\n".join(code_lines),styles["CodeCompact"]))
    code_lines=[]; code=False
   else: code=True
   continue
  if code: code_lines.append(line); continue
  if not line.strip(): flush(); continue
  if line.startswith("# "): flush(); story.append(Paragraph(inline(line[2:]),styles["Title"])); continue
  if line.startswith("## "): flush(); story.append(Paragraph(inline(line[3:]),styles["H1Compact"])); continue
  if line.startswith("### "): flush(); story.append(Paragraph(inline(line[4:]),styles["H2Compact"])); continue
  if line.startswith("> "): flush(); story.append(Paragraph(inline(line[2:]),styles["BodyCompact"])); continue
  if line.startswith("- ") or re.match(r"^\d+\.\s",line):
   flush(); item=re.sub(r"^\d+\.\s|^- ","",line); story.append(Paragraph("• "+inline(item),styles["BodyCompact"])); continue
  if line.startswith("|"): flush(); story.append(Paragraph(inline(line.replace("|","  •  ")),styles["BodyCompact"])); continue
  para.append(line.strip())
 flush()
 def footer(canvas,doc):
  canvas.saveState(); canvas.setFont("Helvetica",6); canvas.setFillColor(colors.grey)
  canvas.drawString(13*mm,7*mm,"Polaris Aviation — synthetic sample-data case study")
  canvas.drawRightString(A4[0]-13*mm,7*mm,f"Page {doc.page}"); canvas.restoreState()
 SimpleDocTemplate(str(OUTPUT),pagesize=A4,rightMargin=12*mm,leftMargin=12*mm,topMargin=11*mm,bottomMargin=12*mm).build(story,onFirstPage=footer,onLaterPages=footer)
 print(f"Exported {OUTPUT}")
if __name__=="__main__": export()
