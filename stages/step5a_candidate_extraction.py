#!/usr/bin/env python3
"""
step5a_candidate_extraction.py — Candidate Extraction Agent
============================================================
CDCI P&ID Pipeline — Step 5A

Purpose
-------
Detects engineering symbols and extracts associated tags from SAHI image
patches of the P&ID drawing. This is the PRIMARY extraction worker.

Multiple 5A workers execute in parallel (one per SAHI patch).

Architecture (from Gemini Multimodal Strategy doc)
---------------------------------------------------
  • Gemini 2.5 Pro @ MEDIA_RESOLUTION_HIGH, temperature=0.0
  • SAHI grid: 1024×1024 patches, 20–30% overlap
  • Tesseract OCR: deterministic character recognition (Gemini = semantic)
  • Pydantic structured output schema
  • Revision cloud filtering (keep inside / discard outside)
  • SOW memory filtering (ALLOW / BLOCK / UNSPECIFIED)

What this step does NOT do
--------------------------
  Business validation, asset registry lookup, duplicate merging,
  final assembly, topology generation — those are Steps 5C/5D and 7/8.

Inputs
------
  drawing_context.json   → raster_path, revision cloud regions
  sow_symbol_memory.json → allowed/blocked symbol lists  (Step 4)
  notes_context.json     → drawing-specific rules        (Step 3)

Outputs
-------
  step5a_candidates.json  — one record per detected candidate
  step5a_patches/         — per-patch debug crops (--debug)

Usage
-----
  python step5a_candidate_extraction.py drawing.jpg \
      --out output/ --api-key KEY

  # Full pipeline mode (reads all prior step outputs automatically):
  python step5a_candidate_extraction.py \
      --context output/drawing_context.json --api-key KEY --debug

  # Single patch test:
  python step5a_candidate_extraction.py drawing.jpg \
      --out output/ --api-key KEY --patch 3
"""

import argparse
import json
import logging
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Optional
from difflib import SequenceMatcher

import cv2
import numpy as np
import pytesseract

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

# ── Model config (per Gemini Multimodal Strategy doc) ─────────────────────────
GEMINI_MODEL     = os.getenv("CDCI_MODEL_EXTRACTION", "gemini-3.1-pro-preview")
GEMINI_FALLBACK  = "gemini-3.8-flash"
TEMPERATURE      = 0.0      # mandatory for deterministic extraction
MEDIA_RESOLUTION = "MEDIA_RESOLUTION_HIGH"
GEMINI_MAX_SIDE  = 1024

# ── SAHI tiling parameters ────────────────────────────────────────────────────
# Smaller patches (upscaled to 1024 before Gemini) give each tiny valve/switch
# tag more effective pixels; higher overlap stops dense clusters and sequential
# valve banks from being split across a patch seam (boosts recall tail).
SAHI_PATCH_SIZE  = 768     # px
SAHI_OVERLAP     = 0.40    # 40% overlap

# ── ISA tag pattern (for Tesseract post-filter) ───────────────────────────────
ISA_TAG_RE = re.compile(
    r'\b([A-Z]{1,5}-[A-Z0-9]{1,6}-?[0-9]{2,6}[A-Z]?'   # FIT-1001, V-BV-2246
    r'|[A-Z]{1,4}-[0-9]{3,6}[A-Z]?'                      # PT-201, FV-208A
    r'|[0-9]{1,4}["\-][A-Z]{2,5}-[A-Z0-9]+-[A-Z0-9]+)\b' # 12"-ETH-V006-C03B
)


# ═══════════════════════════════════════════════════════════════════════════════
# SAHI Tiler
# ═══════════════════════════════════════════════════════════════════════════════

def generate_sahi_patches(img: np.ndarray,
                           patch_size: int = SAHI_PATCH_SIZE,
                           overlap: float = SAHI_OVERLAP) -> list[dict]:
    """
    Slice the full drawing into overlapping patches.
    Returns list of patch dicts with pixel coordinates in the GLOBAL image.
    """
    H, W   = img.shape[:2]
    stride = int(patch_size * (1 - overlap))
    patches = []
    pid     = 0

    y = 0
    while y < H:
        x = 0
        while x < W:
            x1 = min(x + patch_size, W)
            y1 = min(y + patch_size, H)
            crop = img[y:y1, x:x1]
            patches.append({
                "patch_id":    pid,
                "x_offset":    x,
                "y_offset":    y,
                "x1":          x1,
                "y1":          y1,
                "patch_w":     x1 - x,
                "patch_h":     y1 - y,
                "crop":        crop,
            })
            pid += 1
            if x1 == W:
                break
            x += stride
        if y1 == H:
            break
        y += stride

    log.info("SAHI: %d patches from %dx%d drawing (patch=%d, overlap=%.0f%%)",
             len(patches), W, H, patch_size, overlap * 100)
    return patches


# ═══════════════════════════════════════════════════════════════════════════════
# Revision cloud filtering
# ═══════════════════════════════════════════════════════════════════════════════

# ── Revision cloud geometry (from step2b outer_clouds_v2.json) ───────────────
# step2b already validates every cloud (scallopedness + solidity + frame rejection),
# so step5a must TRUST big revision clouds — the old 5% cap silently discarded the
# large clouds (e.g. the 27%-of-sheet right cloud), so every tag inside them was
# dropped. Only skip a near-full-image degenerate blob.
MEGA_CLOUD_AREA_RATIO = 0.85   # skip only if a single cloud covers ≥85% of the sheet

# Authoritative cloud coverage = step2b's filled mask (cloud_mask_v2.png). Set once
# before the threaded run; read-only afterwards. When present it is the source of
# truth for "is this point/patch inside a revision cloud", which correctly includes
# the big clouds and avoids unreliable point-in-polygon on complex weld outlines.
_CLOUD_MASK = None                 # np.ndarray (H×W, uint8) or None
CLOUD_MASK_DILATE_PX = 110         # grow cloud region so tags on the boundary are kept
                                   # (≥66px needed for TE-212/TW-212, whose cloud step2b under-traced)


def resolve_cloud_inputs(out_dir: str) -> tuple[str, str, str]:
    """
    Prefer human-approved clouds (step2c) over raw auto-detection (step2b).

    Returns (clouds_json_path, mask_png_path, source_label).
    """
    approved_json = os.path.join(out_dir, "approved_clouds.json")
    approved_mask = os.path.join(out_dir, "cloud_mask_approved.png")
    raw_json = os.path.join(out_dir, "outer_clouds_v2.json")
    raw_mask = os.path.join(out_dir, "cloud_mask_v2.png")

    if os.path.exists(approved_json):
        clouds_path = approved_json
        mask_path = approved_mask if os.path.exists(approved_mask) else raw_mask
        return clouds_path, mask_path, "approved (human-verified, step2c)"

    return raw_json, raw_mask, "auto-detected (step2b, no human review)"


def set_cloud_mask(mask) -> None:
    """Install the step2b cloud mask (optionally dilated) for inside-cloud tests."""
    global _CLOUD_MASK
    if mask is None:
        _CLOUD_MASK = None
        return
    if CLOUD_MASK_DILATE_PX > 0:
        k = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (CLOUD_MASK_DILATE_PX, CLOUD_MASK_DILATE_PX))
        mask = cv2.dilate(mask, k)
    _CLOUD_MASK = mask


def load_cloud_regions_from_step2b(clouds_path: str,
                                    img_w: int, img_h: int) -> list[dict]:
    """
    Load revision cloud regions written by step2b.
    Keeps polygon + bbox for every real cloud (incl. large ones); only a
    near-full-image degenerate blob is skipped.
    """
    with open(clouds_path) as f:
        cloud_data = json.load(f)
    stats_size = (cloud_data.get("stats") or {}).get("image_size")
    if stats_size and len(stats_size) == 2:
        # Bboxes/polygons are in JSON space (e.g. 9934×7017); use that for area ratio
        area_w, area_h = int(stats_size[0]), int(stats_size[1])
    else:
        area_w, area_h = img_w, img_h
    img_area = area_w * area_h
    regions: list[dict] = []
    for entry in cloud_data.get("clouds", []):
        bbox = entry.get("bbox", [])
        if len(bbox) != 4:
            continue
        cloud_area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
        if cloud_area / img_area > MEGA_CLOUD_AREA_RATIO:
            log.info("Skipping degenerate cloud #%s (%.1f%% of image)",
                     entry.get("id", "?"), cloud_area / img_area * 100)
            continue
        poly = entry.get("polygon") or []
        regions.append({
            "id":     entry.get("id"),
            "tag":    entry.get("tag", "outer"),
            "x0":     bbox[0], "y0": bbox[1],
            "x1":     bbox[2], "y1": bbox[3],
            "polygon": poly,
        })
    return regions


def build_cloud_mask_from_regions(cloud_regions: list[dict],
                                  img_w: int, img_h: int):
    """Rasterize cloud polygons into a filled mask (fallback when the PNG is absent)."""
    import numpy as np
    mask = np.zeros((img_h, img_w), dtype=np.uint8)
    for c in cloud_regions:
        poly = c.get("polygon")
        if poly and len(poly) >= 3:
            cnt = np.array(poly, dtype=np.int32).reshape(-1, 1, 2)
            cv2.fillPoly(mask, [cnt], 255)
        else:
            cv2.rectangle(mask, (int(c["x0"]), int(c["y0"])),
                          (int(c["x1"]), int(c["y1"])), 255, -1)
    return mask


def should_apply_cloud_filter(ctx: dict,
                               cloud_regions: list[dict],
                               force_full_drawing: bool = False) -> bool:
    """
    Decide whether step5a must keep only symbols inside step2b cloud boundaries.

    Uses drawing_context from step2 (NOT project_mode — LC/GC FULL_EXTRACTION
  is orthogonal to CLOUD_ONLY scope on revision drawings).
    """
    if force_full_drawing or not cloud_regions:
        return False
    scope = str(ctx.get("extraction_scope") or "").upper()
    if scope == "FULL_DRAWING":
        return False
    if ctx.get("revision_cloud_required"):
        return True
    if scope in ("CLOUD_ONLY", "CLOUD_PRIORITY"):
        return True
    if str(ctx.get("revision_mode") or "").upper() == "CLOUD_SCOPE_MODE":
        return True
    return False


def _rects_overlap(ax0, ay0, ax1, ay1, bx0, by0, bx1, by1) -> bool:
    return ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0


def patch_overlaps_any_cloud(patch: dict, cloud_regions: list[dict]) -> bool:
    """True if a SAHI patch intersects any revision cloud region."""
    px0, py0 = patch["x_offset"], patch["y_offset"]
    px1, py1 = patch["x1"], patch["y1"]
    # Authoritative: any cloud pixel inside the patch (covers the big clouds too).
    if _CLOUD_MASK is not None:
        import numpy as np
        h, w = _CLOUD_MASK.shape[:2]
        sub = _CLOUD_MASK[max(0, py0):min(h, py1), max(0, px0):min(w, px1)]
        return sub.size > 0 and bool(np.any(sub))
    for cloud in cloud_regions:
        if _rects_overlap(px0, py0, px1, py1,
                          cloud["x0"], cloud["y0"], cloud["x1"], cloud["y1"]):
            return True
    return False


def point_in_any_cloud(px: float, py: float,
                        cloud_regions: list[dict]) -> bool:
    """Check if a point (global coords) falls inside any revision cloud."""
    import numpy as np
    # Authoritative: step2b filled mask (dilated). Includes big clouds and is
    # robust where point-in-polygon on a complex weld outline would not be.
    if _CLOUD_MASK is not None:
        h, w = _CLOUD_MASK.shape[:2]
        ix, iy = int(round(px)), int(round(py))
        if 0 <= iy < h and 0 <= ix < w:
            return bool(_CLOUD_MASK[iy, ix])
        return False
    pt = (float(px), float(py))
    for cloud in cloud_regions:
        poly = cloud.get("polygon")
        if poly and len(poly) >= 3:
            cnt = np.array(poly, dtype=np.int32).reshape(-1, 1, 2)
            if cv2.pointPolygonTest(cnt, pt, False) >= 0:
                return True
        elif (cloud.get("x0", 0) <= px <= cloud.get("x1", 0) and
                cloud.get("y0", 0) <= py <= cloud.get("y1", 0)):
            return True
    return False


def filter_by_revision_cloud(candidate: dict,
                               cloud_regions: list[dict],
                               revision_cloud_present: bool,
                               x_offset: int, y_offset: int) -> bool:
    """
    Returns True if this candidate should be KEPT.
    If revision clouds present: keep only candidates whose symbol center
    falls inside a cloud region.
    """
    if not revision_cloud_present or not cloud_regions:
        return True   # no clouds → process entire drawing

    bbox = candidate.get("symbol_bbox", {})
    cx = x_offset + (bbox.get("x1", 0) + bbox.get("x2", 0)) / 2
    cy = y_offset + (bbox.get("y1", 0) + bbox.get("y2", 0)) / 2
    return point_in_any_cloud(cx, cy, cloud_regions)


# ═══════════════════════════════════════════════════════════════════════════════
# SOW filtering
# ═══════════════════════════════════════════════════════════════════════════════

def apply_sow_filter(symbol_name: str, sow_memory: dict) -> tuple[str, str]:
    """
    Returns (sow_status, reason).
    sow_status: IN_SCOPE | OUT_OF_SCOPE | UNSPECIFIED
    """
    if not sow_memory:
        return "UNSPECIFIED", "No SOW memory loaded"

    blocked  = {n.upper() for n in sow_memory.get("blocked_names", [])}
    allowed  = {n.upper() for n in sow_memory.get("allowed_names", [])}
    sym_up   = re.sub(r'\s+', ' ', symbol_name.strip().upper())

    # Exact match
    if sym_up in blocked:
        return "OUT_OF_SCOPE", f"Exact match in DO_NOT_USE: {symbol_name}"
    if sym_up in allowed:
        return "IN_SCOPE", f"Exact match in USE: {symbol_name}"

    # Word-overlap match (≥60%)
    q_words = set(sym_up.split())
    for name_set, status in [(blocked, "OUT_OF_SCOPE"), (allowed, "IN_SCOPE")]:
        for name in name_set:
            n_words = set(name.split())
            overlap = len(q_words & n_words) / max(len(q_words), len(n_words), 1)
            if overlap >= 0.6:
                return status, f"Partial match ({overlap:.0%}) with '{name}'"

    return "UNSPECIFIED", "NO_SCOPE_DEFINITION_FOUND"


# ═══════════════════════════════════════════════════════════════════════════════
# Tesseract OCR pass (deterministic character recognition)
# ═══════════════════════════════════════════════════════════════════════════════

def tesseract_extract_tags(crop_bgr: np.ndarray) -> list[dict]:
    """
    Run Tesseract with bounding box data to extract candidate tag strings
    and their per-word locations within the patch.
    """
    gray     = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    clahe    = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)

    # Scale up if small patch
    H, W = enhanced.shape
    if min(H, W) < 400:
        scale    = 400 / min(H, W)
        enhanced = cv2.resize(enhanced, (int(W * scale), int(H * scale)),
                              interpolation=cv2.INTER_CUBIC)
        scale_factor = scale
    else:
        scale_factor = 1.0

    try:
        data = pytesseract.image_to_data(
            enhanced,
            config="--oem 3 --psm 11",   # PSM 11 = sparse text (no assumed layout)
            output_type=pytesseract.Output.DICT,
        )
    except Exception as e:
        log.warning("Tesseract failed: %s", e)
        return []

    results = []
    n = len(data["text"])
    for i in range(n):
        text = str(data["text"][i]).strip()
        conf = int(data["conf"][i]) if str(data["conf"][i]).lstrip("-").isdigit() else -1
        if conf < 40 or not text:
            continue
        if not ISA_TAG_RE.search(text):
            continue

        # Scale bbox back to original patch coords
        x = int(data["left"][i] / scale_factor)
        y = int(data["top"][i] / scale_factor)
        w = int(data["width"][i] / scale_factor)
        h = int(data["height"][i] / scale_factor)

        results.append({
            "text":       text,
            "ocr_conf":   conf / 100.0,
            "bbox_patch": {"x1": x, "y1": y, "x2": x + w, "y2": y + h},
        })
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# Gemini SDK
# ═══════════════════════════════════════════════════════════════════════════════

def _build_gemini_client(api_key: str):
    try:
        import google.genai as genai
        from google.genai import types as gtypes
        client = genai.Client(api_key=api_key, http_options=gtypes.HttpOptions(
            timeout=int(os.getenv("CDCI_GEMINI_TIMEOUT_MS", "120000")),
            retry_options=gtypes.HttpRetryOptions(attempts=1)))
        return client, "new"
    except Exception:
        pass
    try:
        import google.generativeai as gl
        gl.configure(api_key=api_key)
        return gl, "legacy"
    except Exception as e:
        raise RuntimeError(f"No Gemini SDK: {e}")


def _make_extraction_prompt(drawing_rules: str, ocr_tags: list[dict],
                             patch_id: int, revision_cloud_present: bool) -> str:
    ocr_section = ""
    if ocr_tags:
        ocr_lines = [f"  {t['text']} (conf={t['ocr_conf']:.2f})" for t in ocr_tags[:30]]
        ocr_section = (
            "OCR pre-extracted text strings (deterministic — use as ground truth for tag text):\n"
            + "\n".join(ocr_lines) + "\n\n"
        )

    rules_section = ""
    if drawing_rules.strip():
        rules_section = (
            "Drawing-specific rules (from Step 3 Notes Agent):\n"
            + drawing_rules[:800] + "\n\n"
        )

    # Cloud filtering is done by point_in_any_cloud() AFTER extraction.
    # Do NOT tell Gemini about clouds — it guesses wrong on small patches.
    # See PIPELINE_RUNBOOK: "disabled the only-extract-inside-revision-clouds
    # prompt injection — it made Gemini skip valid center/edge symbols."
    cloud_note = ""

    return f"""You are an expert P&ID data extraction agent (ISA 5.1).
Your ONLY function: identify engineering symbols and extract their tags.
Temperature=0.0. Never hallucinate. Only extract what is VISUALLY PRESENT.

{cloud_note}{rules_section}{ocr_section}
[Patch {patch_id}] Scan this image patch systematically top-left → bottom-right.

DETECT (be EXHAUSTIVE — extract EVERY tag visible in this patch):
  - Instrument bubbles (circles with letter codes: FIT, PT, TT, LT, TIT, FE,
    FV, FY, FZT, FZSC, FZSO, XV, ZSC, ZSO, XY, RV, etc.)
  - Valves (bow-tie, gate GV, ball BV, butterfly, check NRV, relief RV,
    control valve symbols). Tags look like V-BV-2246, V-GV-923, V-RV-207,
    V-NRV-748, V-XV-203.
  - Pumps, compressors, motors (KM-...), gear boxes (KG-...), heat exchangers,
    vessels, tanks, strainers (S-...), knock-out drums.
  - Corrosion probes/coupons, analyzers, any mechanical equipment.
  - Restriction orifices, thermowells (TW), elements (TE/FE), sight glasses.
  - PIPING LINE NUMBERS written along pipe runs — THESE ARE VALID TAGS, EXTRACT
    THEM. Format: SIZE-SERVICE-LINENO-SPEC, e.g.
      10IN-ETH-V061-61440X, 2IN-GV-V273-11502X, 6IN-ETH-V058-61440X-PP,
      12IN-ETH-V012-61440X-PP, 4IN-ETH-V059-61440X-PP.
    Classify these as symbol_category="piping".

CRITICAL — DENSE CLUSTERS (this is where tags are most often missed):
  - Valves frequently appear in BANKS of 3-6 adjacent symbols with SEQUENTIAL
    numbers (e.g. V-BV-2244, V-BV-2245, V-BV-2246, V-BV-2247). Extract EVERY
    valve in the bank — never skip one because its neighbour was already read.
  - Relief valves (V-RV-2xx) and check valves (V-NRV-7xx) are small — look hard.
  - Limit switches come in CLOSE/OPEN PAIRS stacked vertically (V-ZSC-203 with
    V-ZSO-203, V-FZSC-208 with V-FZSO-208). If you see one, the other is right
    next to it — extract BOTH.
  Count the symbols you see, then make sure you returned one candidate per symbol.

MULTI-LINE BUBBLE TAGS (critical — this is the #1 cause of dropped tags):
  - An instrument bubble shows the FUNCTION letters on the TOP line and the
    LOOP NUMBER on the BOTTOM line, stacked inside the circle. You MUST combine
    them into ONE tag "FUNCTION-NUMBER".
      • a bubble showing "FE" over "224"  → "FE-224"  (with unit prefix "V-FE-224")
      • "TE" over "212"  → "TE-212";   "TW" over "212"  → "TW-212"
      • "TIT" over "212" → "TIT-212";  "PIC" over "210" → "PIC-210"
  - NEVER return just the function letters ("FE", "TE", "TW", "PI"): a bubble
    ALWAYS has a loop number on the second line — read it. If you genuinely
    cannot see a number, still report the symbol but say so in notes.
  - Returning "TE" instead of "TE-212" makes the tag look like a 2-letter
    fragment and it is discarded — so ALWAYS attach the number.

COMPLETE LINE / TAG NUMBERS (do not truncate):
  - Read the ENTIRE alphanumeric string including every trailing block and the
    spec suffix. Read "2IN-GV-V273-11502X" in full, never "2IN-GV-V273-11".
    Read "10IN-ETH-V061-61440X" in full. Long strings are still one tag.

FOR EACH DETECTED SYMBOL:
  1. Identify its exact visual shape and classification.
  2. Find the nearest associated tag text (use OCR list above as ground truth).
  3. PRESERVE the full tag exactly as written, INCLUDING any area/unit prefix
     such as "V-" (e.g. read "V-FZSC-208", not "FZSC 208"). If the bubble shows
     only "FZSC / 208" but this drawing's unit prefix is "V-", prepend it.
     The leading "V" is often a SEPARATE symbol/letter just to the LEFT of the
     bubble — it is part of the tag, always include it (read "V-FZ-208", never
     "FZ-208"; "V-FZD-208", never "FZD-208").
  3b. Read ONLY the printed characters INSIDE the symbol. The square / diamond /
     circle OUTLINE strokes are NOT letters. A vertical box edge next to "FZ" is
     commonly misread as an extra "I" (giving "FZI"); a diagonal as "T"; a corner
     as "L". Do NOT append such border-induced letters: a boxed "FZ / 208" flow
     switch is "FZ-208", never "FZI-208".
  4. Record bounding box coordinates [x1, y1, x2, y2] within THIS patch. The
     tag_bbox MUST tightly enclose the TAG TEXT characters (not the symbol).

IGNORE — do NOT extract any of these:
  - Notes and annotations, table content, title block text, revision descriptions
  - Drawing reference numbers (e.g. 4224-MGDV-6-50-2002-001, MGDV-6-50-...)
  - Off-drawing reference arrows and their destination text
  - Logic controller labels that are bare codes (bare "LC", "RCI", "HS" with no number)
  - Partial text fragments less than 3 characters
  - Equipment titles that are descriptions not tags (e.g. "TEMPORARY SUCTION STRAINER")
  NOTE: piping line numbers (size-service-number) and "61440X"/"11502X" spec
  suffixes ARE part of valid piping tags — do NOT ignore them.

Return ONLY a JSON object (no markdown):
{{
  "patch_id": {patch_id},
  "candidates": [
    {{
      "symbol_name": "Flow Indicating Transmitter",
      "symbol_category": "instrument|valve|equipment|piping|unknown",
      "tag_text": "FIT-1001",
      "symbol_bbox": {{"x1": 120, "y1": 80, "x2": 160, "y2": 120}},
      "tag_bbox":    {{"x1": 125, "y1": 82, "x2": 155, "y2": 98}},
      "vision_confidence": 0.95,
      "tag_source": "ocr|vision|both",
      "functional_context": "what this tag connects to or controls, from context in this patch",
      "notes": ""
    }}
  ],
  "patch_summary": "e.g. 5 instruments, 3 valves detected"
}}

If NO valid engineering symbols found: return candidates=[].
NEVER invent tags. NEVER assign a tag to a symbol without visual evidence."""


def extract_patch_with_gemini(crop_bgr: np.ndarray, patch_id: int,
                               client, sdk: str,
                               drawing_rules: str,
                               ocr_tags: list[dict],
                               revision_cloud_present: bool) -> dict:
    """Call Gemini 2.5 Pro on a single patch. Returns parsed JSON."""
    import cv2 as _cv2
    # Normalise the longest side to GEMINI_MAX_SIDE. We DOWN-scale big crops and
    # UP-scale small SAHI patches (cubic) so every symbol gets the maximum token
    # budget Gemini allows — small valve/switch tags become far more legible.
    H, W = crop_bgr.shape[:2]
    gemini_scale = 1.0   # coords_in_gemini = patch_local_coord * gemini_scale
    if max(H, W) != GEMINI_MAX_SIDE:
        gemini_scale = GEMINI_MAX_SIDE / max(H, W)
        interp = _cv2.INTER_AREA if gemini_scale < 1 else _cv2.INTER_CUBIC
        crop_bgr = _cv2.resize(crop_bgr, (int(W * gemini_scale), int(H * gemini_scale)),
                               interpolation=interp)

    ok, buf = _cv2.imencode(".jpg", crop_bgr, [_cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        return {"patch_id": patch_id, "candidates": [], "error": "encode failed"}
    img_bytes = buf.tobytes()

    prompt = _make_extraction_prompt(drawing_rules, ocr_tags,
                                      patch_id, revision_cloud_present)

    try:
        if sdk == "new":
            from google.genai import types as gt
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[
                    gt.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                    gt.Part.from_text(text=prompt),
                ],
                config=gt.GenerateContentConfig(temperature=TEMPERATURE),
            )
            raw = resp.text.strip()
        else:
            import google.generativeai as gl
            import PIL.Image as PILImage
            import io
            pil = PILImage.open(io.BytesIO(img_bytes))
            cfg = gl.GenerationConfig(temperature=TEMPERATURE)
            resp = gl.GenerativeModel(GEMINI_MODEL).generate_content(
                [prompt, pil], generation_config=cfg
            )
            raw = resp.text.strip()

        clean = raw.replace("```json", "").replace("```", "").strip()
        m = re.search(r'\{.*\}', clean, re.DOTALL)
        result = json.loads(m.group(0) if m else clean)
        # Record the scale so post-processing can map bboxes back to native
        # patch-local pixels before applying the global SAHI offset.
        result["_gemini_scale"] = gemini_scale
        return result

    except json.JSONDecodeError as e:
        log.warning("Patch %d JSON parse error: %s", patch_id, e)
        return {"patch_id": patch_id, "candidates": [], "parse_error": str(e)}
    except Exception as e:
        log.warning("Patch %d Gemini error: %s", patch_id, e)
        # Fallback: use Tesseract-only results
        return {
            "patch_id":   patch_id,
            "candidates": [],
            "error":      str(e),
            "fallback":   "tesseract_only",
        }


# ═══════════════════════════════════════════════════════════════════════════════
# False positive filter — reject non-tag text that Gemini misidentified as tags
# ═══════════════════════════════════════════════════════════════════════════════

# Drawing reference patterns (4224-MGDV-..., GDV-6-50-..., DV-6-50-...)
_FP_DRAWING_REF = re.compile(
    r'^\d{4}-[A-Z]{2,5}-\d-\d{2}-'       # 4224-MGDV-6-50-...
    r'|^[A-Z]*GDV-\d-'                      # GDV-6-50-..., MGDV-6-...
    r'|^[A-Z]*DV-\d-\d{2}-'               # DV-6-50-...
    r'|^MGDTY-'                               # MGDTY reference
    r'|^ES\.0\.'                            # ES.0.07 standard references
    r'|^CORP-ENG-'                            # CORP-ENG-STD references
    , re.I
)

# Bare node/function labels without loop numbers
_FP_BARE_NODE = re.compile(
    r'^I-\d{3}$'                             # bare I-004, I-001
    r'|^LC$|^RCI$|^HS$|^SS$'                 # bare function codes
    r'|^\d{4,5}[A-Z]?$'                     # pure numbers like 61440X, 1502X
    r'|^C\d{2}[A-Z]$'                       # piping spec codes C06B
    r'|^[A-Z]{1,2}$'                          # single/double letter fragments
    , re.I
)


def _is_false_positive(tag_text: str) -> bool:
    """
    Returns True if the tag text is a drawing reference, node ID,
    spec code, or fragment — not a real instrument/equipment tag.
    """
    tag = (tag_text or "").strip()
    if len(tag) < 3:
        return True                # too short to be a real tag
    if _FP_DRAWING_REF.search(tag):
        return True                # drawing reference number
    if _FP_BARE_NODE.match(tag):
        return True                # bare node ID or spec code
    return False


# ═══════════════════════════════════════════════════════════════════════════════
# Symbol-size gate — "does this bbox represent a real drawn glyph?"
# ═══════════════════════════════════════════════════════════════════════════════
# A candidate is a valid tag ONLY if it has an actual symbol glyph associated
# with it — a circle, diamond, valve glyph, equipment box, or instrument bubble
# — positioned adjacent to the tag text. Tag text with no adjacent symbol
# geometry is NOT a tag, regardless of whether its string matches a valid ISA
# pattern. Text mentions in notes, title blocks, and tables have bboxes that
# are too small or too flat to contain a real drawn glyph.
#
# These thresholds are kept in sync with step5b2_hierarchy.py (MIN_SYMBOL_*,
# EQUIP_AREA_MIN_PX2, EQUIPMENT_MAX_ASPECT). The gate runs at step5a so that
# BOTH outputs (cloud-scoped and full-drawing) are clean at the source, and
# every downstream consumer (step5b2 hierarchy, step7, future MBOM) inherits
# the same correctness guarantee without each needing its own copy of this filter.
_GATE_MIN_W_PX    = 30    # minimum symbol_bbox width in full-image pixels
_GATE_MIN_H_PX    = 30    # minimum symbol_bbox height in full-image pixels
_GATE_EQUIP_AREA  = 5000  # minimum symbol_bbox area (px²) for equipment
_GATE_EQUIP_ASPECT = 3.5  # equipment bbox wider/taller than this ratio = text label


def _approx_zone(cx: float, cy: float) -> str:
    """Classify a centroid into a drawing zone for filter logging.
    Thresholds match step5b2_hierarchy._approx_zone (9934×7017px layout)."""
    if cy < 400:
        return "title_block_top"
    if cy > 6500:
        return "bottom_tables"
    if cx < 800:
        return "notes_left"
    if cx > 9000:
        return "ref_panel_right"
    return "main_drawing"


def _symbol_size_gate(sym_bbox: dict, symbol_category: str) -> tuple:
    """Return (passes: bool, reason: str).

    Rejects candidates whose symbol_bbox has insufficient physical extent.
    Coordinates must already be in full-image pixels (global coords).
    """
    w = (sym_bbox.get("x2", 0) or 0) - (sym_bbox.get("x1", 0) or 0)
    h = (sym_bbox.get("y2", 0) or 0) - (sym_bbox.get("y1", 0) or 0)
    if w < _GATE_MIN_W_PX or h < _GATE_MIN_H_PX:
        return False, f"bbox too small ({w:.0f}x{h:.0f}px)"
    if symbol_category == "equipment":
        area = w * h
        if area < _GATE_EQUIP_AREA:
            return False, f"equipment area too small ({area:.0f}px²)"
        aspect = max(w, h) / max(min(w, h), 1)
        if aspect > _GATE_EQUIP_ASPECT:
            return False, (f"equipment bbox too flat "
                           f"(aspect {aspect:.2f} > {_GATE_EQUIP_ASPECT}, "
                           f"likely text label not a symbol)")
    return True, "ok"


# ═══════════════════════════════════════════════════════════════════════════════
# Zone-exclusion gate — "is this just reference text in a non-drawing region?"
# ═══════════════════════════════════════════════════════════════════════════════
# Independent of the symbol-size gate. A tag-like string can pass the size/aspect
# check yet still be pure reference text inside a notes paragraph, a table cell,
# an off-drawing reference callout, or the title block — there is NO drawn symbol
# there, only characters that happen to match a tag pattern.
#
# CORE PRINCIPLE: a tag is valid ONLY if an actual symbol GLYPH (circle, diamond,
# valve body, equipment box, instrument bubble) sits adjacent to the tag text —
# inside it, above/below it, or immediately beside it. step5a's vision schema
# returns symbol_bbox (the glyph) SEPARATELY from tag_bbox (the text). When Gemini
# locates a real glyph the two boxes are DISTINCT; when it only reads text the two
# coincide exactly (symbol_bbox == tag_bbox). That distinctness is the per-candidate
# "glyph present" evidence. We also accept a glyph-bearing NEIGHBOUR within an
# adjacency window, so a real margin symbol whose glyph was detected as its own
# candidate is preserved.
#
# This gate fires ONLY inside the known text-only edge zones, so legitimate piping
# line numbers written along pipes in the main drawing (which ALSO have a merged
# bbox — their "symbol" is the pipe, detected later by step5b geometry) are never
# touched. Scoped to step5a so both outputs (cloud + full) inherit it at the source.
_TEXT_ONLY_ZONES = ("title_block_top", "notes_left", "bottom_tables", "ref_panel_right")
_GLYPH_ADJ_FACTOR = 1.5   # adjacency window padding = this × tag-bbox height, any direction

# ── Piping line-number exemption ───────────────────────────────────────────────
# A piping line number (e.g. 10"-GV-V272-11502X, 12IN-ETH-V006-C03B) has NO glyph:
# its "symbol" is the adjacent pipe + leader arrow, not a circle/diamond/valve body.
# So the glyph-only zone gate wrongly rejects line numbers that fall in a text-only
# edge zone — which happens whenever a line number sits near the drawing border
# (the cx<800 / cx>9000 zone bands clip the drawing margin). A local pipe-line check
# does NOT help: in these edge zones the drawing border, flag-box outlines and text
# underlines all read as long straight lines, so line adjacency is true for genuine
# false positives too (drawing refs, off-page connectors) and cannot discriminate.
# The discriminating signal is the line-number FORMAT itself: <size>IN-<service>-
# V<num>-<spec>. Drawing refs (4224-MGDV-...), valve cross-refs (V-XV-202) and
# equipment (K-V-201) do not match this shape. The regex is OCR-tolerant (accepts
# " ' ° as inch marks and a stray O for 0 inside the V-number) so it recognises a
# line number even when the stored text is mildly garbled — it only KEEPS the
# candidate, it does not rewrite the text.
_PIPE_LINE_NUMBER_RE = re.compile(
    r'^\d+(?:\.\d+)?'                          # nominal size: 10, 2, 1.5
    r'(?:IN|["″”′’°\']+)'                      # inch unit: IN or " ' ° ″ ′ (OCR-tolerant)
    r'(?:X\d+(?:\.\d+)?(?:IN|["″”′’°\']+))?'    # optional reducer: 4INX3IN
    r'-[A-Z]{1,5}'                             # service code: GV, ETH, D
    r'-V[O0]?\d{2,}'                           # -V<num>, tolerate leading O/0 OCR (VO06)
    r'-[A-Z0-9O]+(?:-[A-Z0-9O]+)*$'            # spec class + optional suffix (-C03B, -PP)
)


def _is_piping_line_number(tag: str) -> bool:
    """True if the tag text matches the piping line-number format. Such tags are
    annotations on a pipe (no symbol glyph) and are exempt from the glyph-only
    zone-text gate. See _PIPE_LINE_NUMBER_RE for rationale."""
    return bool(tag) and bool(_PIPE_LINE_NUMBER_RE.match(tag.strip()))


def _is_in_text_only_zone(cx: float, cy: float) -> bool:
    """True if the centroid falls in a notes / title-block / table / ref-panel
    region — these hold reference text, not drawing symbols."""
    return _approx_zone(cx, cy) in _TEXT_ONLY_ZONES


def _glyph_is_distinct(sym_bbox: dict, tag_bbox: dict) -> bool:
    """True if Gemini located a glyph geometrically distinct from the tag text
    (different position OR extent). When symbol_bbox == tag_bbox exactly, Gemini
    boxed only text — no separate glyph was found."""
    if not sym_bbox or not tag_bbox:
        return False
    s = (sym_bbox.get("x1"), sym_bbox.get("y1"), sym_bbox.get("x2"), sym_bbox.get("y2"))
    t = (tag_bbox.get("x1"), tag_bbox.get("y1"), tag_bbox.get("x2"), tag_bbox.get("y2"))
    return s != t


def _has_adjacent_symbol_glyph(candidate: dict, all_detections: list) -> tuple:
    """Return (has_glyph: bool, reason: str).

    Evidence that an actual symbol glyph is adjacent to this candidate's tag text:
      1. OWN glyph   — Gemini located this candidate's symbol_bbox separately from
         its tag_bbox (the glyph is distinct from the text row).
      2. NEIGHBOUR glyph — another detection that itself carries a distinct glyph
         has its symbol_bbox inside the adjacency window around this tag text
         (tag_bbox expanded by _GLYPH_ADJ_FACTOR × tag height, any direction).
    """
    sb = candidate.get("symbol_bbox") or {}
    tb = candidate.get("tag_bbox") or {}

    # (1) own glyph
    if _glyph_is_distinct(sb, tb):
        return True, "own symbol_bbox distinct from tag_bbox"

    # (2) neighbour glyph within the adjacency window around the tag text
    tx1, ty1 = tb.get("x1", 0), tb.get("y1", 0)
    tx2, ty2 = tb.get("x2", 0), tb.get("y2", 0)
    th = max(ty2 - ty1, 1)
    pad = _GLYPH_ADJ_FACTOR * th
    wx1, wy1, wx2, wy2 = tx1 - pad, ty1 - pad, tx2 + pad, ty2 + pad
    for other in all_detections:
        if other is candidate:
            continue
        osb = other.get("symbol_bbox") or {}
        otb = other.get("tag_bbox") or {}
        if not _glyph_is_distinct(osb, otb):
            continue   # the other detection is itself text-only — not a glyph
        if _rects_overlap(wx1, wy1, wx2, wy2,
                          osb.get("x1", 0), osb.get("y1", 0),
                          osb.get("x2", 0), osb.get("y2", 0)):
            return True, f"adjacent glyph from {other.get('tag_text', '?')}"
    return False, "no glyph (own or adjacent)"


def _apply_zone_text_gate(candidates: list) -> tuple:
    """Drop candidates that sit in a text-only zone AND have no adjacent symbol
    glyph (neither their own distinct glyph nor a glyph-bearing neighbour).

    Runs globally (after intra-step dedup) so the neighbour search sees every
    detection in full-image coordinates. Returns (kept, removed_records).
    """
    kept, removed = [], []
    for c in candidates:
        sb = c.get("symbol_bbox") or {}
        cx = (sb.get("x1", 0) + sb.get("x2", 0)) / 2
        cy = (sb.get("y1", 0) + sb.get("y2", 0)) / 2
        if not _is_in_text_only_zone(cx, cy):
            kept.append(c)
            continue
        # Piping line numbers have no glyph (their symbol is the pipe); exempt them
        # so border-margin line numbers wrongly zoned as text are not dropped.
        if _is_piping_line_number(c.get("tag_text", "")):
            kept.append(c)
            zone = _approx_zone(cx, cy)
            log.info("Zone-text gate kept (piping line number): %-30s at (%.0f,%.0f) [%s]",
                     c.get("tag_text"), cx, cy, zone)
            continue
        has_glyph, why = _has_adjacent_symbol_glyph(c, candidates)
        if has_glyph:
            kept.append(c)
            continue
        zone = _approx_zone(cx, cy)
        removed.append({
            "tag": c.get("tag_text"), "category": c.get("symbol_category"),
            "cx": round(cx), "cy": round(cy), "zone": zone, "reason": why,
        })
        log.info("Zone-text gate filtered: %-30s at (%.0f,%.0f) [%s] — %s",
                 c.get("tag_text"), cx, cy, zone, why)
    return kept, removed


# ── Tag normalization (post-OCR clean-up) ──────────────────────────────────────
# Double-prime / inch marks that may follow a pipe size digit (ASCII + unicode).
_INCH_MARKS = r"(?:''|\"|''|´´|′′|″|”|’’)"
_INCH_RE = re.compile(r'(\d+(?:\.\d+)?)\s*' + _INCH_MARKS)


def _normalize_tag(tag: str) -> str:
    """
    Deterministic post-OCR normalization for an extracted tag string.

      3. Inch notation   — 2'' / 2" / 6'' → 2IN / 6IN (double-prime = inches)
      4. Dash collapse   — FZ--208 / V---FZ-208 → FZ-208 / V-FZ-208
      5. Consistent form — uppercase, single dash separators, no stray spaces

    Removal of false OCR characters (e.g. the spurious "I" in V-FZI-208 from the
    square symbol border) and inclusion of the leading "V" unit prefix are handled
    at the Gemini-prompt level — "I" is a legitimate ISA letter (FI, PI, FIT) so it
    can never be blindly stripped here without losing real tags.
    """
    if not tag:
        return tag
    t = tag.strip().upper()
    t = _INCH_RE.sub(r'\1IN', t)                 # 3. inches → IN
    t = re.sub(r'\s*-\s*', '-', t)               # 5. tidy dash spacing
    t = re.sub(r'^([A-Z])\s+(?=[A-Z])', r'\1-', t)  # "V FZ-208" → "V-FZ-208"
    t = re.sub(r'-{2,}', '-', t)                 # 4. collapse dash runs
    t = re.sub(r'\s+', ' ', t).strip().strip('-')
    return t


# ═══════════════════════════════════════════════════════════════════════════════
# Post-process: convert patch-local coords to global + apply filters
# ═══════════════════════════════════════════════════════════════════════════════

def process_patch_candidates(patch_result: dict,
                              patch_meta: dict,
                              ocr_tags: list[dict],
                              sow_memory: dict,
                              cloud_regions: list[dict],
                              revision_cloud_present: bool) -> list[dict]:
    """
    For each Gemini candidate:
      1. Convert bbox from patch-local → global image coordinates
      2. Apply revision cloud filter
      3. Apply SOW filter
      4. Reconcile tag text with Tesseract OCR (OCR is ground truth for text)
      5. Return enriched candidate records
    """
    x_off = patch_meta["x_offset"]
    y_off = patch_meta["y_offset"]
    # Gemini may have seen an up/down-scaled patch; map its coords back to
    # native patch-local pixels (divide by the scale) before adding the offset.
    gscale = patch_result.get("_gemini_scale") or 1.0
    inv = 1.0 / gscale if gscale else 1.0
    candidates = []

    # Build OCR lookup by position for reconciliation
    ocr_lookup: dict[str, str] = {t["text"]: t["text"] for t in ocr_tags}

    for raw in patch_result.get("candidates", []):
        # ── Bbox: patch-local → global ────────────────────────────────────────
        # Guard: Gemini sometimes returns null for bbox fields
        sb = raw.get("symbol_bbox") or {}
        tb = raw.get("tag_bbox")    or {}
        sym_bbox = {
            "x1": x_off + int((sb.get("x1") or 0) * inv),
            "y1": y_off + int((sb.get("y1") or 0) * inv),
            "x2": x_off + int((sb.get("x2") or 0) * inv),
            "y2": y_off + int((sb.get("y2") or 0) * inv),
        }
        tag_bbox = {
            "x1": x_off + int((tb.get("x1") or 0) * inv),
            "y1": y_off + int((tb.get("y1") or 0) * inv),
            "x2": x_off + int((tb.get("x2") or 0) * inv),
            "y2": y_off + int((tb.get("y2") or 0) * inv),
        }

        # ── Revision cloud filter ─────────────────────────────────────────────
        scope_type = "FULL_DRAWING"
        if revision_cloud_present and cloud_regions:
            scope_type = "REVISION_CLOUD"
            cx = (sym_bbox["x1"] + sym_bbox["x2"]) / 2
            cy = (sym_bbox["y1"] + sym_bbox["y2"]) / 2
            if not point_in_any_cloud(cx, cy, cloud_regions):
                continue   # discard: outside all clouds

        # ── Tag text: reconcile Gemini vs OCR ─────────────────────────────────
        gemini_tag = str(raw.get("tag_text") or "").strip()
        if not gemini_tag and not ocr_tags:
            continue   # skip candidates with no tag text at all
        ocr_conf   = 0.0

        # Find best OCR match for this tag
        best_ocr = None
        best_score = 0.0
        for ocr_t in ocr_tags:
            ocr_text = ocr_t["text"]
            # Exact
            if ocr_text.upper() == gemini_tag.upper():
                best_ocr   = ocr_text
                ocr_conf   = ocr_t["ocr_conf"]
                best_score = 1.0
                break
            # Fuzzy: share common prefix of ≥3 chars
            min_len = min(len(ocr_text), len(gemini_tag))
            if min_len >= 3:
                prefix_match = sum(
                    1 for a, b in zip(ocr_text.upper(), gemini_tag.upper()) if a == b
                ) / max(len(gemini_tag), 1)
                if prefix_match > best_score and prefix_match >= 0.7:
                    best_score = prefix_match
                    best_ocr   = ocr_text
                    ocr_conf   = ocr_t["ocr_conf"]

        # OCR is ground truth for text when confidence is high
        final_tag = best_ocr if (best_ocr and best_score >= 0.8) else gemini_tag
        # Deterministic clean-up: inch notation, dash collapse, consistent format
        final_tag = _normalize_tag(final_tag)

        # ── SOW filter ────────────────────────────────────────────────────────
        symbol_name = str(raw.get("symbol_name") or "").strip()
        sow_status, sow_reason = apply_sow_filter(symbol_name, sow_memory)
        if sow_status == "OUT_OF_SCOPE":
            continue   # blocked by SOW

        # ── False positive filter — reject non-tag text ───────────────────────
        # Drawing references, node IDs, fragments that Gemini misidentified
        if _is_false_positive(final_tag):
            continue

        # ── Symbol-size gate — reject text mentions without a real glyph ──────
        # sym_bbox is already in full-image pixel coordinates at this point.
        # Both the cloud-scoped and full-drawing outputs share this gate so that
        # step5a_candidates_full.json is clean at the source.
        symbol_category_raw = str(raw.get("symbol_category") or "unknown")
        passes_gate, gate_reason = _symbol_size_gate(sym_bbox, symbol_category_raw)
        if not passes_gate:
            cx_g = (sym_bbox["x1"] + sym_bbox["x2"]) / 2
            cy_g = (sym_bbox["y1"] + sym_bbox["y2"]) / 2
            log.info("Symbol-gate filtered: %-30s at (%.0f,%.0f) [%s] — %s",
                     final_tag, cx_g, cy_g, _approx_zone(cx_g, cy_g), gate_reason)
            continue

        candidate = {
            "candidate_id":       str(uuid.uuid4())[:8],
            "patch_id":           patch_meta["patch_id"],
            "symbol_name":        symbol_name,
            "symbol_category":    str(raw.get("symbol_category") or "unknown"),
            "tag_text":           final_tag,
            "tag_text_gemini":    gemini_tag,
            "tag_text_ocr":       best_ocr,
            "symbol_bbox":        sym_bbox,
            "tag_bbox":           tag_bbox,
            "scope_type":         scope_type,
            "sow_status":         sow_status,
            "sow_reason":         sow_reason,
            "ocr_confidence":     round(ocr_conf, 3),
            "vision_confidence":  float(raw.get("vision_confidence") or 0.0) if raw.get("vision_confidence") is not None else 0.0,
            "tag_source":         str(raw.get("tag_source") or "vision"),
            "functional_context": str(raw.get("functional_context") or "").strip(),
        }
        candidates.append(candidate)

    return candidates


# ═══════════════════════════════════════════════════════════════════════════════
# OpenCV pre-filter — skip patches with no engineering content before Gemini
# ═══════════════════════════════════════════════════════════════════════════════

def patch_has_content(crop_bgr: np.ndarray,
                       min_text_density: float = 1.5,
                       min_contour_count: int  = 2) -> tuple[bool, str]:
    """
    Fast OpenCV pre-screen: returns (should_call_gemini, reason).

    Checks:
      1. Text pixel density (CLAHE + adaptive threshold → ink coverage %)
      2. Closed contour count (circles/bubbles = instrument symbols)

    Skips Gemini call if patch looks like blank whitespace or pure pipeline
    with no symbols. Saves ~30% of Gemini calls on typical P&IDs.
    """
    gray    = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    clahe   = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enh     = clahe.apply(gray)
    _, bin_img = cv2.threshold(enh, 0, 255,
                               cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # 1. Text/ink density
    density = bin_img.mean()
    if density < min_text_density:
        return False, f"low_density={density:.2f}"

    # 2. Closed contour count (instrument bubbles, valve bodies)
    contours, _ = cv2.findContours(bin_img, cv2.RETR_CCOMP,
                                   cv2.CHAIN_APPROX_SIMPLE)
    H, W = crop_bgr.shape[:2]
    min_area = W * H * 0.0002   # at least 0.02% of patch area
    max_area = W * H * 0.50     # not the whole patch

    closed = [c for c in contours
              if min_area < cv2.contourArea(c) < max_area]
    if len(closed) < min_contour_count:
        return False, f"few_contours={len(closed)}"

    return True, f"density={density:.2f},contours={len(closed)}"


def priority_sort_patches(patches: list[dict], H: int, W: int) -> list[dict]:
    """
    Sort patches so the most instrument-dense areas process first.
    P&IDs have most symbols in the centre; title block / notes at edges.

    Strategy: distance from centroid of drawing (Manhattan distance, inverted).
    Centre patches get lowest sort key → processed first.
    """
    cx, cy = W / 2, H / 2
    def _priority(p: dict) -> float:
        pcx = (p["x_offset"] + p["x1"]) / 2
        pcy = (p["y_offset"] + p["y1"]) / 2
        return abs(pcx - cx) + abs(pcy - cy)   # smaller = closer to centre

    return sorted(patches, key=_priority)


# ═══════════════════════════════════════════════════════════════════════════════
# Parallel patch worker
# ═══════════════════════════════════════════════════════════════════════════════

def _process_single_patch(
    patch:                  dict,
    total_patches:          int,
    client,
    sdk:                    str,
    drawing_rules:          str,
    sow_memory:             dict,
    cloud_regions:          list,
    revision_cloud_present: bool,
    out_dir:                str,
    debug:                  bool,
) -> tuple[list[dict], bool]:
    """
    Process one SAHI patch end-to-end.
    Called from ThreadPoolExecutor workers.
    Returns (candidates, gemini_was_called).
    Thread-safe: all state is local.
    """
    pid  = patch["patch_id"]
    crop = patch["crop"]

    # ── Pre-filter: skip empty patches ───────────────────────────────────────
    has_content, reason = patch_has_content(crop)
    if not has_content:
        log.debug("Patch %3d SKIP (pre-filter: %s)", pid, reason)
        return [], False

    # ── Tesseract OCR ─────────────────────────────────────────────────────────
    ocr_tags = tesseract_extract_tags(crop)

    # ── Gemini extraction ─────────────────────────────────────────────────────
    patch_result = extract_patch_with_gemini(
        crop, pid, client, sdk,
        drawing_rules, ocr_tags, revision_cloud_present,
    )
    raw_count = len(patch_result.get("candidates", []))

    log.info("Patch %3d/%d  [%d,%d]  Tesseract=%d  Gemini=%d  %s",
             pid, total_patches - 1,
             patch["x_offset"], patch["y_offset"],
             len(ocr_tags), raw_count,
             patch_result.get("patch_summary", ""))

    # ── Post-process: global coords + filters ────────────────────────────────
    candidates = process_patch_candidates(
        patch_result, patch, ocr_tags,
        sow_memory, cloud_regions, revision_cloud_present,
    )

    # ── Debug crop ───────────────────────────────────────────────────────────
    if debug and candidates:
        ann = crop.copy()
        for c in candidates:
            src = c.get("tag_bbox") or c.get("symbol_bbox") or {}
            sb = {k: v - (patch["x_offset"] if "x" in k else patch["y_offset"])
                  for k, v in src.items()}
            cv2.rectangle(ann,
                          (sb["x1"], sb["y1"]), (sb["x2"], sb["y2"]),
                          (0, 255, 0), 2)
            cv2.putText(ann, c["tag_text"][:12],
                        (sb["x1"], max(sb["y1"] - 5, 0)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        cv2.imwrite(
            str(Path(out_dir) / "step5a_patches" / f"patch_{pid:04d}.jpg"),
            ann, [cv2.IMWRITE_JPEG_QUALITY, 85],
        )

    return candidates, True


# ═══════════════════════════════════════════════════════════════════════════════
# Intra-step dedup (Spatial IoU + Fuzzy Match)
# ═══════════════════════════════════════════════════════════════════════════════

def _calculate_iou(boxA: dict, boxB: dict) -> float:
    """Calculate Intersection over Union (IoU) of two bounding boxes."""
    xA = max(boxA.get("x1", 0), boxB.get("x1", 0))
    yA = max(boxA.get("y1", 0), boxB.get("y1", 0))
    xB = min(boxA.get("x2", 0), boxB.get("x2", 0))
    yB = min(boxA.get("y2", 0), boxB.get("y2", 0))

    interArea = max(0, xB - xA) * max(0, yB - yA)
    
    if interArea == 0:
        return 0.0

    boxAArea = max(0, boxA.get("x2", 0) - boxA.get("x1", 0)) * max(0, boxA.get("y2", 0) - boxA.get("y1", 0))
    boxBArea = max(0, boxB.get("x2", 0) - boxB.get("x1", 0)) * max(0, boxB.get("y2", 0) - boxB.get("y1", 0))

    iou = interArea / float(boxAArea + boxBArea - interArea)
    return iou

def _fuzzy_match(tag1: str, tag2: str) -> float:
    """Return a similarity ratio between 0.0 and 1.0 for two tags."""
    return SequenceMatcher(None, tag1, tag2).ratio()

_PIPING_RE = re.compile(r'(\dIN-|\d"|GV-|ETH-|-V\d|61440|11502|C06B)', re.I)


def _overlap_concat(a: str, b: str, min_overlap: int = 4):
    """If a's suffix equals b's prefix (or vice-versa, ≥ min_overlap chars),
    return the stitched string. Also handle full containment. Else None."""
    if not a or not b:
        return None
    for s in range(min(len(a), len(b)), min_overlap - 1, -1):
        if a[-s:] == b[:s]:
            return a + b[s:]
        if b[-s:] == a[:s]:
            return b + a[s:]
    if a in b:
        return b
    if b in a:
        return a
    return None


def _stitch_split_line_numbers(candidates: list[dict]) -> list[dict]:
    """
    Reconstruct piping line numbers split across a SAHI patch boundary.

    A long line number (e.g. 2IN-GV-V273-11502X, ~360px wide) is wider than the
    SAHI overlap, so no single patch contains it whole — patch N reads
    '2IN-GV-V273-11' and patch N+1 reads 'GV-V273-11502X'. Neither is complete.
    When two piping candidates are on the same horizontal line and their texts
    overlap-merge into a longer string, replace them with the full tag.
    """
    out = list(candidates)
    changed = True
    while changed:
        changed = False
        for i in range(len(out)):
            ci = out[i]
            ti = (ci.get("tag_text") or "").upper()
            if not _PIPING_RE.search(ti):
                continue
            bi = ci.get("tag_bbox") or ci.get("symbol_bbox") or {}
            cyi = (bi.get("y1", 0) + bi.get("y2", 0)) / 2
            for j in range(i + 1, len(out)):
                cj = out[j]
                tj = (cj.get("tag_text") or "").upper()
                if not _PIPING_RE.search(tj):
                    continue
                bj = cj.get("tag_bbox") or cj.get("symbol_bbox") or {}
                cyj = (bj.get("y1", 0) + bj.get("y2", 0)) / 2
                # same text line, horizontally near
                if abs(cyi - cyj) > 30:
                    continue
                gap = max(bi.get("x1", 0), bj.get("x1", 0)) - min(bi.get("x2", 0), bj.get("x2", 0))
                if gap > 120:
                    continue
                merged = _overlap_concat(ti.replace(" ", ""), tj.replace(" ", ""))
                if merged and len(merged) > max(len(ti), len(tj)):
                    # keep the higher-confidence record, give it the full text + union bbox
                    base = ci if (ci.get("vision_confidence") or 0) >= (cj.get("vision_confidence") or 0) else cj
                    base["tag_text"] = merged
                    base["tag_bbox"] = {
                        "x1": min(bi.get("x1", 0), bj.get("x1", 0)),
                        "y1": min(bi.get("y1", 0), bj.get("y1", 0)),
                        "x2": max(bi.get("x2", 0), bj.get("x2", 0)),
                        "y2": max(bi.get("y2", 0), bj.get("y2", 0)),
                    }
                    base["notes"] = (base.get("notes") or "") + " [stitched across patch boundary]"
                    out = [c for k, c in enumerate(out) if k not in (i, j)] + [base]
                    log.info("Stitched split line number: '%s' + '%s' → '%s'", ti, tj, merged)
                    changed = True
                    break
            if changed:
                break
    return out


def _intra_step_dedup(candidates: list[dict]) -> list[dict]:
    """
    Merge duplicate tags resulting from SAHI patch overlap.

    RECALL-SAFE policy: only merge two candidates that are almost certainly the
    SAME physical tag seen in two overlapping patches. We must NEVER merge
    sequentially-numbered neighbours such as V-BV-2245 vs V-BV-2246 (fuzzy
    ratio 0.857) or V-TIT-211 vs V-TIT-212. Therefore a merge requires either:
      • EXACT normalized text equality with any spatial overlap (IoU > 0.15), OR
      • Very high spatial overlap (IoU > 0.55) AND near-identical text
        (fuzzy >= 0.92) — catches OCR-noise variants of the same tag.
    When in doubt we KEEP both (step5d does final spatial dedup later).
    """
    if not candidates:
        return candidates

    scored = sorted(candidates, key=lambda c: -(c.get("vision_confidence") or 0.0))
    keep = []

    for current in scored:
        is_dup = False
        curr_box = current.get("tag_bbox") or current.get("symbol_bbox") or {}
        curr_tag = re.sub(r'[\s\-]+', '', (current.get("tag_text") or "").upper())

        for kept in keep:
            kept_box = kept.get("tag_bbox") or kept.get("symbol_bbox") or {}
            kept_tag = re.sub(r'[\s\-]+', '', (kept.get("tag_text") or "").upper())
            iou = _calculate_iou(curr_box, kept_box)

            exact_same = curr_tag and curr_tag == kept_tag
            if exact_same and iou > 0.15:
                is_dup = True
                break
            if iou > 0.55 and _fuzzy_match(curr_tag, kept_tag) >= 0.92:
                is_dup = True
                break

        if not is_dup:
            keep.append(current)

    removed = len(candidates) - len(keep)
    if removed > 0:
        log.info("Intra-step dedup (recall-safe): removed %d exact SAHI duplicates (%d → %d candidates)",
                 removed, len(candidates), len(keep))
    return keep


# ═══════════════════════════════════════════════════════════════════════════════
# Main pipeline — parallel execution
# ═══════════════════════════════════════════════════════════════════════════════

def run_candidate_extraction(
    img_path:               str,
    out_dir:                str,
    api_key:                str,
    sow_memory:             Optional[dict] = None,
    drawing_rules:          str = "",
    cloud_regions:          Optional[list] = None,
    revision_cloud_present: bool = False,
    debug:                  bool = False,
    single_patch:           Optional[int] = None,
    max_workers:            int = 8,
) -> list[dict]:
    """
    Parallel SAHI extraction.

    Speed improvements over v1 sequential:
      1. ThreadPoolExecutor — up to max_workers patches processed simultaneously
      2. Pre-filter        — OpenCV density check skips blank patches (~30% saving)
      3. Priority order    — centre-out: dense instrument areas first, edges last
      4. Rate limiter      — adaptive sleep prevents 429 errors on free-tier keys

    All extraction logic (Gemini, Tesseract, filters) is identical to v1.
    Results are collected into the same output schema as before.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if debug:
        (out / "step5a_patches").mkdir(exist_ok=True)

    img = cv2.imread(img_path)
    if img is None:
        raise FileNotFoundError(f"Cannot read: {img_path}")
    H, W = img.shape[:2]
    log.info("Drawing: %dx%d | clouds=%s | revision=%s | workers=%d",
             W, H, len(cloud_regions or []), revision_cloud_present, max_workers)

    client, sdk = _build_gemini_client(api_key)
    log.info("Gemini client ready (%s SDK)", sdk)

    # Generate + prioritise patches
    patches = generate_sahi_patches(img)

    if single_patch is not None:
        patches = [p for p in patches if p["patch_id"] == single_patch]
        log.info("Single patch mode: patch %d", single_patch)
    else:
        patches = priority_sort_patches(patches, H, W)
        log.info("Patches sorted centre-out (%d total)", len(patches))

    # ── Cloud patch gate: only call Gemini on patches overlapping step2b clouds ─
    patches_before_cloud_gate = len(patches)
    if revision_cloud_present and cloud_regions:
        patches = [p for p in patches if patch_overlaps_any_cloud(p, cloud_regions)]
        log.info("Cloud patch gate (step2b): %d → %d patches overlap revision clouds",
                 patches_before_cloud_gate, len(patches))

    # Thread-safe result accumulator
    all_candidates:    list[dict] = []
    results_lock = threading.Lock()
    total_gemini_calls = 0
    total_skipped      = 0
    calls_lock = threading.Lock()

    # Adaptive rate limiter:
    # Gemini Pro paid tier: ~1000 RPM → no sleep needed
    # Free tier: 5 RPM → enforce 12s between calls
    # We detect throttling from 429 and back off automatically
    _last_call_time = [0.0]   # mutable list so lambda can write it
    _rate_lock = threading.Lock()
    MIN_CALL_INTERVAL = 0.0   # seconds; set to 12.0 for free-tier keys

    def _rate_limited_process(patch: dict):
        nonlocal total_gemini_calls, total_skipped

        # Pre-filter BEFORE acquiring rate limiter (pure CPU, no API)
        has_content, reason = patch_has_content(patch["crop"])
        if not has_content:
            log.debug("Patch %3d SKIP pre-filter: %s", patch["patch_id"], reason)
            with calls_lock:
                total_skipped += 1
            return []

        # Rate limit: throttle if needed
        if MIN_CALL_INTERVAL > 0:
            with _rate_lock:
                import time
                wait = MIN_CALL_INTERVAL - (time.time() - _last_call_time[0])
                if wait > 0:
                    time.sleep(wait)
                _last_call_time[0] = time.time()

        candidates, called = _process_single_patch(
            patch=patch,
            total_patches=len(patches),
            client=client,
            sdk=sdk,
            drawing_rules=drawing_rules,
            sow_memory=sow_memory or {},
            cloud_regions=cloud_regions or [],
            revision_cloud_present=revision_cloud_present,
            out_dir=out_dir,
            debug=debug,
        )
        with calls_lock:
            if called:
                total_gemini_calls += 1
        return candidates

    # ── Parallel execution ────────────────────────────────────────────────────
    log.info("Starting parallel extraction: %d patches, %d workers",
             len(patches), max_workers)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_rate_limited_process, p): p for p in patches}
        completed = 0
        for future in as_completed(futures):
            completed += 1
            try:
                candidates = future.result()
                if candidates:
                    with results_lock:
                        all_candidates.extend(candidates)
                if completed % 10 == 0 or completed == len(patches):
                    log.info("Progress: %d/%d patches done | %d candidates so far",
                             completed, len(patches), len(all_candidates))
            except Exception as e:
                patch = futures[future]
                log.error("Patch %d failed: %s", patch["patch_id"], e)

    log.info("=== Step 5A Complete ===")
    log.info("Patches total    : %d", len(patches))
    log.info("Gemini calls     : %d  (skipped %d by pre-filter)",
             total_gemini_calls, total_skipped)
    log.info("Total candidates : %d", len(all_candidates))

    # ── Stitch line numbers split across patch boundaries (before dedup) ──────
    all_candidates = _stitch_split_line_numbers(all_candidates)

    # ── Intra-step dedup (IoU + Fuzzy Match) ──────────────────────────────────
    # This catches SAHI duplicates at the source before step5d sees them
    all_candidates = _intra_step_dedup(all_candidates)

    # ── Zone-text gate (global) — drop reference text with no adjacent glyph ───
    # Runs after dedup so the neighbour-glyph search sees every detection in
    # full-image coords. Rejects tag-like strings in notes/title/table/ref zones
    # that have no symbol glyph (their own or an adjacent one).
    _n_before_zone = len(all_candidates)
    all_candidates, _zone_removed = _apply_zone_text_gate(all_candidates)
    if _zone_removed:
        log.info("Zone-text gate: removed %d text-only-zone candidates (%d → %d)",
                 len(_zone_removed), _n_before_zone, len(all_candidates))

    # Sort back into patch_id order for deterministic output
    all_candidates.sort(key=lambda c: (c.get("patch_id") or 0))

    # Write output
    out_path = str(out / "step5a_candidates.json")
    with open(out_path, "w") as f:
        json.dump({
            "version":              "v2_parallel",
            "input_image":          img_path,
            "image_size":           [W, H],
            "total_patches":        len(patches),
            "gemini_calls":         total_gemini_calls,
            "patches_skipped":      total_skipped,
            "max_workers":          max_workers,
            "revision_cloud_filter": revision_cloud_present,
            "cloud_regions_used":   len(cloud_regions or []),
            "zone_text_gate_removed": _zone_removed,
            "total_candidates":     len(all_candidates),
            "candidates":           all_candidates,
        }, f, indent=2)
    log.info("✓ step5a_candidates.json → %s", out_path)
    return all_candidates

# ═══════════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Step 5A: Candidate Extraction Agent (SAHI + Gemini + Tesseract)")
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("image",    nargs="?", help="Drawing image path")
    g.add_argument("--context",           help="drawing_context.json from Step 1")
    parser.add_argument("--out",       default="output")
    parser.add_argument("--api-key",   help="Gemini API key")
    parser.add_argument("--sow",       help="sow_symbol_memory.json from Step 4")
    parser.add_argument("--rules",     help="rules_prompt_block.txt from Step 3")
    parser.add_argument("--debug",     action="store_true")
    parser.add_argument("--patch",     type=int, default=None,
                        help="Process single patch ID only (for testing)")
    parser.add_argument("--workers",   type=int, default=8,
                        help="Parallel Gemini workers (default: 8; use 1 for free-tier keys)")
    parser.add_argument("--clouds",    default=None,
                        help="Path to outer_clouds_v2.json from step2b (auto-detected if omitted)")
    parser.add_argument("--force-full-drawing", action="store_true",
                        help="Ignore revision clouds — extract entire drawing (debug/recall)")
    args = parser.parse_args()

    api_key = (args.api_key or os.environ.get("GEMINI_API_KEY")
               or os.environ.get("GOOGLE_API_KEY"))
    if not api_key:
        parser.error("Gemini API key required")

    img_path = args.image
    sow_memory: dict = {}
    drawing_rules = ""
    cloud_regions: list = []
    revision_cloud_present = False
    ctx: dict = {}

    # Load from context if provided
    if args.context:
        with open(args.context) as f:
            ctx = json.load(f)
        img_path = ctx.get("raster_path") or ctx.get("input_file")
        # Load SOW memory from context path if not explicitly given
        if not args.sow and ctx.get("sow_memory_path"):
            with open(ctx["sow_memory_path"]) as f:
                sow_memory = json.load(f)
        # Load rules
        if not args.rules and ctx.get("rules_prompt_block_path"):
            with open(ctx["rules_prompt_block_path"]) as f:
                drawing_rules = f.read()

    # ── Load cloud regions (step2c approved preferred, else step2b) ───────────
    clouds_path = args.clouds
    mask_path = None
    cloud_source = None
    if not clouds_path:
        clouds_path, mask_path, cloud_source = resolve_cloud_inputs(args.out)
    if not clouds_path:
        clouds_path = ctx.get("outer_clouds_v2_path")
    if not clouds_path:
        auto = os.path.join(args.out, "outer_clouds_v2.json")
        if os.path.exists(auto):
            clouds_path, mask_path, cloud_source = resolve_cloud_inputs(args.out)
    if clouds_path and os.path.exists(clouds_path):
        if cloud_source is None:
            _, mask_path, cloud_source = resolve_cloud_inputs(args.out)
        log.info("Cloud source: %s", cloud_source)
        log.info("  clouds: %s", clouds_path)
        log.info("  mask:   %s", mask_path)
        img_w = ctx.get("width_px") or 9934
        img_h = ctx.get("height_px") or 7017
        cloud_regions = load_cloud_regions_from_step2b(clouds_path, img_w, img_h)
        revision_cloud_present = should_apply_cloud_filter(
            ctx, cloud_regions, force_full_drawing=args.force_full_drawing,
        )
        # Install the authoritative cloud coverage mask (step2c approved or step2b).
        if revision_cloud_present and cloud_regions:
            if not mask_path:
                mask_path = (ctx.get("cloud_mask_v2_path")
                             or os.path.join(args.out, "cloud_mask_v2.png"))
            mask = cv2.imread(mask_path, cv2.IMREAD_GRAYSCALE) if mask_path and os.path.exists(mask_path) else None
            if mask is None:
                log.info("Cloud mask PNG not found — rasterizing mask from %d regions",
                         len(cloud_regions))
                mask = build_cloud_mask_from_regions(
                    cloud_regions, ctx.get("width_px") or 9934, ctx.get("height_px") or 7017)
            set_cloud_mask(mask)
            import numpy as np
            cover = float(np.count_nonzero(_CLOUD_MASK)) / _CLOUD_MASK.size * 100
            log.info("Cloud mask installed (dilate=%dpx) — %.1f%% of sheet inside clouds",
                     CLOUD_MASK_DILATE_PX, cover)

        if cloud_regions:
            if revision_cloud_present:
                log.info("Cloud filter ON (%s): %d regions from %s | scope=%s",
                         cloud_source or "step2b",
                         len(cloud_regions), clouds_path,
                         ctx.get("extraction_scope", "?"))
            else:
                log.info("Cloud regions loaded (%d) but filter OFF — scope=%s project_mode=%s",
                         len(cloud_regions),
                         ctx.get("extraction_scope", "?"),
                         ctx.get("project_mode", "?"))
        else:
            log.info("Cloud file found but no regions after mega-cloud filter")
    elif ctx.get("revision_cloud_required"):
        log.warning("revision_cloud_required=true but outer_clouds_v2.json not found — "
                    "run step2b first; falling back to full-drawing extraction")

    if args.sow:
        with open(args.sow) as f:
            sow_memory = json.load(f)
    if args.rules:
        with open(args.rules) as f:
            drawing_rules = f.read()

    candidates = run_candidate_extraction(
        img_path=img_path,
        out_dir=args.out,
        api_key=api_key,
        sow_memory=sow_memory,
        drawing_rules=drawing_rules,
        cloud_regions=cloud_regions,
        revision_cloud_present=revision_cloud_present,
        debug=args.debug,
        single_patch=args.patch,
        max_workers=args.workers,
    )

    print(f"\n=== Step 5A Complete ===")
    if revision_cloud_present:
        mode = f"CLOUD_FILTER ({len(cloud_regions)} step2b regions, polygon gate)"
    elif cloud_regions:
        mode = f"FULL_DRAWING (step2b loaded {len(cloud_regions)} regions, filter off)"
    else:
        mode = "FULL_DRAWING (no step2b clouds)"
    print(f"  Mode: {mode}")
    print(f"  Candidates extracted: {len(candidates)}")
    by_cat = {}
    for c in candidates:
        cat = c.get("symbol_category", "unknown")
        by_cat[cat] = by_cat.get(cat, 0) + 1
    for cat, cnt in sorted(by_cat.items(), key=lambda x: -x[1]):
        print(f"    {cat:<20} {cnt:>4}")
    print(f"\n  Output: {args.out}/step5a_candidates.json")
    if args.debug:
        print(f"          {args.out}/step5a_patches/  (annotated per-patch crops)")


if __name__ == "__main__":
    main()
