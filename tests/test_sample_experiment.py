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


@pytest.mark.parametrize("text", ["ok", "the game crashes when loading a save"])
def test_no_comparable_pairs(text):
    report, remaining = find_copies(frame([(text, True, [])] * 2))
    assert report["all_pairs"] == report["near_copies_removed"] == 0
    assert len(remaining) == 1


def test_insufficient_samples_are_not_reported_as_agreement():
    result = stability(frame([("ok", True, [])] * 5), sizes=(3, 10), draws=2)
    assert result["skipped_sizes"] == [10]
    assert result["random_samples"]["3"]["count_only"]["same_first"] is None
    assert result["consecutive_blocks"]["blocks"] == 0
    assert result["consecutive_blocks"]["count_only"]["top3_overlap"] is None
