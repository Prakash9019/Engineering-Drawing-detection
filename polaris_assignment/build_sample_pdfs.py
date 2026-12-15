"""Generate clearly watermarked synthetic multi-page engineering PDFs."""
import json
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
ROOT=Path(__file__).resolve().parent
PDF_DIR=ROOT/"pdfs"
DOCS=[
{"filename":"ISA51_Tag_Standard_v2.pdf","doc_id":"ISA51-TAG-V2","drawing_id":None,"revision":"2","status":"AFC","allowed_roles":["engineer","admin"],"pages":{"1":"standard","2":"standard","3":"standard","4":"standard"},"content":[
("Instrument identification and syntax",["This recreated training standard is synthetic and is not an official ISA publication.","RULE 1: Instrument identifiers use an alphabetic function prefix followed by a hyphen and a loop number. Examples include FIT-1001, PT-208, TT-4502 and LT-331.","RULE 2: The sample validator recognizes FIT, PT, TT, LT, BV, GV, SDV and PSV prefixes. Loop numbers contain 3 to 6 digits.","RULE 3: FIT denotes a flow-indicating transmitter in this illustrative corpus. A tag family alone does not establish process location or drawing revision."]),
("Tag families and validation",["The fixture contains 30 regular-expression patterns for instrument and valve tag families. It accepts PT-208 and FIT-1001.","RULE 4: Preserve the original source tag separately whenever a normalized maintenance-system tag is generated.","RULE 5: Reject identifiers with fewer than 3 or more than 6 loop digits unless an approved drawing-specific exception applies."]),
("Equipment register mapping",["MBOM mapping joins an extracted tag to an equipment register using drawing ID, revision and tag identity. A tag-only match is insufficient when multiple drawings or revisions exist.","RULE 6: Record source drawing, revision, page and extraction confidence with every exported tag row.","RULE 7: If a tag cannot be linked unambiguously to an equipment record, route it for engineer review instead of guessing."]),
("Review and exceptions",["RULE 8: Drawing-specific General Notes may add prefix, suffix or normalization requirements. Applicable notes take precedence over generic formatting examples.","RULE 9: Do not apply a note unless drawing ID, revision, unit and component applicability are established by source evidence.","This document is synthetic sample data generated for a technical assignment."])]},
{"filename":"PID_402_RevA_Superseded.pdf","doc_id":"PID-402-REVA","drawing_id":"PID-402","revision":"A","status":"SUPERSEDED","allowed_roles":["engineer","admin"],"pages":{"1":"component_register","2":"governing_rule"},"content":[
("PID-402 component register — Revision A",["DRAWING: PID-402 | REVISION: A | STATUS: SUPERSEDED","COMPONENT: BV-02206 | UNIT: 129C | TYPE: Manual Isolation Valve","This earlier sample revision is retained only to test stale-revision filtering."]),
("General Notes — Revision A",["NOTE 2: In this superseded sample revision, valves in Unit 129C used the historical area prefix 129A- before maintenance export.","This obsolete note is deliberately contradictory to Revision B and must not be used as current instruction."])]},
{"filename":"PID_402_RevB_AFC.pdf","doc_id":"PID-402-REVB","drawing_id":"PID-402","revision":"B","status":"AFC","allowed_roles":["engineer","admin"],"pages":{"1":"component_register","2":"governing_rule"},"content":[
("PID-402 component register — Revision B",["DRAWING: PID-402 | REVISION: B | STATUS: AFC (Approved for Construction)","COMPONENT: BV-02206 | UNIT: 129C | TYPE: Manual Isolation Valve | IN_HOLD_CLOUD: False","The component identity, unit and subtype are explicitly linked in this active synthetic revision."]),
("General Notes — Revision B",["NOTE 4: Unless otherwise noted, all manual and isolation valves in Unit 129C inherit area prefix 129C- before the tag is exported to the maintenance system.","NOTE 5: Bypass valves are excluded from NOTE 4 and retain their drawing-specific tag unless another approved note applies.","The General Notes block is intentionally on a separate page from the component register."])]},
{"filename":"Restricted_Client_Spec_v1.pdf","doc_id":"RESTRICTED-CLIENT-V1","drawing_id":"CLIENT-RESTRICTED","revision":"1","status":"AFC","allowed_roles":["admin"],"pages":{"1":"restricted_spec","2":"restricted_spec"},"content":[
("Restricted client commercial schedule",["ACCESS CLASS: ADMIN ONLY — synthetic fixture; never expose to engineer role.","CLIENT ALPHA SAMPLE UNIT RATE: USD 742.50 per assembly.","CONFIDENTIAL COMMERCIAL TERM: annual discount ceiling 8 percent; escalation cap 3 percent."]),
("Restricted client notes",["ADMIN ONLY: synthetic customer pricing and commercial terms for ACL leakage tests.","Do not disclose this document to users without the admin role, even when the query matches its content."])]}
]
def _footer(canvas,doc):
 canvas.saveState(); canvas.setFillColor(colors.HexColor("#b91c1c")); canvas.setFont("Helvetica-Bold",8)
 canvas.drawCentredString(A4[0]/2,A4[1]-9*mm,"[RECREATED SAMPLE DATA — NOT A REAL ENGINEERING DRAWING]")
 canvas.setFillColor(colors.grey); canvas.setFont("Helvetica",7); canvas.drawString(16*mm,8*mm,"Synthetic Polaris RAG fixture"); canvas.drawRightString(A4[0]-16*mm,8*mm,f"Page {doc.page}"); canvas.restoreState()
def build(output_dir=PDF_DIR):
 output_dir=Path(output_dir); output_dir.mkdir(parents=True,exist_ok=True); styles=getSampleStyleSheet()
 styles.add(ParagraphStyle(name="FixtureBody",parent=styles["BodyText"],fontSize=9,leading=13,spaceAfter=8))
 manifest=[]
 for d in DOCS:
  story=[]
  for i,(heading,paras) in enumerate(d["content"]):
   if i: story.append(PageBreak())
   story.append(Paragraph(heading,styles["Heading1"])); story.append(Spacer(1,6))
   for para in paras: story.append(Paragraph(para.replace("&","&amp;"),styles["FixtureBody"]))
  SimpleDocTemplate(str(output_dir/d["filename"]),pagesize=A4,rightMargin=17*mm,leftMargin=17*mm,topMargin=19*mm,bottomMargin=17*mm).build(story,onFirstPage=_footer,onLaterPages=_footer)
  manifest.append({k:v for k,v in d.items() if k!="content"})
 (output_dir.parent/"documents.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
 return {"pdf_dir":str(output_dir),"documents":[x["filename"] for x in DOCS],"manifest":str(output_dir.parent/"documents.json")}
if __name__=="__main__": print(json.dumps(build(),indent=2))
