import pandas as pd
import pytest

from examples.sample_experiment import agreement, find_copies, rankings, stability


def frame(rows):
    return pd.DataFrame([{"review_id": str(i), "review_text": text, "review_clean": text, "voted_up": voted,
                          "created_at_utc": f"2026-01-{i % 28 + 1:02d}", "sentiment_score": -0.5, "issue_types": issues}
                         for i, (text, voted, issues) in enumerate(rows)])


def test_copies_are_found_and_only_the_first_is_kept():
    df = frame([("the game crashes every time i open the map", False, []),
                ("the game crashes every time i open the map!", False, []),
                ("the game crashes every time i open the map", False, []),
                ("beautiful soundtrack and a moving story about family", True, []),
                ("ok", True, [])])
    report, remaining = find_copies(df)
    assert report["identical_text"] == 1
    assert report["similar_pairs"] == 1
    assert report["near_copies_removed"] == 1
    assert all(row["recall_pct"] == 100 for row in report["lsh"])
    assert remaining["review_id"].tolist() == ["0", "3", "4"]


def test_agreement_is_full_for_the_same_reviews_and_lower_for_others():
    df = frame([("a", False, ["Gameplay"])] * 6 + [("b", False, ["Monetization"])] * 5
               + [("c", False, ["Bugs / Crashes"])] * 4 + [("d", False, ["Game Balance"])] * 3)
    full = rankings(df)
    assert agreement([df], full)["count_only"] == {"top3_overlap": 1.0, "same_top3": 1.0, "same_first": 1.0}
    assert agreement([df.iloc[6:]], full)["count_only"] == {
        "top3_overlap": pytest.approx(0.667), "same_top3": 0.0, "same_first": 0.0}
    assert stability(df, sizes=(18,), draws=2, block=9)["consecutive_blocks"]["blocks"] == 2
