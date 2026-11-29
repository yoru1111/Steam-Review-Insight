# Priority Smoothing Experiment

## Problem and candidates

The original priority formula used raw issue-local negative-review ratio and raw VADER negative
severity. A small issue could therefore receive nearly the full 0.3 contribution from each component
and outrank an issue supported by hundreds of reviews. The evidence threshold kept fewer than three
reviews out of the ranked section, but it did not stabilize ranked issues with small counts.

The experiment retained the 0.4 frequency, 0.3 negative-ratio, and 0.3 negative-severity weights and
compared three methods:

1. the original raw score;
2. smoothing only the negative-review ratio;
3. smoothing both the negative-review ratio and VADER negative severity.

For either smoothed component `x`, the candidate formula was:

```text
adjusted_x = (n * raw_x + m * sample_baseline_x) / (n + m)
```

Negative severity retained its existing definition, `mean(max(0, -VADER compound))`. Baselines were
calculated over the complete analyzed sample. Candidate strengths were m=5, 10, 20, 30, 50, and 100.

## Measured data

The local, processed review snapshots were measured on 2026-11-29 with the classifier and VADER code
at commit `a00bfb0`. They are local experiment artifacts rather than versioned benchmark inputs.

| App/data set | Reviews | Sampling classification | Sample negative ratio | Sample negative severity |
| --- | ---: | --- | ---: | ---: |
| Cyberpunk 2077 Recent | 9,956 | recent | 0.0540 | 0.0530 |
| Cyberpunk 2077 Balanced | 9,963 | balanced | 0.5003 | 0.1565 |
| App 10 | 6,660 | recent | 0.2520 | 0.0755 |
| ELDEN RING | 997 | recent | 0.0682 | 0.0755 |
| App 367520 | 993 | recent | 0.0504 | 0.0537 |
| App 730 | 999 | balanced | 0.5005 | 0.2095 |
| App 1340140 | 65 | recent | 0.0769 | 0.0393 |

The repository does not contain a saved UI-9 versus Bugs-717 result. The closest preserved real result
is Cyberpunk Recent: UI/Usability had 12 reviews and ranked first at 0.3121, while Bugs/Crashes had 704
reviews and ranked seventh at 0.1685. The requested 9-versus-717 case was therefore tested separately
as synthetic data and is not presented as an observed game result.

## Candidate and sensitivity results

On the real Cyberpunk Recent snapshot, m=20 produced:

| Method | UI/Usability, n=12 | Bugs/Crashes, n=704 | Ordering |
| --- | ---: | ---: | --- |
| Raw | 0.3121 | 0.1685 | UI above Bugs |
| Negative ratio only | 0.2285 | 0.1663 | UI above Bugs |
| Ratio and severity | 0.1374 | 0.1655 | Bugs above UI |

The ratio-only method did not correct this ordering even at m=100 (UI 0.1927, Bugs 0.1585), because
the small issue's raw negative severity remained unadjusted. Smoothing both components gave the
following sensitivity results on the same snapshot:

| m | UI/Usability | Bugs/Crashes |
| ---: | ---: | ---: |
| 5 | 0.2299 | 0.1677 |
| 10 | 0.1851 | 0.1670 |
| 20 | 0.1374 | 0.1655 |
| 30 | 0.1125 | 0.1641 |
| 50 | 0.0867 | 0.1613 |
| 100 | 0.0626 | 0.1551 |

The balanced Cyberpunk snapshot also changed from UI 0.4147 versus Bugs 0.4145 to UI 0.3653 versus
Bugs 0.4129 at m=20. This uses the balanced sample baseline of 0.5003 and does not estimate the Steam
population ratio. For App 10 at m=20, UI was 0.1568 and Bugs was 0.2482. Across the measured snapshots,
small extreme categories moved substantially while large
categories moved little: Cyberpunk Recent Bugs (n=704) changed by 0.0030, and Cyberpunk Balanced Bugs
(n=1,806) changed by 0.0016.

The explicit, internally consistent synthetic 1,000-review scenario used UI n=9 with 100% negative
ratio and severity 0.90, Bugs n=717 with 250 negative reviews and severity 0.20, and 274 unlabeled
recommended reviews. Its baselines calculated from those same 1,000 rows are 0.2590 for the negative
ratio and 0.1515 for negative severity. At m=20, the raw scores are UI 0.573600 and Bugs 0.451403;
smoothing both components produces UI 0.265428 and Bugs 0.450278. The prior 0.20/0.10 baseline
description was not mathematically compatible with 250 negative reviews inside the 717-review Bugs
subset and has been removed. This correction affects only the synthetic example, not any real snapshot,
the formula, or the m=20 decision.

The main actionable rank changes at m=20 were:

| Data set | Highest actionable raw score | Highest actionable adjusted score | Notable effect |
| --- | --- | --- | --- |
| Cyberpunk Recent | UI/Usability, n=12 | Gameplay, n=155 | Bugs moved from seventh to second; UI moved to third |
| Cyberpunk Balanced | Gameplay, n=915 | Gameplay, n=915 | Bugs moved above UI and Story |
| App 10 Recent | UI/Usability, n=8 | Gameplay, n=72 | Bugs moved above UI; n=2 Developer Support was already evidence-excluded |
| ELDEN RING Recent | Monetization, n=8 | Gameplay, n=18 | Monetization moved below Gameplay |
| App 367520 Recent | Gameplay, n=9 | Gameplay, n=9 | Top actionable issue did not change |
| App 730 Balanced | Gameplay, n=46 | Gameplay, n=46 | Bugs moved above n=6 Game Balance |
| App 1340140 Recent | Gameplay, n=4 | Gameplay, n=4 | Gameplay/Performance tie and top ordering did not change |

The largest downward movements affected rare, extreme categories: Cyberpunk Recent UI (n=12), App 10
UI (n=8), ELDEN RING Monetization (n=8), and App 730 Game Balance (n=6). Some may represent genuinely
severe but rare complaints, so the lower score is a known tradeoff rather than proof that they are
unimportant. Evidence-excluded one- or two-review categories also fell sharply, but they were not
ranked under the pre-existing minimum-evidence policy. These observations are why m=20 is described as
a conservative project default selected from the tested grid, not a statistically optimal value.

## Decision and limitations

Version `2.0-smoothed-ratio-severity` adopts method 3 with configurable m=20. It was the smallest
tested strength that corrected the preserved real Cyberpunk Recent inversion while changing the
704-review issue by only 0.0030. The original weights remain unchanged because this experiment did not
provide evidence for new weights.

This is empirical-Bayes-style shrinkage, not a confidence interval or proof of business impact. It can
pull a genuinely rare but severe issue towards the sample baseline. Baselines depend on sampling mode,
language, time, and game. Balanced baselines are analysis-design statistics, not population statistics.
The seven local snapshots are useful regression evidence but not an independent representative game
benchmark; future validation should add versioned, diverse fixtures and product-owner review of rank
changes.
