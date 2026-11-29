# CDCI Engineering Drawing Intelligence — Output & Stage Artifacts Guide

This directory documents the sequential stage outputs of the P&ID extraction pipeline. All deliverables and intermediate intelligence artifacts in `output/` are structured chronologically by step so you can walk through the system stage-by-stage during demonstrations.

---

## Folder Organization Overview

| Step Folder | Stage / Script | Primary Output Files | Purpose & Demo Explanation |
|---|---|---|---|
| **`01_step1_format_detection/`** | `step1_format_detect.py` | `drawing_context.json`<br>`input_drawing_enhanced_binary.png`<br>`border_filter.jpg` | Detects whether the drawing is vector or raster, resolution (e.g. 9934x7017, 300 DPI), binarizes the scan, and initializes `drawing_context.json`. |
| **`02_step2_title_block/`** | `step2_title_block.py` | `title_block_context.json` | OCR + Gemini vision to extract drawing number (`4224-MGDV-6-50-2004`), revision (`Rev C`), title, and revision history. Identifies the strict revision notice triggering `CLOUD_SCOPE_MODE`. |
| **`03_step2b_revision_clouds/`** | `step2b_cloud_detection.py`<br>`step2c_cloud_editor` | `outer_clouds_v2.json`<br>`approved_clouds.json`<br>`overlay_approved.jpg`<br>`cloud_mask_approved.png` | Localizes all revision cloud polygons on the drawing. Supports human review via the Step 2C web editor and produces approved polygons and visual masks. |
| **`04_step3_notes_intelligence/`** | `step3_notes_agent.py` | `notes_context.json`<br>`rules_prompt_block.txt` | Extracts general engineering notes, project abbreviations, and ISA tagging rules to condition subsequent vision prompts. |
| **`05_step4_sow_symbol_memory/`** | `step4_sow_agent.py` | `sow_symbol_memory.json`<br>`sow_scope_summary.txt` | Builds a discipline memory index from the SOW Excel workbook, defining what symbols are in-scope vs out-of-scope. |
| **`06_step6_table_extraction/`** | `step6_table_agent.py` | `tables_context.json`<br>`master_tags.json` | Extracts equipment schedules, line lists, and instrument tables into structured JSON. |
| **`07_step5a_candidate_extraction/`** | `step5a_candidate_extraction.py` | `step5a_candidates.json`<br>`step5a_candidates_full.json`<br>`step5a_eval_annotated.jpg`<br>`visual_annotations/` | SAHI 768px sliding-window tiling with Gemini vision. Detects instruments, valves, equipment, and piping tags with pixel bounding boxes. |
| **`08_step5b_geometric_association/`** | `step5b_geometric_association.py` | `step5b_associations.json`<br>`step5b_pipe_segments.json`<br>`step5b_pipe_debug.jpg`<br>`step5b_debug_lsd.jpg` | Traces line segments (LSD, Skeleton, Hough) to attach instrument bubbles to process lines and associated equipment. |
| **`09_step5b2_hierarchy/`** | `step5b2_hierarchy.py`<br>`step9_hierarchy_deliverables.py` | `step5b2_hierarchy_full.json`<br>`hierarchy_viewer.html`<br>`hierarchy_graph.html`<br>`hierarchy_verification.jpg` | Constructs the engineering plant hierarchy (Equipment → Subsystem → Piping → Instruments & Control Loops). Interactive D3/HTML viewers included. |
| **`10_step5c_5d_validation_deduplication/`** | `step5c_validation_engine.py`<br>`step5d_duplicate_resolution.py` | `step5c_validated.json`<br>`step5d_deduped.json`<br>`step5_final_output.json`<br>`hierarchy_validation_report.xlsx` | ISA-5.1 compliance validation against notes and schedules, followed by spatial deduplication (IoU) of overlapping SAHI candidate detections. |
| **`11_step7_cedm_normalization/`** | `step7_cedm_normalizer.py` | `step7_cedm_output.json` | Normalizes tag attributes into the client's 15-field CEDM schema (Discipline, Equipment Type, Loop ID, Prefix, Number, Suffix, etc.). |
| **`12_step8_final_deliverables/`** | `step8_confidence_router.py`<br>`eval_coverage.py`<br>`compare_final_vs_annexure4.py` | `final_tags.xlsx`<br>`final_hierarchy.xlsx`<br>`human_review_queue.json`<br>`final_tags_vs_annexure4.xlsx`<br>`eval_coverage_report.json` | Final client workbooks in Annexure-4 format, routing summary, human-review queue, and precision/recall coverage benchmarks vs ground truth. |

---

## Step-by-Step Demo Walkthrough Guide

### Step 1: Format Detection & Ingestion
- **Folder:** `output/01_step1_format_detection/`
- **What to show:** Open `drawing_context.json`.
- **Talking points:** *"The pipeline ingests the raw drawing, identifies it as a 300 DPI scanned raster image (9934×7017 pixels), generates an adaptive high-contrast binary mask (`input_drawing_enhanced_binary.png`), and sets up the central state context for all downstream stages."*

### Step 2: Title Block & Revision Intelligence
- **Folder:** `output/02_step2_title_block/`
- **What to show:** Open `title_block_context.json`.
- **Talking points:** *"Using OCR and Gemini Flash, the pipeline extracts the drawing number (`4224-MGDV-6-50-2004`), Sheet 001, Revision C, and reads the full revision table. Notice the critical revision notice: 'USE THIS DRAWING FOR INFORMATION WITHIN THE CLOUDED AREAS ONLY'. The system automatically activates `CLOUD_SCOPE_MODE` so client deliverables only extract modified assets."*

### Step 3: Revision Clouds & Human Review
- **Folder:** `output/03_step2b_revision_clouds/`
- **What to show:** Open `overlay_approved.jpg` and `approved_clouds.json`.
- **Talking points:** *"Step 2B detects all revision cloud polygons on the drawing. Because human-in-the-loop accuracy is vital in engineering, Step 2C presents an interactive web editor (`step2c_cloud_editor`) allowing engineers to approve or adjust cloud boundaries. Here is the verified overlay (`overlay_approved.jpg`) showing the exact clouded scope."*

### Step 4: Notes Intelligence
- **Folder:** `output/04_step3_notes_intelligence/`
- **What to show:** Open `notes_context.json` and `rules_prompt_block.txt`.
- **Talking points:** *"We parse general engineering notes and lead sheets. The extracted tagging rules and project constraints are distilled into `rules_prompt_block.txt`, which dynamically conditions the tag extraction prompts."*

### Step 5: Scope of Work (SOW) Memory
- **Folder:** `output/05_step4_sow_symbol_memory/`
- **What to show:** Open `sow_symbol_memory.json` and `sow_scope_summary.txt`.
- **Talking points:** *"We ingest the client's Scope-of-Work Excel file to build a symbol memory index. This ensures the model distinguishes between existing and newly added equipment."*

### Step 6: Schedule & Table Extraction
- **Folder:** `output/06_step6_table_extraction/`
- **What to show:** Open `tables_context.json`.
- **Talking points:** *"Drawing tables and nozzle schedules are parsed into structured JSON to cross-reference equipment numbers and design limits."*

### Step 7: Candidate Extraction (SAHI Tiling)
- **Folder:** `output/07_step5a_candidate_extraction/`
- **What to show:** Open `step5a_candidates.json` and `step5a_eval_annotated.jpg` (or inspect `visual_annotations/`).
- **Talking points:** *"Because high-resolution P&ID drawings cannot fit directly into standard vision contexts without losing small text, we use Sliced Aided Hyper Inference (SAHI) with 768px sliding window tiles. Over 200+ candidates (instruments, valves, equipment tags) are localized with precise bounding box coordinates."*

### Step 8: Geometric Association & Line Tracing
- **Folder:** `output/08_step5b_geometric_association/`
- **What to show:** Open `step5b_associations.json` and `step5b_pipe_debug.jpg`.
- **Talking points:** *"Computer vision line-detection algorithms (LSD, Hough, Skeleton) trace process pipes and connect instrument bubbles to their parent pipes and vessels."*

### Step 9: Engineering Hierarchy Graph
- **Folder:** `output/09_step5b2_hierarchy/`
- **What to show:** Double click `hierarchy_viewer.html` or `hierarchy_graph.html` in a web browser.
- **Talking points:** *"We reconstruct the complete parent-child engineering hierarchy: Compressors/Vessels → Process Lines → In-line Valves → Control Loops & Transmitters. This interactive graph visualizes the entire functional topology of the facility."*

### Step 10: Validation & Deduplication
- **Folder:** `output/10_step5c_5d_validation_deduplication/`
- **What to show:** Open `step5c_validated.json` and `step5d_deduped.json`.
- **Talking points:** *"Candidate tags are validated against ISA-5.1 standards and checked against drawing tables. Spatial deduplication eliminates redundant detections from overlapping tiles."*

### Step 11: CEDM Normalization
- **Folder:** `output/11_step7_cedm_normalization/`
- **What to show:** Open `step7_cedm_output.json`.
- **Talking points:** *"Raw tags are broken down into standard engineering fields: Equipment Category, Discipline, Component Type, Loop Sequence, Prefix, Base Tag, and Suffix."*

### Step 12: Final Client Deliverables
- **Folder:** `output/12_step8_final_deliverables/`
- **What to show:** Open `final_tags.xlsx` and `final_hierarchy.xlsx` in Excel.
- **Talking points:** *"Here are the final customer deliverables:
1. `final_tags.xlsx` — Fully formatted Annexure-4 tag register ready for ingestion into plant asset management databases (SAP / AVEVA / Hexagon).
2. `final_hierarchy.xlsx` — Hierarchical breakdown showing all parent-child equipment mappings.
3. `human_review_queue.json` — Low-confidence or ambiguous tags surfaced for engineering sign-off.
4. `final_tags_vs_annexure4.xlsx` & `eval_coverage_report.json` — Precision/recall validation against verified ground truth."*
