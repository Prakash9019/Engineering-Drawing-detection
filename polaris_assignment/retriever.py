"""PDF ingestion, pre-retrieval ACL/version filters and BM25+vector RRF."""
import hashlib,json,math,os,re,time
from collections import Counter
from dataclasses import asdict,dataclass
from pathlib import Path
TOKEN_RE=re.compile(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*")
STOP={"a","an","and","are","as","at","be","before","by","does","for","from","how","in","is","it","of","on","or","the","this","to","what","which","with","would"}
DIM=384
@dataclass
class Chunk:
 chunk_id:str; doc_id:str; source:str; page_number:int; drawing_id:str|None; revision:str; status:str; section_type:str; allowed_roles:list[str]; text:str; tokens:list[str]
 def public(self):
  d=asdict(self); d.pop("tokens",None); return d
def tokenize(s): return [x.lower() for x in TOKEN_RE.findall(s) if x.lower() not in STOP]
def _split_page(text):
 lines=[re.sub(r"\s+"," ",x).strip() for x in text.splitlines()]
 lines=[x for x in lines if x and not x.startswith("[RECREATED SAMPLE DATA")]
 sentences=[]
 for line in lines:
  if len(line)<20: continue
  sentences.extend(x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])",line) if len(x.strip())>18)
 groups=[]; current=[]
 for sentence in sentences:
  current.append(sentence)
  if len(current)==2: groups.append(" ".join(current)); current=[]
 if current: groups.append(" ".join(current))
 return groups or ([text.strip()] if text.strip() else [])
def load_pdf_chunks(pdf_dir,manifest_path=None):
 started=time.perf_counter()
 try: from pypdf import PdfReader
 except ImportError as e: raise RuntimeError("Install pypdf from polaris_assignment/requirements.txt") from e
 pdf_dir=Path(pdf_dir); manifest_path=Path(manifest_path) if manifest_path else pdf_dir.parent/"documents.json"
 manifest=json.loads(manifest_path.read_text(encoding="utf-8")); chunks=[]
 for doc in manifest:
  path=pdf_dir/doc["filename"]
  if not path.exists(): raise FileNotFoundError(f"Missing {path}; run build_sample_pdfs.py")
  for page_no,page in enumerate(PdfReader(str(path)).pages,1):
   raw=page.extract_text() or ""; section=doc.get("pages",{}).get(str(page_no),"body")
   for ci,paragraph in enumerate(_split_page(raw),1):
    tokens=tokenize(paragraph)
    if tokens: chunks.append(Chunk(f"{doc['doc_id']}:p{page_no:02d}:c{ci:02d}",doc["doc_id"],doc["filename"],page_no,doc.get("drawing_id"),str(doc["revision"]),doc["status"],section,list(doc["allowed_roles"]),paragraph,tokens))
 return chunks,round((time.perf_counter()-started)*1000,3)
def _hash_vector(tokens):
 v=[0.0]*DIM
 for token in tokens:
  padded=f"^{token}$"; grams={padded[i:i+n] for n in (2,3,4) for i in range(max(0,len(padded)-n+1))}
  for gram in grams:
   h=hashlib.blake2b(gram.encode(),digest_size=8).digest(); idx=int.from_bytes(h[:4],"little")%DIM; v[idx]+=1.0 if h[4]&1 else -1.0
 norm=math.sqrt(sum(x*x for x in v)) or 1.0
 return [x/norm for x in v]
def _cos(a,b): return sum(x*y for x,y in zip(a,b))
def _vectors(texts):
 if os.getenv("POLARIS_USE_SENTENCE_TRANSFORMERS")=="1":
  try:
   from sentence_transformers import SentenceTransformer
   model=SentenceTransformer(os.getenv("POLARIS_EMBEDDING_MODEL","sentence-transformers/all-MiniLM-L6-v2"))
   return [list(map(float,x)) for x in model.encode(texts,normalize_embeddings=True,show_progress_bar=False)],"sentence-transformers"
  except Exception: pass
 return [_hash_vector(tokenize(x)) for x in texts],"hashed-char-ngram-fallback"
def prefilter(chunks,role="engineer",latest_only=True):
 eligible=[c for c in chunks if role in c.allowed_roles and (not latest_only or c.status.upper()!="SUPERSEDED")]
 if not latest_only:
  return eligible
 def revision_key(value):
  value=str(value).strip().upper()
  return (1,int(value)) if value.isdigit() else (0,value)
 latest={}
 for chunk in eligible:
  if chunk.drawing_id:
   current=latest.get(chunk.drawing_id)
   if current is None or revision_key(chunk.revision)>revision_key(current):
    latest[chunk.drawing_id]=chunk.revision
 return [c for c in eligible if not c.drawing_id or c.revision==latest[c.drawing_id]]
def _bm25(query_tokens,chunks):
 if not chunks:return []
 avg=sum(len(c.tokens) for c in chunks)/len(chunks) or 1
 df={t:sum(t in set(c.tokens) for c in chunks) for t in set(query_tokens)}; rows=[]
 for c in chunks:
  tf=Counter(c.tokens); score=0.0
  for t in query_tokens:
   f=tf[t]
   if f:
    idf=math.log(1+(len(chunks)-df[t]+.5)/(df[t]+.5)); score+=idf*(f*2.5)/(f+1.5*(.25+.75*len(c.tokens)/avg))
  rows.append((c,score))
 return sorted(rows,key=lambda x:(-x[1],x[0].chunk_id))
def hybrid_retrieve(query,chunks,top_k=3,role="engineer",latest_only=True,pin_notes=False,prefilter_enabled=True):
 t=time.perf_counter(); candidates=prefilter(chunks,role,latest_only) if prefilter_enabled else list(chunks); pre_ms=(time.perf_counter()-t)*1000
 t=time.perf_counter(); qt=tokenize(query); bm=_bm25(qt,candidates); vecs,backend=_vectors([query]+[c.text for c in candidates]); qv=vecs[0]
 ds=sorted([(_cos(qv,v),c) for c,v in zip(candidates,vecs[1:])],key=lambda x:(-x[0],x[1].chunk_id))
 br={c.chunk_id:i for i,(c,_) in enumerate(bm,1)}; dr={c.chunk_id:i for i,(_,c) in enumerate(ds,1)}
 bs={c.chunk_id:s for c,s in bm}; vs={c.chunk_id:s for s,c in ds}; ranked=[]
 for c in candidates:
  score=1/(60+br[c.chunk_id])+1/(60+dr[c.chunk_id])
  ranked.append((score,c))
 ranked.sort(key=lambda x:(-x[0],x[1].chunk_id)); all_rows=[]
 for rank,(score,c) in enumerate(ranked,1):
  all_rows.append({**c.public(),"rank":rank,"rrf_score":round(score,8),"bm25_rank":br[c.chunk_id],"bm25_score":round(bs[c.chunk_id],6),"vector_rank":dr[c.chunk_id],"vector_score":round(vs[c.chunk_id],6),"pinned":False})
 selected=[dict(x) for x in all_rows[:top_k]]
 if pin_notes:
  selected_ids={x["chunk_id"] for x in selected}
  scopes={(x["drawing_id"],x["revision"]) for x in selected if x["drawing_id"] and x["status"]=="AFC"}
  # If top-k contains no component-register chunk, use the best lexical component match.
  # This keeps note pinning drawing-scoped without requiring the note itself to win top-k.
  if not scopes:
   component_matches=[x for x in all_rows if x["section_type"]=="component_register" and x["status"]=="AFC" and x["drawing_id"] and x["bm25_score"]>0]
   if component_matches:
    best=component_matches[0]
    scopes={(best["drawing_id"],best["revision"])}
  for item in all_rows:
   if item["section_type"]=="governing_rule" and item["status"]=="AFC" and (item["drawing_id"],item["revision"]) in scopes:
    if item["chunk_id"] not in selected_ids:
     selected.append(dict(item,pinned=True)); selected_ids.add(item["chunk_id"])
    else:
     for chosen in selected:
      if chosen["chunk_id"]==item["chunk_id"]: chosen["pinned"]=True
 ret_ms=(time.perf_counter()-t)*1000
 return {"candidates":candidates,"retrieved_chunks":selected,"all_ranked_scores":all_rows,"prefilter_ms":round(pre_ms,3),"retrieve_ms":round(ret_ms,3),"vector_backend":backend,"candidate_count":len(candidates)}
