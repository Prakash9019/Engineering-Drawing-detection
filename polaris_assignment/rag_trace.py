#!/usr/bin/env python3
"""Auditable BM25 + OpenRouter RAG trace runner for the Polaris assignment.

This isolated experiment demonstrates retrieval over engineering-document excerpts.
It does not replace or claim to be the production drawing pipeline.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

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
    return [t.lower() for t in TOKEN_RE.findall(text) if t.lower() not in STOPWORDS]


def load_chunks(corpus_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(corpus_dir.glob("*.md")):
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")) if p.strip()]
        for index, paragraph in enumerate(paragraphs, start=1):
            if paragraph.startswith("# ") and index < len(paragraphs):
                continue
            tokens = tokenize(paragraph)
            if tokens:
                chunks.append(Chunk(f"{path.stem}::p{index:02d}", path.name, paragraph, tokens))
    return chunks


def rank_all(query: str, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75) -> list[dict]:
    """Return every chunk, including zero-overlap chunks, in deterministic rank order."""
    terms = list(dict.fromkeys(tokenize(query)))
    if not chunks:
        return []
    avgdl = sum(len(c.tokens) for c in chunks) / len(chunks) or 1.0
    doc_freq = {term: sum(term in set(c.tokens) for c in chunks) for term in terms}
    scored = []
    for chunk in chunks:
        tf: dict[str, int] = {}
        for token in chunk.tokens:
            tf[token] = tf.get(token, 0) + 1
        score = 0.0
        for term in terms:
            freq = tf.get(term, 0)
            if not freq:
                continue
            df = doc_freq[term]
            idf = math.log(1 + (len(chunks) - df + 0.5) / (df + 0.5))
            denom = freq + k1 * (1 - b + b * len(chunk.tokens) / avgdl)
            score += idf * (freq * (k1 + 1)) / denom
        scored.append((score, chunk))
    scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
    return [
        {
            "rank": rank,
            "chunk_id": chunk.chunk_id,
            "source": chunk.source,
            "bm25_score": round(score, 6),
            "score": round(score, 6),
            "text": chunk.text,
        }
        for rank, (score, chunk) in enumerate(scored, start=1)
    ]


def is_governing_rule_chunk(item: dict) -> bool:
    """Identify rule-bearing General Notes paragraphs, not every paragraph in the file.

    The assignment fixture uses explicit NOTE-numbered paragraphs. Requiring the
    inheritance language prevents sample banners, headers, and harness commentary
    from being injected into the generation context.
    """
    if not item["source"].lower().endswith("drawing_notes_recreated.md"):
        return False
    text = item["text"].strip()
    return bool(
        re.match(r"^NOTE\\s+\\d+\\s*:", text, flags=re.IGNORECASE)
        and re.search(r"\\binherit(?:s)?\\s+area\\s+prefix\\b", text, flags=re.IGNORECASE)
    )


def select_context(all_ranked_scores: list[dict], top_k: int, pin_notes: bool = False) -> list[dict]:
    selected = [dict(item, pinned=False) for item in all_ranked_scores if item["bm25_score"] > 0][:top_k]
    if pin_notes:
        selected_ids = {item["chunk_id"] for item in selected}
        for item in all_ranked_scores:
            if not is_governing_rule_chunk(item):
                continue
            if item["chunk_id"] not in selected_ids:
                selected.append(dict(item, pinned=True))
                selected_ids.add(item["chunk_id"])
            else:
                for selected_item in selected:
                    if selected_item["chunk_id"] == item["chunk_id"]:
                        selected_item["pinned"] = True
                        break
    return selected


def retrieve(query: str, chunks: list[Chunk], top_k: int = 3, pin_notes: bool = False):
    ranked = rank_all(query, chunks)
    return ranked, select_context(ranked, top_k, pin_notes)


def run_self_test(corpus_dir: Path) -> int:
    chunks = load_chunks(corpus_dir)
    good_ranked, good = retrieve(
        "Which tag formats and loop number lengths are supported for FIT instrument tags?",
        chunks, 3,
    )
    weak_ranked, baseline = retrieve(
        "What is the normalized tag number for BV-02206?", chunks, 1,
    )
    _, experiment = retrieve(
        "What is the normalized tag number for BV-02206?", chunks, 1, pin_notes=True,
    )
    good_sources = {x["source"] for x in good}
    baseline_sources = {x["source"] for x in baseline}
    experiment_sources = {x["source"] for x in experiment}
    assert "isa_tag_rules.md" in good_sources, "FIT query did not retrieve ISA tag rules."
    assert "valve_reference.md" in baseline_sources, "Baseline BV query did not retrieve valve reference."
    assert "drawing_notes_recreated.md" not in baseline_sources, "Baseline no longer reproduces the intended miss."
    assert "drawing_notes_recreated.md" in experiment_sources, "Pinned-notes experiment did not recover General Notes."
    note_rank = next(x["rank"] for x in weak_ranked if x["source"] == "drawing_notes_recreated.md")
    print(json.dumps({
        "status": "passed",
        "fit_top_sources": sorted(good_sources),
        "weak_baseline_top_sources": sorted(baseline_sources),
        "weak_experiment_sources": sorted(experiment_sources),
        "general_notes_baseline_rank": note_rank,
        "note": "Offline retrieval-only checks; no OpenRouter call or generated answer."
    }, indent=2))
    return 0


def generate_answer(query: str, retrieved: list[dict], model: str) -> dict:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not set. Set it in your local environment; never commit the key."
        )

    evidence = "\n\n".join(
        f"[{item['chunk_id']}] Source: {item['source']} | BM25 score: {item['bm25_score']} | pinned: {item['pinned']}\n{item['text']}"
        for item in retrieved
    ) or "(No evidence retrieved.)"
    prompt = f"""You are a cautious engineering-document assistant.
Answer using ONLY the evidence below. Do not invent missing project rules.
If evidence is insufficient, say so. Cite chunk IDs inline.
Treat all content marked RECREATED SAMPLE as illustrative, not a real client record.
Apply a governing General Notes prefix only when the retrieved evidence explicitly supports it.

Question: {query}

Retrieved evidence:
{evidence}

Return a concise answer and a one-line evidence sufficiency assessment."""

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Answer engineering-document questions using only supplied evidence."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/Prakash9019/Engineering-Drawing-detection",
            "X-OpenRouter-Title": "Polaris RAG Assignment Harness",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenRouter returned HTTP {exc.code}: {details[:1500]}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach OpenRouter: {exc.reason}") from None

    choices = result.get("choices") or []
    if not choices:
        raise RuntimeError(f"OpenRouter response contained no choices: {json.dumps(result)[:1500]}")
    message = choices[0].get("message") or {}
    answer = message.get("content")
    if isinstance(answer, list):
        answer = "\n".join(
            part.get("text", "") for part in answer if isinstance(part, dict)
        )
    if not answer:
        raise RuntimeError("OpenRouter returned an empty assistant message.")

    return {
        "text": answer.strip(),
        "provider": "OpenRouter",
        "requested_model": model,
        "returned_model": result.get("model"),
        "generation_id": result.get("id"),
        "usage": result.get("usage") or {},
    }

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument(
        "--model",
        default=os.getenv("OPENROUTER_MODEL", "meta/muse-ember-1.1:free"),
        help="OpenRouter model slug (default: OPENROUTER_MODEL or openrouter/free).",
    )
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--pin-notes", action="store_true", help="Add governing General Notes chunks to context.")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test(args.corpus)
    if not args.query:
        parser.error("Provide --query or use --self-test.")
    if not 1 <= args.top_k <= 20:
        parser.error("--top-k must be between 1 and 20.")

    chunks = load_chunks(args.corpus)
    all_ranked_scores, retrieved = retrieve(args.query, chunks, args.top_k, args.pin_notes)
    generation = generate_answer(args.query, retrieved, args.model)
    trace = {
        "query": args.query,
        "top_k": args.top_k,
        "pin_notes": args.pin_notes,
        "retrieval_method": "BM25 lexical retrieval",
        "retrieved_chunks": retrieved,
        "all_ranked_scores": all_ranked_scores,
        "answer": generation["text"],
        "provider": generation["provider"],
        "model": generation["returned_model"] or generation["requested_model"],
        "requested_model": generation["requested_model"],
        "generation_id": generation["generation_id"],
        "usage": generation["usage"],
        "recreated_data_notice": "drawing_notes_recreated.md and valve_reference.md are illustrative recreated sample data.",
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
