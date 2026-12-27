"""Compare project rules and a train-only TF-IDF baseline on human annotations."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupShuffleSplit
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import make_pipeline

from examples.evaluate_issues import metrics
from src.analysis.clustering import select_k
from src.analysis.config import ClusteringConfig
from src.analysis.tfidf import vectorize_reviews
from src.analysis.issue_detection import classify_text, detect_complaint
from src.analysis.positive_aspects import classify_positive_aspects
from src.data_pipeline.preprocessing import normalize

ASPECTS = {
    "story": {"Story / Narrative", "Story / Dialogue Length"},
    "gameplay": {"Gameplay", "Game Balance", "Quest / Progression Design"},
    "visual": {"Graphics / Visuals"},
    "audio": {"Sound / Music"},
    "technical": {"Bugs / Crashes", "Performance / Optimization"},
    "price": {"Monetization"},
}


def rule_aspects(text):
    labels = set(classify_text(text)) | set(classify_positive_aspects(text))
    return [bool(labels & group) for group in ASPECTS.values()]


def predict(train, labels, test):
    model = make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, max_features=40000),
        OneVsRestClassifier(LogisticRegression(class_weight="balanced", max_iter=500, random_state=42)),
    )
    return model.fit(train, labels).predict(test)


def split_games(train, test):
    games = {row["appid"] for row in test}
    texts = {row["text"] for row in test}
    return [row for row in train if row["appid"] not in games and row["text"] not in texts]


def steam_benchmark(directory, genres):
    def load(part):
        rows = json.loads((directory / f"{part}.json").read_text(encoding="utf-8"))
        for row in rows:
            row["text"] = normalize(row["cleaned_review"])[1]
        return rows

    test = load("test")
    train = split_games(load("train"), test)

    def targets(rows):
        return np.array([[row[f"label_{name}"] for name in ASPECTS] for row in rows])

    texts = [row["text"] for row in test]
    vectors, _ = vectorize_reviews(pd.DataFrame({"review_clean": texts}))
    selected, candidates = select_k(vectors, ClusteringConfig())
    truth = targets(test)
    rules = np.array([rule_aspects(text) for text in texts])
    learned = predict([row["text"] for row in train], targets(train), texts)
    games = np.array([row["appid"] for row in test])

    def scores(mask):
        return {
            "reviews": int(mask.sum()), "games": len(set(games[mask])),
            "rules": metrics(truth[mask], rules[mask], "micro"),
            "logistic": metrics(truth[mask], learned[mask], "micro"),
        }

    tags = [genres.get(str(game), []) for game in games]
    return {
        "train": len(train), "train_games": len({row["appid"] for row in train}),
        "clustering": {"selected_k": selected, "candidates": candidates},
        "test": scores(np.ones(len(test), dtype=bool)),
        "aspects": {
            name: {"support": int(truth[:, i].sum()),
                   "rules": metrics(truth[:, i], rules[:, i], "binary"),
                   "logistic": metrics(truth[:, i], learned[:, i], "binary")}
            for i, name in enumerate(ASPECTS)
        },
        "matched": scores(np.array([bool(row) for row in tags])),
        "genres": {
            genre: scores(np.array([genre in row for row in tags]))
            for genre in sorted(set().union(*tags))
        },
    }


def complaint_benchmark(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    texts = np.array([normalize(row[1])[1] for row in rows])
    labels = np.array([int(row[2]) for row in rows])
    split = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42)
    train, test = next(split.split(texts, groups=texts))
    learned = predict(texts[train], labels[train], texts[test])
    rules = [detect_complaint(text) for text in texts[test]]
    return {"train": len(train), "test": len(test), "positive": int(labels[test].sum()),
            "rules": metrics(labels[test], rules, "binary"),
            "logistic": metrics(labels[test], learned, "binary")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("steam", type=Path)
    parser.add_argument("complaints", type=Path)
    args = parser.parse_args()
    genres = json.loads(Path(__file__).with_name("benchmark_genres.json").read_text())
    print(json.dumps({"steam": steam_benchmark(args.steam, genres),
                      "social_complaints": complaint_benchmark(args.complaints)}, indent=2))
