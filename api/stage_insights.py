"""Small, deterministic UI summaries of the pipeline artifacts already on disk."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _read(workspace: Path, name: str) -> dict[str, Any] | None:
    path = workspace / name
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else {"items": value}


def _count(value: Any) -> int:
    return len(value) if isinstance(value, (list, dict)) else 0


def _item(stage: str, artifact: str, summary: str, details: dict[str, Any], workspace: Path,
          preview: str | None = None) -> dict[str, Any]:
    result = {"stage": stage, "artifact": artifact, "summary": summary,
              "details": {key: str(value) for key, value in details.items() if value not in (None, "")}}
    if preview and (workspace / preview).is_file():
        result["preview"] = preview
    return result


def collect_stage_insights(workspace: Path) -> list[dict[str, Any]]:
    """Return concise, human-readable facts from completed stage outputs."""
    out: list[dict[str, Any]] = []
    drawing = _read(workspace, "drawing_context.json")
    if drawing:
        classification = drawing.get("gemini_classification") or {}
        width, height = drawing.get("width_px"), drawing.get("height_px")
        resolution = f"{width} × {height} px" if width and height else None
        out.append(_item("1_format_detection", "drawing_context.json",
            f"Detected {drawing.get('document_type', 'engineering drawing')} using the {drawing.get('routing_method', 'image')} route.",
            {"Resolution": resolution, "DPI": drawing.get("resolution_dpi"),
             "Image quality": classification.get("image_quality"), "Classifier confidence": classification.get("confidence")},
            workspace, "input_drawing_enhanced_binary.png"))
    title = _read(workspace, "title_block_context.json")
    if title:
        block = title.get("title_block") or {}
        out.append(_item("2_title_revision", "title_block_context.json",
            f"Read drawing {block.get('drawing_number', 'metadata unavailable')} at revision {block.get('revision_code', title.get('current_revision', 'unknown'))}.",
            {"Title": block.get("title"), "Discipline": block.get("discipline"), "Issue status": title.get("current_issue_status"),
             "Extraction scope": title.get("extraction_scope"), "Confidence": block.get("confidence")}, workspace))
    clouds = _read(workspace, "approved_clouds.json") or _read(workspace, "outer_clouds_v2.json")
    if clouds:
        approved = (workspace / "approved_clouds.json").is_file()
        count = (clouds.get("stats") or {}).get("outer", _count(clouds.get("clouds")))
        out.append(_item("3_revision_clouds", "approved_clouds.json" if approved else "outer_clouds_v2.json",
            f"{'Approved' if approved else 'Detected'} {count} revision cloud{'s' if count != 1 else ''} for the extraction scope.",
            {"Mode": "Human-approved" if approved else "Automatic detection", "Total clouds": count,
             "Scope": (drawing or {}).get("extraction_scope")}, workspace,
            "overlay_approved.jpg" if approved else "overlay_v2.jpg"))
    notes = _read(workspace, "notes_context.json")
    if notes:
        out.append(_item("4_notes_context", "notes_context.json",
            f"Extracted {notes.get('unique_notes_count', _count(notes.get('drawing_notes')))} unique drawing notes and {_count(notes.get('abbreviations'))} abbreviations.",
            {"Regions processed": notes.get("regions_processed"), "Raw notes": notes.get("raw_notes_count"),
             "Abbreviations": _count(notes.get("abbreviations")), "ISA version": (notes.get("drawing_conventions") or {}).get("isa_version")}, workspace))
    sow = _read(workspace, "sow_symbol_memory.json")
    if sow:
        out.append(_item("5_scope_memory", "sow_symbol_memory.json",
            f"Built symbol memory from {sow.get('total_symbols', _count(sow.get('symbols')))} SOW symbols.",
            {"Allowed symbols": sow.get("allow_count"), "Blocked symbols": sow.get("block_count"),
             "Categories": _count(sow.get("category_breakdown"))}, workspace))
    tables = _read(workspace, "tables_context.json")
    if tables:
        out.append(_item("6_table_extraction", "tables_context.json",
            f"Detected {tables.get('tables_detected', _count(tables.get('tables')))} table(s) and {tables.get('master_tag_count', 0)} reference tags.",
            {"Tables extracted": tables.get("tables_extracted"), "Master tag count": tables.get("master_tag_count"),
             "Tag types": _count(tables.get("tag_type_summary"))}, workspace))
    candidates = _read(workspace, "step5a_candidates.json")
    if candidates:
        total = candidates.get("total_candidates", _count(candidates.get("candidates")))
        out.append(_item("7_full_sheet_candidates", "step5a_candidates.json",
            f"Found {total} candidate engineering tags across {candidates.get('total_patches', 0)} image patches.",
            {"Gemini calls": candidates.get("gemini_calls"), "Patches skipped": candidates.get("patches_skipped"),
             "Cloud regions": candidates.get("cloud_regions_used")}, workspace, "stages/5a_detection_overview.jpg"))
    associations = _read(workspace, "step5b_associations.json")
    if associations:
        total = associations.get("total_candidates", _count(associations.get("associations")))
        out.append(_item("8_full_sheet_geometry", "step5b_associations.json",
            f"Associated {total} candidates with geometry, leader lines, pipes, or equipment.",
            {"Lines detected": associations.get("lines_detected"), "Relationship types": _count(associations.get("rel_summary"))}, workspace))
    hierarchy = _read(workspace, "step5b2_hierarchy.json")
    if hierarchy:
        out.append(_item("9_hierarchy_graph", "step5b2_hierarchy.json",
            "Built the engineering hierarchy and connectivity graph.",
            {"Equipment": _count(hierarchy.get("equipment")), "Pipelines": _count(hierarchy.get("pipelines")),
             "Control loops": _count(hierarchy.get("control_loops")), "Nodes": _count(hierarchy.get("nodes"))}, workspace))
    validated = _read(workspace, "step5c_validated.json")
    deduped = _read(workspace, "step5d_deduped.json")
    if validated or deduped:
        summary = (validated or {}).get("status_summary") or {}
        out.append(_item("10_validation", "step5d_deduped.json" if deduped else "step5c_validated.json",
            f"Validated {(validated or {}).get('total_validated', 0)} records and retained {(deduped or {}).get('primary_count', 0)} unique tags.",
            {"Pass": summary.get("PASS"), "Warnings": summary.get("WARN"), "Failed checks": summary.get("FAIL"),
             "Duplicates removed": (deduped or {}).get("discarded_count")}, workspace, "stages/dup_filtered_overview.jpg"))
    cedm = _read(workspace, "step7_cedm_output.json")
    if cedm:
        out.append(_item("11_cedm_normalization", "step7_cedm_output.json",
            f"Normalized {cedm.get('record_count', _count(cedm.get('records')))} tag records into the CEDM format.",
            {"Canonical duplicate groups": cedm.get("canonical_dup_groups"), "Disciplines": _count(cedm.get("discipline_counts")),
             "Transforms": _count(cedm.get("transform_counts"))}, workspace))
    routing = _read(workspace, "step8_routing_summary.json")
    if routing:
        totals = routing.get("totals") or {}
        out.append(_item("12_confidence_routing", "step8_routing_summary.json",
            f"Routed {totals.get('input_records', 0)} normalized tags: {totals.get('auto_accept', 0)} accepted and {totals.get('human_review', 0)} flagged for review.",
            {"Auto accepted": totals.get("auto_accept"), "Human review": totals.get("human_review"),
             "Average confidence": (routing.get("confidence_stats") or {}).get("avg_c_final")}, workspace,
            "stages/dup_filtered_overview.jpg"))
    return out
