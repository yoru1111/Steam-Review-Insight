import json

import pandas as pd
import pytest

from src.analysis.clustering import cluster_reviews
from src.analysis.config import AnalysisConfig, ClusteringConfig, PriorityWeights, TfidfConfig
from src.analysis.exceptions import ClusteringError, EmptyVocabularyError, InputValidationError
import src.analysis.issue_detection as issue_detection
from src.analysis.issue_detection import add_issue_types, annotate_cluster_types, classify_text, detect_complaint
from src.analysis.pipeline import analyze_reviews
from src.analysis.positive_aspects import add_positive_aspects, classify_positive_aspects, summarize_positive_aspects
from src.analysis.priority import calculate_priorities
from src.analysis.sentiment import analyze_sentiment
from src.analysis.tfidf import vectorize_reviews


def test_tfidf_normal(reviews_df):
    vectors, vectorizer = vectorize_reviews(reviews_df, TfidfConfig(ngram_range=(1, 2)))
    assert vectors.shape[0] == len(reviews_df)
    assert "crash" in vectorizer.get_feature_names_out()


def test_tfidf_preserves_negation():
    df = pd.DataFrame({"review_clean": ["not good game", "never bad game"]})
    _, vectorizer = vectorize_reviews(df)
    assert {"not", "never"} <= set(vectorizer.get_feature_names_out())


def test_tfidf_small_collection():
    df = pd.DataFrame({"review_clean": ["great game", "bad crash"]})
    vectors, _ = vectorize_reviews(df)
    assert vectors.shape[0] == 2


def test_empty_vocabulary():
    with pytest.raises(EmptyVocabularyError):
        vectorize_reviews(pd.DataFrame({"review_clean": ["", None, "the and"]}))


def test_missing_column_and_empty_frame(reviews_df):
    with pytest.raises(InputValidationError):
        analyze_reviews(reviews_df.drop(columns=["review_text"]))
    with pytest.raises(InputValidationError):
        analyze_reviews(reviews_df.iloc[0:0])


def test_voted_up_must_be_boolean(reviews_df):
    as_strings = reviews_df.assign(voted_up=reviews_df["voted_up"].map(str))
    with pytest.raises(InputValidationError, match="voted_up"):
        analyze_reviews(as_strings)


def test_k_greater_than_reviews(reviews_df):
    vectors, _ = vectorize_reviews(reviews_df.head(2))
    with pytest.raises(ClusteringError):
        cluster_reviews(vectors, ClusteringConfig(k=3))


def test_cluster_count_and_assignments(reviews_df):
    vectors, _ = vectorize_reviews(reviews_df)
    labels, _, _, _ = cluster_reviews(vectors, ClusteringConfig(k=4))
    assert len(labels) == len(reviews_df)
    assert 1 < len(set(labels)) <= 4


def test_sentiment_does_not_overwrite_steam_label(reviews_df):
    original = reviews_df["sentiment"].copy()
    result = analyze_sentiment(reviews_df)
    assert result["sentiment"].equals(original)
    assert result.loc[3, "sentiment_score"] > 0
    assert result.loc[0, "sentiment_label"] == "Negative"


def test_issue_multilabel_and_unclassified():
    assert classify_text("Crash and low FPS performance") == ["Bugs / Crashes", "Performance / Optimization"]
    assert classify_text("A poetic adventure") == []


@pytest.mark.parametrize(("text", "complaint", "issues"), [
    ("I love the gameplay", False, []),
    ("I haven't encountered any bugs", False, []),
    ("Great game, but it still has bugs", True, ["Bugs / Crashes"]),
    ("I cannot finish the quest", True, ["Bugs / Crashes", "Gameplay"]),
    ("The game runs slowly even on low settings", True, ["Performance / Optimization"]),
])
def test_complaint_context_rules(text, complaint, issues):
    assert detect_complaint(text) is complaint
    assert classify_text(text) == issues


@pytest.mark.parametrize(("text", "complaint", "issues"), [
    ("Combat feels responsive and fun", False, []),
    ("No crashes anymore and performance is great", False, []),
    ("The inventory menu is confusing", True, ["UI / Usability"]),
    ("The quest is stuck and I cannot progress", True, ["Bugs / Crashes", "Gameplay"]),
    ("It is overpriced and not worth the money", True, ["Monetization"]),
])
def test_complaint_rules_on_holdout_synthetic_phrases(text, complaint, issues):
    assert detect_complaint(text) is complaint
    assert classify_text(text) == issues


@pytest.mark.parametrize(("text", "issue"), [
    ("The game won't launch after the loading screen", "Bugs / Crashes"),
    ("The game doesnt even start after the patch", "Bugs / Crashes"),
    ("Enemy AI is dumb and ruins combat", "Gameplay"),
    ("Enemy AI still has major flaws", "Gameplay"),
    ("The HUD is confusing", "UI / Usability"),
    ("Key rebinding issues make the controls frustrating", "UI / Usability"),
    ("Hardware compatibility issues make it unplayable on older GPUs", "Performance / Optimization"),
    ("The update is unplayable if you use an old graphics card", "Performance / Optimization"),
    ("This edition costs too much", "Monetization"),
    ("The story is poorly written", "Story / Narrative"),
    ("Story choices rarely matter", "Story / Narrative"),
    ("There is too much dialogue", "Story / Dialogue Length"),
    ("There is too much unnecessary text", "Story / Dialogue Length"),
    ("Exploration is limited and the open world feels lifeless", "Content / Open World"),
    ("Character customization is disappointing", "Customization"),
    ("Character customization is quite limited", "Customization"),
    ("I wish we could customize vehicles", "Customization"),
    ("There is no developer communication", "Developer Support"),
    ("The developers do not seem to fix reported problems", "Developer Support"),
    ("They don't even seem to address reported issues", "Developer Support"),
    ("Quest design is confusing", "Quest / Progression Design"),
    ("Waiting forever to trigger new missions is frustrating", "Quest / Progression Design"),
])
def test_high_confidence_issue_expressions(text, issue):
    assert detect_complaint(text) is True
    assert issue in classify_text(text)


@pytest.mark.parametrize("text", [
    "The game launches quickly and loading is smooth",
    "Enemy AI is smart and combat is fun",
    "The HUD and inventory are easy to use",
    "It runs well on my older graphics card",
    "The price is fair and worth the money",
    "The story and writing are excellent",
    "The dialogue is concise and enjoyable",
    "The open world is beautiful and exploration is rewarding",
    "Character customization is excellent",
    "The developers communicate and release useful fixes",
    "Quest design and mission pacing are great",
])
def test_issue_nouns_in_praise_are_not_issues(text):
    assert detect_complaint(text) is False
    assert classify_text(text) == []


@pytest.mark.parametrize("text", ["The game is not interesting", "This game sux"])
def test_clear_short_complaints_remain_unclassified_issues(text):
    assert detect_complaint(text) is True
    assert classify_text(text) == ["Other / Unclassified"]


@pytest.mark.parametrize(("text", "issues"), [
    ("Good game, but too many cheaters", ["Gameplay"]),
    ("Great game, but terrible lag and frequent crashes",
     ["Bugs / Crashes", "Performance / Optimization"]),
    ("The game is fun, but matchmaking is unfair", ["Game Balance"]),
    ("Great game, no lag at all", []),
    ("They finally fixed the bugs", []),
    ("Worst game ever", ["Other / Unclassified"]),
])
def test_second_pass_other_classification_examples(text, issues):
    assert set(classify_text(text)) == set(issues)


def test_second_pass_supports_multiple_labels():
    assert classify_text("Too many cheaters and matchmaking is unfair") == [
        "Gameplay", "Game Balance",
    ]


def test_second_pass_is_not_called_for_concrete_primary_issue(monkeypatch):
    def unexpected(_text):
        raise AssertionError("second-pass classifier must not run")

    monkeypatch.setattr(issue_detection, "classify_other_complaint", unexpected)
    assert set(classify_text("Terrible lag and frequent crashes")) == {
        "Bugs / Crashes", "Performance / Optimization",
    }


@pytest.mark.parametrize("text", [
    "This game is not bad",
    "No cheaters in my matches",
    "Matchmaking is not unfair",
    "There is no high ping",
])
def test_second_pass_negated_complaints_are_not_issues(text):
    assert detect_complaint(text) is False
    assert classify_text(text) == []


@pytest.mark.parametrize("text", [
    "The black screen was fixed",
    "The HUD is not confusing",
    "The missions aren't repetitive",
    "The price isn't expensive",
    "The story isn't bad",
    "The dialogue is not too long",
    "Exploration is not limited",
    "Customization is not disappointing",
])
def test_negated_or_resolved_quality_problems_are_not_issues(text):
    assert detect_complaint(text) is False
    assert classify_text(text) == []


def test_add_issue_types_separates_complaint_from_steam_vote():
    frame = pd.DataFrame({
        "review_clean": ["great game but it still has bugs", "i love the gameplay"],
        "voted_up": [True, False],
    })
    result = add_issue_types(frame)
    assert result["is_complaint"].tolist() == [True, False]
    assert result["issue_types"].tolist() == [["Bugs / Crashes"], []]


def test_pipeline_result_and_json(reviews_df):
    config = AnalysisConfig(min_priority_reviews=1)
    config.clustering.k = 4
    result = analyze_reviews(reviews_df, config)
    assert result["summary"]["review_count"] == len(reviews_df)
    assert sum(c["review_count"] for c in result["clusters"]) == len(reviews_df)
    assert all(c["keywords"] and c["representative_reviews"] for c in result["clusters"])
    assert all(c["label_kind"] in {"general", "issue", "other", "mixed"} for c in result["clusters"])
    assert all(c["representative_label"] for c in result["clusters"])
    assert "positive_aspects" in result
    assert result["positive_aspects"]
    assert all(item["sufficient_evidence"] is (item["review_count"] >= config.min_priority_reviews)
               for item in result["positive_aspects"])
    assert json.loads(json.dumps(result))["game"]["app_id"] == 999


@pytest.mark.parametrize(("text", "aspects"), [
    ("Fun gameplay with responsive controls", ["Gameplay"]),
    ("The graphics are stunning and the soundtrack is amazing",
     ["Graphics / Visuals", "Sound / Music"]),
    ("I loved the story and enjoyed exploring", ["Story / Narrative", "Content / Exploration"]),
    ("Good game", []),
    ("Nice, simply the best", []),
    ("The graphics are terrible and gameplay is boring", []),
    ("The graphics are not good and the gameplay isn't fun", []),
])
def test_positive_aspect_context_rules(text, aspects):
    assert classify_positive_aspects(text) == aspects


def test_positive_and_complaint_labels_are_independent_in_mixed_review():
    text = "The soundtrack is amazing, but gameplay is repetitive and boring"
    assert classify_positive_aspects(text) == ["Sound / Music"]
    assert classify_text(text) == ["Gameplay"]


@pytest.mark.parametrize(("min_reviews", "graphics_evidence", "sound_evidence"), [
    (1, True, True), (2, True, False), (3, False, False),
])
def test_positive_aspect_summary_is_multilabel_and_uses_total_review_denominator(
    min_reviews, graphics_evidence, sound_evidence
):
    frame = pd.DataFrame([
        {"review_id": 1, "review_text": "Amazing graphics and excellent soundtrack", "sentiment_score": 0.8,
         "voted_up": True},
        {"review_id": 2, "review_text": "The graphics are stunning", "sentiment_score": 0.6, "voted_up": False},
        {"review_id": 3, "review_text": "Good game", "sentiment_score": 0.7, "voted_up": True},
    ])
    summary = summarize_positive_aspects(add_positive_aspects(frame), representative_count=1, min_reviews=min_reviews)
    by_type = {item["aspect_type"]: item for item in summary}

    assert [item["aspect_type"] for item in summary] == ["Graphics / Visuals", "Sound / Music"]
    assert by_type["Graphics / Visuals"]["sufficient_evidence"] is graphics_evidence
    assert by_type["Sound / Music"]["sufficient_evidence"] is sound_evidence
    assert by_type["Graphics / Visuals"]["review_count"] == 2
    assert by_type["Graphics / Visuals"]["review_ratio"] == pytest.approx(2 / 3)
    assert by_type["Sound / Music"]["review_count"] == 1
    assert by_type["Sound / Music"]["review_ratio"] == pytest.approx(1 / 3)
    assert by_type["Graphics / Visuals"]["positive_ratio"] == pytest.approx(1 / 2)
    assert by_type["Sound / Music"]["positive_ratio"] == pytest.approx(1.0)
    assert by_type["Graphics / Visuals"]["representative_reviews"] == [
        {"review_id": 1, "text": "Amazing graphics and excellent soundtrack"}
    ]


def _cluster_profile(rows):
    frame = pd.DataFrame([
        {"cluster_id": 0, "is_complaint": complaint, "issue_types": issues}
        for complaint, issues in rows
    ])
    clusters = [{"cluster_id": 0, "keywords": []}]
    annotate_cluster_types(clusters, frame)
    return clusters[0]


def test_cluster_profile_is_general_when_non_complaints_are_majority():
    cluster = _cluster_profile([
        (False, []), (False, []), (False, []), (True, ["Bugs / Crashes"]),
    ])
    assert cluster["label_kind"] == "general"
    assert cluster["dominant_issue_type"] is None
    assert cluster["representative_label"] == "General / Non-complaint"
    assert cluster["complaint_ratio"] == pytest.approx(0.25)


def test_cluster_profile_uses_dominant_specific_issue():
    cluster = _cluster_profile([
        (True, ["Bugs / Crashes"]), (True, ["Bugs / Crashes"]),
        (True, ["Bugs / Crashes"]), (True, ["Gameplay"]), (False, []),
    ])
    assert cluster["label_kind"] == "issue"
    assert cluster["dominant_issue_type"] == "Bugs / Crashes"
    assert cluster["representative_label"] == "Bugs / Crashes"


def test_cluster_profile_uses_other_only_when_other_is_dominant():
    cluster = _cluster_profile([
        (True, ["Other / Unclassified"]), (True, ["Other / Unclassified"]),
        (True, ["Other / Unclassified"]), (True, ["Gameplay"]), (False, []),
    ])
    assert cluster["label_kind"] == "other"
    assert cluster["dominant_issue_type"] == "Other / Unclassified"
    assert cluster["representative_label"] == "Other / Unclassified"


def test_cluster_profile_is_mixed_without_a_clear_issue_majority():
    cluster = _cluster_profile([
        (True, ["Bugs / Crashes"]), (True, ["Bugs / Crashes"]),
        (True, ["Gameplay"]), (True, ["Gameplay"]),
        (True, ["Other / Unclassified"]), (False, []),
    ])
    assert cluster["label_kind"] == "mixed"
    assert cluster["dominant_issue_type"] is None
    assert cluster["representative_label"] == "Mixed / No dominant issue"


def test_cluster_profile_is_mixed_when_top_issue_counts_are_tied():
    cluster = _cluster_profile([
        (True, ["Bugs / Crashes"]), (True, ["Bugs / Crashes"]),
        (True, ["Gameplay"]), (True, ["Gameplay"]), (False, []),
    ])

    assert cluster["label_kind"] == "mixed"
    assert cluster["dominant_issue_type"] is None
    assert cluster["representative_label"] == "Mixed / No dominant issue"


def test_official_cluster_label_does_not_replace_legacy_keyword_label():
    frame = pd.DataFrame([
        {"cluster_id": 0, "is_complaint": True, "issue_types": ["Bugs / Crashes"]},
        {"cluster_id": 0, "is_complaint": True, "issue_types": ["Bugs / Crashes"]},
        {"cluster_id": 0, "is_complaint": False, "issue_types": []},
    ])
    clusters = [{"cluster_id": 0, "keywords": ["gameplay", "combat"]}]

    annotate_cluster_types(clusters, frame)

    assert clusters[0]["issue_type"] == "Gameplay"
    assert clusters[0]["label_kind"] == "issue"
    assert clusters[0]["dominant_issue_type"] == "Bugs / Crashes"
    assert clusters[0]["representative_label"] == "Bugs / Crashes"


def test_cluster_profile_counts_multilabel_reviews_once_per_issue():
    cluster = _cluster_profile([
        (True, ["Bugs / Crashes", "Performance / Optimization"]),
        (True, ["Bugs / Crashes"]), (False, []),
    ])
    assert cluster["issue_review_counts"] == {
        "Bugs / Crashes": 2, "Performance / Optimization": 1,
    }
    assert cluster["issue_review_ratios"] == {
        "Bugs / Crashes": 1.0, "Performance / Optimization": 0.5,
    }
    assert sum(cluster["issue_review_ratios"].values()) > 1.0
    assert cluster["label_kind"] == "issue"


def test_priorities_range_and_order(reviews_df):
    frame = analyze_sentiment(reviews_df)
    priorities = calculate_priorities(add_issue_types(frame))
    scores = [p["priority_score"] for p in priorities]
    assert all(0 <= score <= 1 for score in scores)
    ranked_scores = [p["priority_score"] for p in priorities if p["priority_rank"] is not None]
    assert ranked_scores == sorted(ranked_scores, reverse=True)
    assert all("score_basis" in item for item in priorities)
    assert all("ranking_reason" in item for item in priorities)
    assert all(item["scoring_version"] == "2.0-smoothed-ratio-severity" for item in priorities)
    assert all(item["priority_score"] == pytest.approx(sum(
        item["score_basis"]["weighted_contributions"].values()
    )) for item in priorities)


def test_thin_evidence_issues_rank_after_well_supported_ones():
    rows = [("The game is unplayable, it crashes on launch. Awful, garbage, hate it.", False)]
    rows += [("Poor optimization and some lag in the city.", True)] * 3
    frame = pd.DataFrame([
        {"review_id": i, "review_text": text, "review_clean": text.lower(), "voted_up": voted}
        for i, (text, voted) in enumerate(rows, start=1)
    ])
    priorities = calculate_priorities(add_issue_types(analyze_sentiment(frame)), min_reviews=3)
    by_type = {item["issue_type"]: item for item in priorities}

    thin, solid = by_type["Bugs / Crashes"], by_type["Performance / Optimization"]
    assert thin["review_count"] == 1 and not thin["sufficient_evidence"]
    assert solid["review_count"] == 3 and solid["sufficient_evidence"]
    assert thin["legacy_priority_score"] > solid["legacy_priority_score"]
    assert priorities.index(solid) < priorities.index(thin)


def _priority_input(rows):
    return pd.DataFrame([
        {"review_id": index, "review_text": f"review {index}", "voted_up": voted,
         "sentiment_score": sentiment, "issue_types": issues}
        for index, (voted, sentiment, issues) in enumerate(rows, start=1)
    ])


def test_priority_evidence_boundary_keeps_two_unranked_and_three_ranked():
    frame = _priority_input(
        [(False, -0.8, ["UI / Usability"])] * 2
        + [(True, -0.2, ["Bugs / Crashes"])] * 3
    )
    by_type = {item["issue_type"]: item for item in calculate_priorities(frame, min_reviews=3)}

    assert by_type["UI / Usability"]["sufficient_evidence"] is False
    assert by_type["Bugs / Crashes"]["sufficient_evidence"] is True
    assert by_type["Bugs / Crashes"]["priority_rank"] == 1
    assert by_type["UI / Usability"]["priority_rank"] is None
    assert by_type["UI / Usability"]["legacy_rank"] is None


def test_smoothed_priority_corrects_synthetic_nine_vs_717_inversion():
    frame = _priority_input(
        [(False, -0.9, ["UI / Usability"])] * 9
        + [(False, -0.2, ["Bugs / Crashes"])] * 250
        + [(True, -0.2, ["Bugs / Crashes"])] * 467
        + [(True, 0.2, [])] * 274
    )
    priorities = calculate_priorities(frame)
    by_type = {item["issue_type"]: item for item in priorities}

    assert by_type["UI / Usability"]["score_basis"]["baseline_negative_review_ratio"] == pytest.approx(0.259)
    assert by_type["UI / Usability"]["score_basis"]["baseline_negative_sentiment_severity"] == pytest.approx(0.1515)
    assert by_type["UI / Usability"]["legacy_priority_score"] == pytest.approx(0.5736)
    assert by_type["UI / Usability"]["priority_score"] == pytest.approx(0.2654275862)
    assert by_type["Bugs / Crashes"]["legacy_priority_score"] == pytest.approx(0.4514025105)
    assert by_type["Bugs / Crashes"]["priority_score"] == pytest.approx(0.4502776119)
    assert by_type["UI / Usability"]["legacy_priority_score"] > by_type["Bugs / Crashes"]["legacy_priority_score"]
    assert by_type["Bugs / Crashes"]["priority_score"] > by_type["UI / Usability"]["priority_score"]
    assert by_type["Bugs / Crashes"]["priority_rank"] < by_type["UI / Usability"]["priority_rank"]


def test_small_all_negative_issue_keeps_raw_values_and_smooths_both_components():
    frame = _priority_input(
        [(False, -1.0, ["UI / Usability"])] * 3
        + [(True, 0.2, [])] * 97
    )
    item = calculate_priorities(frame)[0]
    basis = item["score_basis"]

    assert item["negative_ratio"] == 1.0
    assert item["negative_sentiment_severity"] == 1.0
    assert basis["negative_review_ratio"] == item["negative_ratio"]
    assert basis["negative_sentiment_severity"] == item["negative_sentiment_severity"]
    assert basis["adjusted_negative_review_ratio"] < item["negative_ratio"]
    assert basis["adjusted_negative_sentiment_severity"] < item["negative_sentiment_severity"]
    assert basis["baseline_negative_review_ratio"] == pytest.approx(0.03)


def test_large_issue_adjustments_converge_to_raw_values():
    frame = _priority_input(
        [(False, -0.6, ["Bugs / Crashes"])] * 5000
        + [(True, -0.2, ["Bugs / Crashes"])] * 5000
        + [(True, 0.0, [])] * 1000
    )
    item = calculate_priorities(frame)[0]
    basis = item["score_basis"]

    assert basis["adjusted_negative_review_ratio"] == pytest.approx(item["negative_ratio"], abs=0.001)
    assert basis["adjusted_negative_sentiment_severity"] == pytest.approx(item["negative_sentiment_severity"], abs=0.001)


@pytest.mark.parametrize("voted", [True, False])
def test_priority_baseline_handles_single_recommendation_class(voted):
    frame = _priority_input([(voted, -0.4, ["Gameplay"])] * 5)
    basis = calculate_priorities(frame)[0]["score_basis"]

    assert basis["baseline_negative_review_ratio"] == (0.0 if voted else 1.0)
    assert basis["adjusted_negative_review_ratio"] == (0.0 if voted else 1.0)


def test_priorities_are_empty_without_issue_labels():
    assert calculate_priorities(_priority_input([(True, 0.2, [])] * 5)) == []


def test_multilabel_review_contributes_once_to_each_priority():
    frame = _priority_input([
        (False, -0.5, ["Bugs / Crashes", "Performance / Optimization"]),
        (True, 0.1, ["Bugs / Crashes"]),
    ])
    by_type = {item["issue_type"]: item for item in calculate_priorities(frame, min_reviews=1)}

    assert by_type["Bugs / Crashes"]["review_count"] == 2
    assert by_type["Performance / Optimization"]["review_count"] == 1


def test_priority_ties_use_review_count_then_issue_name():
    frame = _priority_input([
        (False, -0.5, ["Gameplay"]),
        (False, -0.5, ["Bugs / Crashes"]),
    ])
    priorities = calculate_priorities(frame, min_reviews=1)

    assert [item["issue_type"] for item in priorities] == ["Bugs / Crashes", "Gameplay"]
    assert [item["priority_rank"] for item in priorities] == [1, 2]


def test_ranking_reason_uses_score_comparison_and_explains_exclusions():
    frame = _priority_input([
        (False, -0.8, ["Gameplay"]), (False, -0.8, ["Gameplay"]), (False, -0.8, ["Gameplay"]),
        (True, -0.2, ["Bugs / Crashes"]), (True, -0.2, ["Bugs / Crashes"]),
        (False, -0.5, ["Other / Unclassified"]), (False, -0.5, ["Other / Unclassified"]),
        (False, -0.5, ["Other / Unclassified"]),
    ])
    by_type = {item["issue_type"]: item for item in calculate_priorities(frame, min_reviews=3)}

    ranked = by_type["Gameplay"]["ranking_reason"]
    assert ranked["status"] == "ranked"
    assert ranked["rank"] == by_type["Gameplay"]["priority_rank"]
    assert ranked["weighted_contributions"] == by_type["Gameplay"]["score_basis"]["weighted_contributions"]
    assert "not the rank by itself" in ranked["summary"]
    assert by_type["Bugs / Crashes"]["ranking_reason"]["status"] == "excluded_insufficient_evidence"
    assert by_type["Bugs / Crashes"]["priority_rank"] is None
    assert by_type["Other / Unclassified"]["ranking_reason"]["status"] == "excluded_unclassified"
    assert by_type["Other / Unclassified"]["priority_rank"] is None


def test_new_issue_categories_flow_to_priorities_with_representative_reviews():
    frame = pd.DataFrame([
        {"review_id": 1, "review_text": "The story is poorly written", "review_clean": "the story is poorly written", "voted_up": False},
        {"review_id": 2, "review_text": "Character customization is limited", "review_clean": "character customization is limited", "voted_up": False},
        {"review_id": 3, "review_text": "The story is excellent", "review_clean": "the story is excellent", "voted_up": True},
    ])
    priorities = calculate_priorities(add_issue_types(analyze_sentiment(frame)))
    by_type = {item["issue_type"]: item for item in priorities}

    assert by_type["Story / Narrative"]["review_count"] == 1
    assert by_type["Customization"]["review_count"] == 1
    assert by_type["Story / Narrative"]["representative_reviews"][0]["review_id"] == 1
    assert by_type["Customization"]["representative_reviews"][0]["review_id"] == 2
    assert all(item["issue_type"] != "Other / Unclassified" for item in priorities)


def test_invalid_priority_weights():
    with pytest.raises(ValueError):
        PriorityWeights(0.5, 0.5, 0.5).validate()


def test_invalid_priority_prior_strength():
    with pytest.raises(ValueError, match="priority_prior_strength"):
        AnalysisConfig(priority_prior_strength=0)
    with pytest.raises(ValueError, match="prior_strength"):
        calculate_priorities(_priority_input([(False, -0.5, ["Gameplay"])]), prior_strength=0)


@pytest.mark.parametrize(("text", "expected"), [
    ("Crashes and too many cheaters and high ping", ["Bugs / Crashes", "Gameplay", "Performance / Optimization"]),
    ("The UI is confusing but matchmaking is unfair", ["UI / Usability", "Game Balance"]),
    ("No microtransactions and no paywall", []),
    ("No FPS drops and no stuttering", []),
    ("The crashes were never fixed", ["Bugs / Crashes"]),
    ("The crash hasn't been resolved", ["Bugs / Crashes"]),
    ("Low latency and great graphics", []),
    ("The latency issues were fixed", []),
    ("FPS drops and stuttering", ["Performance / Optimization"]),
    ("Glitchy textures", ["Bugs / Crashes"]),
    ("Abysmal anti-cheat", ["Gameplay"]),
    ("The game won't even start", ["Bugs / Crashes"]),
])
def test_issue_context_regressions(text, expected):
    assert classify_text(text) == expected
    assert detect_complaint(text) == bool(expected)


def test_cluster_keywords_are_present_in_the_cluster():
    texts = ["apple", "apple", "ocean", "ocean"]
    frame = pd.DataFrame({"review_clean": texts, "review_text": texts, "voted_up": True})
    config = AnalysisConfig()
    config.clustering.k = 2
    result = analyze_reviews(frame, config)
    assert sorted(c["keywords"] for c in result["clusters"]) == [["apple"], ["ocean"]]


def test_single_cluster_silhouette_sample_preserves_analysis():
    frame = pd.DataFrame({"review_clean": ["apple"] * 9 + ["ocean"]})
    vectors, _ = vectorize_reviews(frame)
    labels, _, score, warnings = cluster_reviews(vectors, ClusteringConfig(k=2, silhouette_sample_size=3))
    assert len(set(labels)) == 2
    assert score is None
    assert any("Silhouette score is unavailable" in warning for warning in warnings)


def test_auto_k_small_sample_does_not_mutate_config(reviews_df):
    config = AnalysisConfig()
    config.clustering.auto_k = True
    result = analyze_reviews(reviews_df.head(2), config)["clustering"]
    assert result["selected_k"] == 2
    assert result["candidates"] == []
    assert result["silhouette_score"] is None
    assert config.clustering.k == 5
