"""Offline, synthetic recall benchmark. Run before/after with identical labels."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

FIXTURE = Path(__file__).parent / "tests/fixtures/echo_retrieval.json"


def baseline_rank(query, keywords, candidates, limit=8):
    """Frozen pre-stage-B keyword + first-500-char bigram score, no profile."""
    if not keywords:
        return []

    def grams(text):
        text = text.replace("\n", "").replace(" ", "")[:500]
        return {text} if len(text) < 2 else {text[i:i + 2] for i in range(len(text) - 1)}

    current = grams(query)
    kw = {k.lower() for k in keywords}
    scored = []
    for item in candidates:
        history = grams(item.content)
        similarity = len(current & history) / len(current | history) if current | history else 0
        score = 2 * len(kw & set(item.keywords or []))
        score += sum(k in item.content.lower() for k in kw) + similarity * 4
        if score >= 1:
            scored.append((item, score))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [item for item, _ in scored[:limit]]


def evaluate(rank, split=None):
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
    results = []
    for case in cases:
        if split and case["split"] != split:
            continue
        candidates = [SimpleNamespace(**item, title="", record_date="", created_at=None) for item in case["candidates"]]
        selected = {item.id for item in rank(case["query"], case["keywords"], candidates)}
        expected = set(case["relevant_ids"])
        results.append({"id": case["id"], "split": case["split"], "selected": sorted(selected),
                        "relevant": sorted(expected), "hits": len(selected & expected)})
    positives = [r for r in results if r["relevant"]]
    negatives = [r for r in results if not r["relevant"]]
    selected_count = sum(len(r["selected"]) for r in results)
    return {
        "cases": len(results), "positive_queries": len(positives), "negative_queries": len(negatives),
        "recall_at_8": sum(r["hits"] / len(r["relevant"]) for r in positives) / max(1, len(positives)),
        "candidate_precision": sum(r["hits"] for r in results) / max(1, selected_count),
        "negative_query_false_positive_rate": sum(bool(r["selected"]) for r in negatives) / max(1, len(negatives)),
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--split", choices=["development", "holdout"])
    args = parser.parse_args()
    if args.baseline:
        rank = baseline_rank
    else:
        from ai.retrieval import rank_records
        rank = rank_records
    print(json.dumps(evaluate(rank, args.split), ensure_ascii=False, indent=2))
