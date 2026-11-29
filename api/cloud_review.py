"""Adapter that embeds the existing Step 2C cloud editor in the local API."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2

from step2c_cloud_editor.step2c_cloud_editor import (
    encode_image_b64,
    generate_all_outputs,
    load_editor_html,
    prepare_editor_data,
)


def _load_review_inputs(workspace: Path) -> tuple[Any, dict[str, Any], float, dict[str, Any]]:
    """Load only artifacts produced by this job's pre-review graph."""
    payload_path = workspace / "worker_payload.json"
    clouds_path = workspace / "outer_clouds_v2.json"
    if not payload_path.is_file() or not clouds_path.is_file():
        raise FileNotFoundError("Cloud review artifacts are not ready yet.")
    state = json.loads(payload_path.read_text(encoding="utf-8"))
    context_path = workspace / "drawing_context.json"
    context = json.loads(context_path.read_text(encoding="utf-8")) if context_path.is_file() else {}
    image_path = Path(context.get("raster_path") or state.get("drawing_path", "")).resolve()
    if workspace not in image_path.parents or not image_path.is_file():
        raise FileNotFoundError("The job's review raster is unavailable.")
    image = cv2.imread(str(image_path))
    if image is None:
        raise ValueError("The job's review raster could not be read.")
    cloud_data = json.loads(clouds_path.read_text(encoding="utf-8"))
    json_size = cloud_data.get("stats", {}).get("image_size", [])
    if len(json_size) != 2 or not json_size[0]:
        raise ValueError("Cloud detection output does not include its image size.")
    scale_j2i = image.shape[1] / float(json_size[0])
    return image, cloud_data, scale_j2i, context


def editor_data(workspace: Path) -> tuple[dict[str, Any], str | None]:
    image, cloud_data, scale_j2i, _ = _load_review_inputs(workspace)
    overlay_path = workspace / "overlay_v2.jpg"
    overlay_b64 = None
    if overlay_path.is_file():
        overlay = cv2.imread(str(overlay_path))
        if overlay is not None:
            overlay_b64 = encode_image_b64(overlay)
    return prepare_editor_data(image, cloud_data, scale_j2i), overlay_b64


def editor_html(job_id: str) -> str:
    """Keep the existing editor unchanged while namespaceing its API calls."""
    route = f"/api/jobs/{job_id}/cloud-review"
    return (load_editor_html()
            .replace("fetch('/api/data')", f"fetch('{route}/data')")
            .replace("fetch('/api/overlay')", f"fetch('{route}/overlay')")
            .replace("fetch('/api/save'", f"fetch('{route}'"))


def save_approval(workspace: Path, payload: dict[str, Any]) -> dict[str, Any]:
    image, cloud_data, scale_j2i, _ = _load_review_inputs(workspace)
    display_scale = image.shape[1] and 2400 / image.shape[1]
    return generate_all_outputs(payload, image, cloud_data, scale_j2i, display_scale, workspace)
