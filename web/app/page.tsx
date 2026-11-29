"use client";
import { ChangeEvent, FormEvent, useEffect, useMemo, useState } from "react";
const API=process.env.NEXT_PUBLIC_API_URL||"http://127.0.0.1:8000";
const STAGES=[
 ["1","Format detection","Raster / PDF inspection and image enhancement"],
 ["2","Title & revision","Drawing metadata and extraction-scope decision"],
 ["3","Revision clouds","Gemini localization with OpenCV refinement"],
 ["4","Notes intelligence","Notes, abbreviations and drawing rules"],
 ["5","SOW scope memory","Excel symbol register and scope rules"],
 ["6","Table extraction","Tag lists and engineering schedules"],
 ["7","Candidate extraction","SAHI patches, Gemini vision and OCR"],
 ["8","Geometric association","Leader lines, pipes and spatial relationships"],
 ["9","Hierarchy graph","Equipment tree, pipelines and control loops"],
 ["10","Validation & dedup","ISA rules, register checks and duplicate resolution"],
 ["11","CEDM normalization","Canonical tags and Annexure-4 mapping"],
 ["12","Confidence routing","Auto-accept, human review and deliverables"],
] as const;
type EventItem={event:string;step?:string;eval_id?:string;status?:string;timestamp?:string;event_id?:number;decision_id?:string;decision?:string};
type Job={job_id:string;status:string;input_name:string;payload?:{message?:string;artifacts?:string[];pair_evals?:Array<{eval_id:string;status:string;model_calls:number}>;extraction_scope?:string;workflow_phase?:string};events?:EventItem[]};
type StageInsight={stage:string;artifact:string;summary:string;details:Record<string,string>;preview?:string};
const STEP_EVENTS:string[][]=[
 ["1_format_detection"],["2_title_revision"],["3_revision_clouds"],["4_notes_context"],
 ["5_scope_memory"],["6_table_extraction"],["7_full_sheet_candidates","7b_cloud_scope_candidates"],
 ["8_full_sheet_geometry","8b_cloud_scope_geometry"],["9_hierarchy_graph","9b_hierarchy_deliverables"],
 ["10_validation","10b_deduplication"],["11_cedm_normalization"],
 ["12_confidence_routing","12b_reporting","12c_comparison","12d_visualization"]
];
function stageStatus(i:number,events:EventItem[],status:string){
 if(i===2&&status==="awaiting_cloud_review")return "review";
 const related=events.filter(e=>STEP_EVENTS[i].includes(e.step||""));
 if(related.some(e=>e.event==="logical_step.completed"))return "done";
 if(related.some(e=>e.event==="logical_step.started"))return status==="failed"?"failed":"running";
 return "pending";
}
async function apiFetch(path:string,init:RequestInit={}){
 const headers=new Headers(init.headers||{});
 return fetch(API+path,{...init,headers,cache:"no-store"});
}
export default function Home(){
 const [drawing,setDrawing]=useState<File|null>(null),[register,setRegister]=useState<File|null>(null),[sow,setSow]=useState<File|null>(null);
 const [workers,setWorkers]=useState("1"),[job,setJob]=useState<Job|null>(null);
 const [insights,setInsights]=useState<StageInsight[]>([]);
 const [submitting,setSubmitting]=useState(false),[error,setError]=useState(""),[dragging,setDragging]=useState(false);
 const [approving,setApproving]=useState(false);
 const events=job?.events||[];
 const evaluations=useMemo(()=>{
  const seen=new Map<string,{eval_id:string;status:string;model_calls:number}>();
  for(const e of events)if(e.event==="eval.completed"&&e.eval_id)seen.set(e.eval_id,{eval_id:e.eval_id,status:e.status||"UNKNOWN",model_calls:0});
  for(const e of job?.payload?.pair_evals||[])seen.set(e.eval_id,e);
  return Array.from(seen.values());
 },[events,job?.payload?.pair_evals]);
 useEffect(()=>{
  if(!job?.job_id||["completed","failed","cancelled"].includes(job.status))return;
  let source:EventSource|undefined;
  let active=true;
  const load=async()=>{
   try{const r=await apiFetch("/api/jobs/"+job.job_id);if(r.ok&&active)setJob(await r.json());}catch{/* reconnect on next render */}
  };
  const connect=()=>{
   if(!active)return;
   const url=new URL(API+"/api/jobs/"+job.job_id+"/events");
   source=new EventSource(url.toString());
   const append=(event:MessageEvent)=>{try{const item=JSON.parse(event.data) as EventItem;setJob(current=>current?{...current,events:[...(current.events||[]),item]}:current);}catch{/* ignore malformed telemetry */}};
   const terminal=()=>{source?.close();void load();};
   source.onmessage=append;
   ["eval.completed","logical_step.started","logical_step.completed","job.started","job.completed","job.failed","job.retry_queued","scope.routed","stage.started","stage.finished","human_review.decision"].forEach(name=>source?.addEventListener(name,append as EventListener));
   source.addEventListener("stream.end",terminal);
   source.onerror=()=>{source?.close();void load();};
   return ()=>source?.close();
  };
  const cleanup=connect();
  const poll=job.status==="awaiting_cloud_review"?window.setInterval(load,2000):undefined;
  return()=>{active=false;source?.close();if(poll)window.clearInterval(poll);if(typeof cleanup==="function")cleanup();};
 },[job?.job_id,job?.status]);
 useEffect(()=>{
  if(!job?.job_id){setInsights([]);return;}
  let active=true;
  const load=async()=>{try{const r=await apiFetch("/api/jobs/"+job.job_id+"/stage-insights");if(r.ok&&active){const data=await r.json();setInsights(data.stages||[]);}}catch{/* retain the last useful stage output */}};
  void load();const poll=window.setInterval(load,2000);
  return()=>{active=false;window.clearInterval(poll);};
 },[job?.job_id,job?.status]);
 async function submit(e:FormEvent){
  e.preventDefault();if(!drawing){setError("Choose a drawing file first.");return;}
  setSubmitting(true);setError("");setJob(null);
  const body=new FormData();body.set("drawing",drawing);body.set("workers",workers);
  if(register)body.set("register",register);if(sow)body.set("sow",sow);
  try{
   const r=await apiFetch("/api/jobs",{method:"POST",body,headers:{"Idempotency-Key":crypto.randomUUID()}});
   const data=await r.json();if(!r.ok)throw new Error(data.detail||"Could not enqueue workflow.");
   const initial=await apiFetch(data.status_url);if(!initial.ok)throw new Error("Could not load job status.");
   setJob(await initial.json());
  }catch(ex){setError(ex instanceof Error?ex.message:"Unexpected API error.");}
  finally{setSubmitting(false);}
 }
 async function quickApproveClouds(){
  if(!job?.job_id)return;
  setApproving(true);setError("");
  try{
   const resData=await apiFetch("/api/jobs/"+job.job_id+"/cloud-review/data");
   if(!resData.ok)throw new Error("Could not fetch detected cloud review data.");
   const data=await resData.json();
   const payload={
    clouds:(data.clouds||[]).map((c:any)=>({
     id:c.id,source:c.source,status:c.status||"approved",confidence:c.confidence,
     polygon_display:c.polygon,polygon_img:c.polygonImg||null,polygon_json:c.polygonJson||null,
    })),
    deleted_ids:[],
    edit_summary:{original_count:data.clouds?.length||0,approved:data.clouds?.length||0,deleted:0,added:0,modified:0,merged:0},
   };
   const res=await apiFetch("/api/jobs/"+job.job_id+"/cloud-review",{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload),
   });
   if(!res.ok){
    const err=await res.json();
    throw new Error(err.detail||"Approval failed.");
   }
   const updated=await apiFetch("/api/jobs/"+job.job_id);
   if(updated.ok)setJob(await updated.json());
  }catch(err:any){
   setError(err?.message||"Failed to approve revision clouds.");
  }finally{
   setApproving(false);
  }
 }
 function picker(setter:(file:File|null)=>void){return(e:ChangeEvent<HTMLInputElement>)=>setter(e.target.files?.[0]||null);}
 const done=STAGES.filter((_,i)=>stageStatus(i,events,job?.status||"queued")==="done").length;
 const progress=Math.round(done/STAGES.length*100);
 const evalNames=["Format + title","Clouds + notes","SOW + tables","Extraction + geometry","Hierarchy + validation","Normalization + routing"];
 const evalIds=["eval_01_format_title","eval_02_cloud_notes","eval_03_scope_tables","eval_04_extraction_geometry","eval_05_hierarchy_validation","eval_06_normalization_routing"];
 const downloads=["final_tags.xlsx","final_hierarchy.xlsx","hierarchy_viewer.html","hierarchy_graph.html","eval_coverage_report.json","final_tags_vs_annexure4.xlsx","human_review_queue.json","overlay_approved.jpg","stages/dup_filtered_overview.jpg"];
 const artifactUrl=(file:string)=>API+"/api/jobs/"+job?.job_id+"/files/"+file.split("/").map(encodeURIComponent).join("/");
 const previewUrl=(file:string)=>API+"/api/jobs/"+job?.job_id+"/preview/"+file.split("/").map(encodeURIComponent).join("/");
 return <main className="shell">
  <header className="topbar"><a className="brand" href="#"><span className="brand-mark">CD</span><span>CDCI <small>DRAWING INTELLIGENCE</small></span></a><div className="top-status"><span className="status-dot"/> LOCAL WORKER QUEUE</div></header>
  <section className="hero"><div className="eyebrow">ENGINEERING DOCUMENT AUTOMATION <span>•</span> LANGGRAPH WORKFLOW</div><h1>From complex P&amp;ID drawings<br/><em>to structured engineering data.</em></h1><p>Submit a drawing to the durable queue, watch the 12-stage DAG, inspect paired quality gates and review the final deliverables.</p></section>
  <section className="workspace">
   <aside className="panel upload-panel"><div className="panel-heading"><div><span className="kicker">01 / INPUT</span><h2>Start a new extraction</h2></div><span className="tag">PDF · RASTER</span></div>
    <form onSubmit={submit}>
     <label className={"dropzone "+(dragging?"dragging":"")} onDragOver={e=>{e.preventDefault();setDragging(true);}} onDragLeave={()=>setDragging(false)} onDrop={e=>{e.preventDefault();setDragging(false);const f=e.dataTransfer.files?.[0];if(f)setDrawing(f);}}>
      <input type="file" accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff" onChange={picker(setDrawing)}/><span className="upload-icon">↑</span><strong>{drawing?drawing.name:"Drop your drawing here"}</strong><span>{drawing?(drawing.size/1024/1024).toFixed(2)+" MB selected":"or browse · PDF, PNG, JPG, TIFF"}</span>
     </label>
     <div className="file-row"><label>Annexure-4 register <small>Optional · repository sample by default</small><input type="file" accept=".xlsx,.xlsm" onChange={picker(setRegister)}/>{register&&<span className="file-selected">{register.name}</span>}</label>
      <label>Scope of Work workbook <small>Optional · repository sample by default</small><input type="file" accept=".xlsx,.xlsm" onChange={picker(setSow)}/>{sow&&<span className="file-selected">{sow.name}</span>}</label></div>
     <label className="worker-setting">SAHI patch workers<select value={workers} onChange={e=>setWorkers(e.target.value)}><option value="1">1 · Conservative / free-tier</option><option value="2">2 · Balanced</option><option value="4">4 · Faster</option><option value="8">8 · High concurrency</option></select></label>
     <button className="primary-button" type="submit" disabled={submitting||!drawing}>{submitting?"Submitting…":"Queue extraction workflow"} <span>↗</span></button>
     {error&&<div className="error-box">{error}</div>}<p className="fineprint">Gemini credentials remain on the worker. API key is sent as a request header and is not stored in the job payload.</p>
    </form></aside>
   <section className="panel pipeline-panel"><div className="panel-heading"><div><span className="kicker">02 / ORCHESTRATION</span><h2>12-stage processing pipeline</h2></div><span className="tag">6 PAIRED EVALS</span></div>
    <div className="pipeline-summary"><div><strong>{String(done).padStart(2,"0")}<small> / 12</small></strong><span>{job?.status==="awaiting_cloud_review"?"Awaiting cloud review":"Stages complete"}</span></div><div className="progress-track"><span style={{width:progress+"%"}}/></div><span className="progress-value">{progress}%</span></div>
    <div className="stage-list">{STAGES.map((s,i)=>{const status=stageStatus(i,events,job?.status||"queued");return <div className={"stage "+status} key={s[0]}><div className="stage-number">{status==="done"?"✓":s[0]}</div><div className="stage-copy"><strong>{s[1]}</strong><span>{s[2]}</span></div><span className="stage-state">{status.toUpperCase()}</span></div>;})}</div>
   </section>
  </section>
  <section className="panel artifact-feed"><div className="panel-heading"><div><span className="kicker">03 / LIVE OUTPUTS</span><h2>What the pipeline has produced</h2></div><span className="tag">NO EXTRA MODEL CALLS</span></div>
   {!job?<div className="empty-state">Stage summaries and visual evidence appear here as each artifact is written.</div>:insights.length===0?<div className="empty-state">Waiting for the first stage artifact. This panel updates while processing continues.</div>:<div className="insight-grid">{insights.map(insight=>{const index=STEP_EVENTS.findIndex(steps=>steps.includes(insight.stage));const status=index>=0?stageStatus(index,events,job.status):"done";return <article className="insight-card" key={insight.stage}><div className="insight-head"><span>STEP {index>=0?index+1:"•"}</span><small className={status}>{status==="review"?"REVIEW READY":status.toUpperCase()}</small></div><strong>{STAGES[index>=0?index:0][1]}</strong><p>{insight.summary}</p>{insight.preview&&<img src={previewUrl(insight.preview)} alt={insight.summary}/>}<dl>{Object.entries(insight.details).map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl><code>{insight.artifact}</code></article>;})}</div>}
  </section>
  <section className="lower-grid">
   <div className="panel telemetry-panel"><div className="panel-heading"><div><span className="kicker">04 / QUALITY GATES</span><h2>Paired-step evaluations</h2></div><span className="tag">0 EXTRA LLM CALLS</span></div><p className="muted">Deterministic checks validate artefact contracts, candidate geometry, hierarchy and unique review identifiers.</p>
    <div className="eval-grid">{evalNames.map((name,i)=>{const r=evaluations.find(x=>x.eval_id===evalIds[i]);return <div className="eval-item" key={name}><span>EVAL 0{i+1}</span><strong>{name}</strong><small className={r?.status==="PASS"?"pass":""}>{r?.status||"PENDING"}</small></div>;})}</div>
   </div>
   <div className="panel job-panel"><div className="panel-heading"><div><span className="kicker">05 / RUN STATUS</span><h2>Execution summary</h2></div></div>
    {!job?<div className="empty-state">Your queued job and execution summary appear here.</div>:<>
     <div className="job-state"><span className={"state-pill "+job.status}>{job.status}</span><span>{job.payload?.extraction_scope||"Scope pending"}</span></div>
     <div className="job-id">RUN ID <code>{job.job_id}</code></div><div className="job-message">{job.payload?.message||"Waiting for worker."}</div>
     {job.status==="failed"&&<div className="error-box">{job.payload?.message}</div>}
     {job.status==="awaiting_cloud_review"&&<div className="cloud-review-card"><h3>Step 2C · review revision clouds</h3><p>Inspect the detected revision clouds on the drawing. You can edit them in the editor below and select <strong>Done → Save &amp; Exit</strong>, or click <strong>Quick Approve &amp; Resume Pipeline</strong> to accept all detected clouds immediately.</p><div style={{display:"flex",gap:"12px",marginBottom:"12px",flexWrap:"wrap"}}><button className="primary-button" type="button" onClick={quickApproveClouds} disabled={approving} style={{margin:0}}>{approving?"Approving clouds…":"✓ Quick Approve & Resume Pipeline"} <span>➔</span></button><a className="secondary-button" target="_blank" rel="noreferrer" href={API+"/api/jobs/"+job.job_id+"/cloud-review"}>Open full-size cloud editor ↗</a></div><iframe title="Revision cloud editor" src={API+"/api/jobs/"+job.job_id+"/cloud-review"}/><small>Keep this page open while you work; it detects the approval and continues the pipeline.</small></div>}
     {job.status==="completed"&&<><div className="result-visuals"><h3>Visual verification</h3><p>These are generated pipeline artifacts, not decorative previews: approved cloud scope and the final deduplicated tag overlay.</p><div className="visual-grid"><figure><img src={artifactUrl("overlay_approved.jpg")} alt="Approved revision-cloud overlay"/><figcaption>Approved revision-cloud scope</figcaption></figure><figure><img src={artifactUrl("stages/dup_filtered_overview.jpg")} alt="Final detected engineering tags"/><figcaption>Final detected tags</figcaption></figure></div></div><div className="download-list">{downloads.map(file=><a key={file} href={artifactUrl(file)} onClick={async e=>{e.preventDefault();try{const r=await apiFetch("/api/jobs/"+job.job_id+"/files/"+file.split("/").map(encodeURIComponent).join("/"));if(!r.ok)throw new Error("Download failed");const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=file.split("/").at(-1)||file;a.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(ex){setError(ex instanceof Error?ex.message:"Download failed");}}}>{file}<span>↓</span></a>)}</div><p className="fineprint">If confidence routing produced a tag-review queue, download <code>human_review_queue.json</code>; no empty final approval step blocks the run.</p></>}
    </>}
   </div>
  </section>
  <footer><span>CDCI ENGINEERING INTELLIGENCE</span><span>DURABLE QUEUE · LANGGRAPH · SIX PAIRED EVALS · HUMAN REVIEW</span></footer>
 </main>;
}
