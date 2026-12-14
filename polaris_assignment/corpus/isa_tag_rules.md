# ISA-style tag validation excerpt

Source: `CDCI_TAG_EXTRACTION_DOCUMENTATION.md`, Step 5C (repository documentation excerpt).
This is a short, assignment-focused excerpt from the project's own technical documentation.

The tag syntax validator checks tag formats against 30 regular-expression patterns covering instrument types including FIT, PT, TT, LT, BV, GV, SDV, and PSV. The patterns allow 3–6 digit loop numbers, so they support short tags such as PT-208 and longer tags such as FIT-1001.

The business-rule checks include: a control valve must carry a function-letter prefix (F, T, P, L, A, Z, or X); a transmitter tag must end in T or IT; and a relief valve must start with RV or PSV.
