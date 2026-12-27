import pytest

from examples.evaluate_issues import evaluate


def test_detection_and_category_metrics_are_separate():
    result = evaluate([
        {"text": "Game crashes", "issues": ["Bugs / Crashes", "Gameplay"]},
        {"text": "Great story", "issues": []},
        {"text": "It closes itself", "issues": ["Bugs / Crashes"]},
        {"text": "High ping", "issues": []},
    ])
    assert result["complaint"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 1,
                                   "precision": 0.5, "recall": 0.5, "f1": 0.5}
    assert result["issues_micro"]["f1"] == pytest.approx(0.4)
    assert result["mismatched_rows"] == [1, 3, 4]


def test_unknown_labels_are_rejected():
    with pytest.raises(ValueError, match="row 1"):
        evaluate([{"text": "Crashes", "issues": ["Bug"]}])


def test_benchmark_excludes_shared_games_and_copied_text():
    from examples.benchmark import split_games

    train = [{"appid": 1, "text": "first"}, {"appid": 2, "text": "same"},
             {"appid": 3, "text": "different"}]
    assert split_games(train, [{"appid": 1, "text": "same"}]) == [train[-1]]
