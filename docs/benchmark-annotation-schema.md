# CDCI Drawing Benchmark Annotation Schema v1

One JSON object per line in UTF-8 JSONL. Keep a data manifest outside the repository if drawings are confidential.

Required fields:
- drawing_id: stable non-identifying ID for the drawing
- ground_truth_tags: list of canonical tag strings reviewed by an engineering annotator
- predicted_tags: list of canonical tag strings emitted by the pipeline

Optional future extensions:
- ground_truth_boxes and predicted_boxes in normalized [x1,y1,x2,y2] coordinates
- ground_truth_hierarchy and predicted_hierarchy as directed edges
- extraction_scope, revision cloud polygons, source stage IDs and annotation provenance

The v1 evaluator computes exact normalized tag-set metrics only. It does not score geometry, OCR character error, hierarchy correctness, or review appropriateness. Never report benchmark scores from unlabelled or synthetic examples as model accuracy.
