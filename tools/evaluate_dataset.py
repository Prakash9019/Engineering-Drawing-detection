"""Compute tag-set precision/recall/F1 on reviewer-labelled drawing annotations."""
from __future__ import annotations
import argparse,json
from pathlib import Path

def normalize(value:str)->str:
    return "".join(str(value).upper().split())

def score(expected:list[str],predicted:list[str])->dict:
    truth={normalize(v) for v in expected if normalize(v)}
    pred={normalize(v) for v in predicted if normalize(v)}
    tp=len(truth & pred);fp=len(pred-truth);fn=len(truth-pred)
    precision=tp/(tp+fp) if tp+fp else (1.0 if not truth else 0.0)
    recall=tp/(tp+fn) if tp+fn else 1.0
    f1=2*precision*recall/(precision+recall) if precision+recall else 0.0
    return {"tp":tp,"fp":fp,"fn":fn,"precision":precision,"recall":recall,"f1":f1,
            "missed_tags":sorted(truth-pred),"extra_tags":sorted(pred-truth)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--annotations",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    per=[];totals={"tp":0,"fp":0,"fn":0}
    for line_no,line in enumerate(args.annotations.read_text(encoding="utf-8").splitlines(),1):
        if not line.strip():continue
        item=json.loads(line)
        for key in ("drawing_id","ground_truth_tags","predicted_tags"):
            if key not in item:raise ValueError(f"Line {line_no}: missing {key}")
        result=score(item["ground_truth_tags"],item["predicted_tags"])
        per.append({"drawing_id":item["drawing_id"],**result})
        for key in totals:totals[key]+=result[key]
    aggregate=score_from_counts(totals)
    report={"schema_version":"1","annotation_file":args.annotations.name,
            "drawing_count":len(per),"aggregate":{**totals,**aggregate},"per_drawing":per,
            "limitations":["Exact normalized tag matching only; no box, hierarchy, OCR, scope or stage attribution metrics."]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2),encoding="utf-8")

def score_from_counts(counts):
    tp,fp,fn=counts["tp"],counts["fp"],counts["fn"]
    p=tp/(tp+fp) if tp+fp else 1.0
    r=tp/(tp+fn) if tp+fn else 1.0
    f=2*p*r/(p+r) if p+r else 0.0
    return {"precision":p,"recall":r,"f1":f}

if __name__=="__main__":main()
