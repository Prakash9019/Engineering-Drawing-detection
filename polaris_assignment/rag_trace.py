#!/usr/bin/env python3
"""Small, auditable BM25 + Gemini RAG trace runner for the Polaris assignment.

This is an isolated assignment demo. It does not replace the production drawing
pipeline, which currently uses structured Excel/JSON lookups for bounded inputs.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent
DEFAULT_CORPUS = ROOT / "corpus"
TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "before", "by", "does",
    "for", "from", "how", "in", "is", "it", "of", "on", "or", "the",
    "this", "to", "what", "which", "with", "would",
}


@dataclass
class Chunk:
    chunk_id: str
    source: str
    text: str
    tokens: list[str]


def tokenize(text: str) -> list[str]:
    return [
        token.lower()
        for token in TOKEN_RE.findall(text)
        if token.lower() not in STOPWORDS
    ]


def load_chunks(corpus_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(corpus_dir.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
        for index, paragraph in enumerate(paragraphs, start=1):
            # Keep headings with the following paragraph so retrieval retains context.
            if paragraph.startswith("# ") and index < len(paragraphs):
                continue
            chunk_id = f"{path.stem}::p{index:02d}"
            tokens = tokenize(paragraph)
            if tokens:
                chunks.append(Chunk(chunk_id, path.name, paragraph, tokens))
    return chunks


def bm25(query: str, chunks: list[Chunk], top_k: int = 3, k1: float = 1.5, b: float = 0.75):
    query_terms = list(dict.fromkeys(tokenize(query)))
    if not chunks or not query_terms:
        return []
    avgdl = sum(len(c.tokens) for c in chunks) / len(chunks)
    doc_freq: dict[str, int] = {}
    for term in query_terms:
        doc_freq[term] = sum(1 for c in chunks if term in set(c.tokens))
    scored = []
    for chunk in chunks:
        tf: dict[str, int] = {}
        for token in chunk.tokens:
            tf[token] = tf.get(token, 0) + 1
        score = 0.0
        for term in query_terms:
            freq = tf.get(term, 0)
            if not freq:
                continue
            df = doc_freq[term]
            idf = math.log(1 + (len(chunks) - df + 0.5) / (df + 0.5))
            denom = freq + k1 * (1 - b + b * len(chunk.tokens) / max(avgdl, 1))
            score += idf * (freq * (k1 + 1)) / denom
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
    return [
        {"rank": rank, "score": round(score, 6), **asdict(chunk)}
        for rank, (score, chunk) in enumerate(scored[:top_k], start=1)
    ]


def run_self_test(corpus_dir: Path) -> int:
    chunks = load_chunks(corpus_dir)
    good = bm25("Which tag formats and loop number lengths are supported for FIT instrument tags?", chunks, 3)
    weak = bm25("What is the normalized tag number for BV-02206?", chunks, 1)
    good_sources = {item["source"] for item in good}
    weak_sources = {item["source"] for item in weak}
    assert "isa_tag_rules.md" in good_sources, "Good-query test did not retrieve ISA tag rules."
    assert "drawing_notes_recreated.md" not in weak_sources, (
        "The weak-query fixture no longer demonstrates the intended retrieval miss; "
        "review corpus/query or adjust the test expectation."
    )
    print(json.dumps({
        "status": "passed",
        "good_query_top_sources": sorted(good_sources),
        "weak_query_top1_sources": sorted(weak_sources),
        "note": "Retrieval-only fixture test; no LLM answer was generated."
    }, indent=2))
    return 0


def generate_answer(query: str, retrieved: list[dict], model: str) -> str:
    api_key = os.getenv("GEMINI_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Set GEMINI_KEY or GOOGLE_API_KEY before generating an answer.")
    try:
        from google import genai
    except ImportError as exc:
        raise RuntimeError("Install repository requirements first: pip install -r requirements.txt") from exc

    client = genai.Client(api_key=api_key)
    evidence = "\n\n".join(
        f"[{item['chunk_id']}] Source: {item['source']} | BM25 score: {item['score']}\n{item['text']}"
        for item in retrieved
    ) or "(No evidence retrieved.)"
    prompt = f"""You are a cautious engineering-document assistant.
Answer the user's question using ONLY the retrieved evidence below.
Do not infer project-specific rules that are absent from the evidence.
If the evidence is insufficient, say exactly what is missing and state that you cannot determine the answer.
Cite supporting chunk IDs inline. Do not treat recreated sample content as a real client record.

Question: {query}

Retrieved evidence:
{evidence}

Return a concise answer and a one-line evidence sufficiency assessment."""
    response = client.models.generate_content(model=model, contents=prompt)
    return (response.text or "").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", help="Question to retrieve and answer.")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--model", default="gemini-2.5-flash")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, help="Optional JSON trace output path.")
    parser.add_argument("--self-test", action="store_true", help="Run offline retrieval fixture checks.")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test(args.corpus)
    if not args.query:
        parser.error("Provide --query or use --self-test.")
    if args.top_k < 1 or args.top_k > 20:
        parser.error("--top-k must be between 1 and 20.")

    chunks = load_chunks(args.corpus)
    retrieved = bm25(args.query, chunks, args.top_k)
    answer = generate_answer(args.query, retrieved, args.model)
    trace = {
        "query": args.query,
        "retrieval": {"method": "BM25 lexical retrieval", "top_k": args.top_k},
        "retrieved": retrieved,
        "answer": answer,
        "model": args.model,
        "corpus_dir": str(args.corpus),
        "recreated_data_notice": "drawing_notes_recreated.md and valve_reference.md are illustrative sample data.",
    }
    rendered = json.dumps(trace, indent=2, ensure_ascii=False)
    print(rendered)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
        print(f"Trace saved to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
