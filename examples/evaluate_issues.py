"""Evaluate a JSONL file of independently annotated English reviews."""

import argparse
import json
from pathlib import Path

from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.preprocessing import MultiLabelBinarizer

from src.analysis.issue_detection import ISSUE_KEYWORDS, classify_text
from src.data_pipeline.preprocessing import normalize


def metrics(expected, predicted, average):
    precision, recall, f1, _ = precision_recall_fscore_support(
        expected, predicted, average=average, zero_division=0
    )
    return {"precision": float(precision), "recall": float(recall), "f1": float(f1)}


def evaluate(rows):
    classes = [*ISSUE_KEYWORDS, "Other / Unclassified"]
    expected, predicted = [], []
    for number, row in enumerate(rows, 1):
        text = row.get("text")
        labels = row.get("issues")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Row {number} needs nonempty text")
        if not isinstance(labels, list) or any(label not in classes for label in labels):
            raise ValueError(f"Invalid issues at row {number}")
        if "Other / Unclassified" in labels and len(labels) > 1:
            raise ValueError(f"Unclassified must be the only label at row {number}")
        expected.append(labels)
        predicted.append(classify_text(normalize(text)[1]))
    if not expected:
        raise ValueError("No annotated reviews")
    truth = list(map(bool, expected))
    detected = list(map(bool, predicted))
    tn, fp, fn, tp = confusion_matrix(truth, detected, labels=[False, True]).ravel().tolist()
    encoder = MultiLabelBinarizer(classes=classes)
    actual = encoder.fit_transform(expected)
    guesses = encoder.transform(predicted)
    return {
        "reviews": len(expected),
        "complaint": {"tp": tp, "fp": fp, "fn": fn, "tn": tn, **metrics(truth, detected, "binary")},
        "issues_micro": metrics(actual, guesses, "micro"),
        "mismatched_rows": [
            i for i, (reference, result) in enumerate(zip(expected, predicted), 1)
            if set(reference) != set(result)
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations", type=Path)
    args = parser.parse_args()
    with args.annotations.open(encoding="utf-8-sig") as stream:
        print(json.dumps(evaluate(json.loads(line) for line in stream), indent=2))
