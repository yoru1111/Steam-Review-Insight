"""Test whether 1,000 reviews and copied reviews change the top 3 issues of a larger collection."""
import argparse
import json
import time
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

from src.analysis.issue_detection import add_issue_types
from src.analysis.priority import calculate_priorities
from src.analysis.sentiment import analyze_sentiment

SEED = 42
SHINGLE = 5
SIMILAR = 0.6
MIN_CHARS = 20
BANDS = ((20, 5), (25, 4), (33, 3))
CHOSEN = (25, 4)
METHODS = {"count_only": "review_count", "raw_score": "legacy_priority_score", "smoothed_score": "priority_score"}


def shingle_sets(texts):
    vocabulary = {}
    return [np.array(sorted({vocabulary.setdefault(text[i:i + SHINGLE], len(vocabulary))
                             for i in range(len(text) - SHINGLE + 1)}), dtype=np.int64) for text in texts]


def exact_pairs(sets):
    """Compare every pair. This is the baseline that LSH has to match."""
    sizes = np.array([len(s) for s in sets])
    columns = np.concatenate(sets)
    matrix = csr_matrix((np.ones(len(columns), np.int32), columns, np.r_[0, sizes.cumsum()]))
    transposed, pairs = matrix.T.tocsr(), set()
    for start in range(0, len(sets), 500):
        shared = (matrix[start:start + 500] @ transposed).tocoo()
        left, right = shared.row + start, shared.col
        similar = (left < right) & (shared.data >= SIMILAR * (sizes[left] + sizes[right] - shared.data))
        pairs.update(zip(left[similar].tolist(), right[similar].tolist()))
    return pairs


def minhash(sets, count=100):
    prime = (1 << 31) - 1
    rng = np.random.default_rng(SEED)
    a, b = rng.integers(1, prime, count), rng.integers(0, prime, count)
    return np.stack([((s[:, None] * a + b) % prime).min(axis=0) for s in sets])


def lsh_pairs(sets, signatures, bands, rows):
    """Return similar pairs, and how many candidate pairs had to be compared to find them."""
    candidates = set()
    for band in range(bands):
        buckets = defaultdict(list)
        for index, row in enumerate(signatures[:, band * rows:(band + 1) * rows]):
            buckets[row.tobytes()].append(index)
        for bucket in buckets.values():
            candidates.update(combinations(bucket, 2))
    pairs = set()
    for i, j in candidates:
        shared = len(np.intersect1d(sets[i], sets[j], assume_unique=True))
        if shared >= SIMILAR * (len(sets[i]) + len(sets[j]) - shared):
            pairs.add((i, j))
    return pairs, len(candidates)


def find_copies(df):
    """Report LSH against the full comparison and return the reviews left after removing copies."""
    unique = df.drop_duplicates("review_clean")
    long = unique[unique["review_clean"].str.len() >= MIN_CHARS]
    sets = shingle_sets(long["review_clean"])
    all_pairs = len(sets) * (len(sets) - 1) // 2
    start = time.perf_counter()
    truth = exact_pairs(sets) if all_pairs else set()
    report = {"identical_text": len(df) - len(unique), "compared_reviews": len(sets), "all_pairs": all_pairs,
              "similar_pairs": len(truth), "full_comparison_seconds": round(time.perf_counter() - start, 1), "lsh": []}
    start = time.perf_counter()
    if not all_pairs:
        report.update(near_copies_removed=0, remaining_reviews=len(unique))
        return report, unique
    signatures = minhash(sets)
    hashing = time.perf_counter() - start
    for bands, rows in BANDS:
        start = time.perf_counter()
        pairs, candidates = lsh_pairs(sets, signatures, bands, rows)
        report["lsh"].append({"bands": bands, "rows": rows, "candidates": candidates,
                              "candidate_pct": round(100 * candidates / all_pairs, 4),
                              "recall_pct": round(100 * len(pairs) / len(truth), 1) if truth else None,
                              "seconds": round(hashing + time.perf_counter() - start, 1)})
        if (bands, rows) == CHOSEN:
            copies = long.index[sorted({j for _, j in pairs})]
    remaining = unique.drop(copies)
    report["near_copies_removed"] = len(copies)
    report["remaining_reviews"] = len(remaining)
    return report, remaining


def rankings(df):
    ranked = [item for item in calculate_priorities(df) if item["priority_rank"] is not None]
    return {name: [item["issue_type"] for item in
                   sorted(ranked, key=lambda x: (-x[field], -x["review_count"], x["issue_type"]))]
            for name, field in METHODS.items()}


def mean_or_none(values):
    return round(float(np.mean(values)), 3) if values else None


def agreement(samples, full):
    """Average agreement between each sample's ranking and the ranking of all reviews."""
    results = [rankings(sample) for sample in samples]
    scores = {}
    for name, ranking in full.items():
        top = set(ranking[:3])
        sampled = [set(result[name][:3]) for result in results]

        scores[name] = {
            "top3_overlap": mean_or_none([len(items & top) / 3 for items in sampled]) if len(top) == 3 else None,
            "same_top3": mean_or_none([items == top for items in sampled]) if len(top) == 3 else None,
            "same_first": mean_or_none([row[name][:1] == ranking[:1] for row in results]) if ranking else None,
        }
    return scores


def stability(df, sizes=(500, 1000, 2000), draws=40, block=1000):
    if block <= 0 or draws <= 0 or any(size <= 0 for size in sizes):
        raise ValueError("Sample sizes, draws and block size must be positive")
    full = rankings(df)
    newest = df.sort_values(["created_at_utc", "review_id"], ascending=False)
    blocks = [newest.iloc[i:i + block] for i in range(0, len(newest) - block + 1, block)]
    return {"full_ranking": {name: order[:5] for name, order in full.items()},
            "skipped_sizes": [size for size in sizes if size > len(df)],
            "random_samples": {
                str(size): agreement((df.sample(size, random_state=seed) for seed in range(draws)), full)
                for size in sizes if size <= len(df)
            },
            "consecutive_blocks": {"size": block, "blocks": len(blocks), **agreement(blocks, full)}}


def run(df):
    if df.empty:
        raise ValueError("At least one review is required")
    df = add_issue_types(analyze_sentiment(df.reset_index(drop=True)))
    copies, remaining = find_copies(df)
    counts = {item["issue_type"]: item["review_count"] for item in calculate_priorities(df)}
    return {"reviews": len(df), "recommended_pct": round(100 * df["voted_up"].mean(), 2),
            "from": df["created_at_utc"].min(), "to": df["created_at_utc"].max(), "issue_counts": counts,
            "copies": copies, "ranking_without_copies": {n: o[:5] for n, o in rankings(remaining).items()},
            "stability": stability(df)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviews", type=Path, help="steam_reviews_clean.csv written by src.data_pipeline.cli")
    reviews = pd.read_csv(parser.parse_args().reviews, encoding="utf-8-sig", keep_default_na=False,
                          usecols=["review_id", "review_text", "review_clean", "voted_up", "created_at_utc"],
                          dtype={"review_id": str, "voted_up": bool})
    if reviews.empty:
        parser.error("The input CSV has no reviews")
    print(json.dumps(run(reviews), indent=2, ensure_ascii=False, allow_nan=False))
