# Learnings

The questions in this evaluation are original, written for this project in the style of IFoA subject CP1. They are not IFoA questions. The project is not affiliated with or endorsed by the IFoA, and no IFoA exam material is included.

Everything here is a measured result from `results/eval_results.md`, `results/eval_results_original_marks.md` or `results/error_analysis.md`. Figures are on the 40-answer test split, against the corrected human marks unless stated. Square brackets are 95% bootstrap intervals.

## What was measured

- 8 original CP1-style questions (3 bookwork, 3 application, 2 calculation) with 100 marking points.
- 48 answers: 40 written by an AI model to a design (strong, middling, weak, and three kinds of trap), and 8 written by a human.
- One human marker gave a mark for every point of every answer, blind, on a local marking page: 600 point marks.
- 8 answers (one per question) were held out as calibration examples. The other 40 are the test split.
- Total model spend for the whole evaluation: $2.80.

## Results

### 1. The old system missed most of what candidates wrote

The embedding matcher from the earlier web app, on its own, awarded 4% of the points the human awarded, with 100% precision. Its MAE was 2.80 marks [2.23, 3.38] on questions worth 3 to 7 marks. With its LLM check on borderline matches it reached 1.20 [0.85, 1.52] and still under-marked by 1.18 marks per answer. The full rubric setup was 0.74 marks closer to the human than that [0.39, 1.08].

### 2. Most of the gain came from giving the model the marking scheme

A single prompt asking for a total, with no scheme, had MAE 1.01 [0.72, 1.31]. The same prompt with the scheme had 0.66 [0.45, 0.90]. The improvement from adding the scheme was 0.35 marks [0.04, 0.62], the only step between LLM setups whose interval excluded zero.

### 3. Rubric marking beat the holistic baseline by a margin that is not proven

Per-point rubric marking had MAE 0.46 [0.28, 0.66]. That is 0.20 marks better than the holistic baseline, with an interval of [-0.41, +0.00] on the difference. Against the first-round marks the difference was 0.10 [-0.28, +0.09]. What the rubric marker adds for certain is a mark and a quoted piece of evidence for every point, which a total cannot give. It agreed with the human on 85% of points [81, 89], with precision 82% and recall 92%.

### 4. The three upgrades did not improve accuracy

| Change | Change in MAE | Interval |
|---|---|---|
| One calibration example per question | 0.00 | [-0.11, +0.11] |
| Extra credit for valid points outside the scheme | -0.01 | [-0.12, +0.09] |
| Median of 3 runs | +0.01 | [-0.03, +0.05] |

The median of 3 runs cut run-to-run spread from 0.13 marks to 0.06, at three times the cost. Extra credit added 4.5 marks across 6 of the 40 answers. Answers written to contain valid points outside the scheme were over-marked by 0.83 marks on average against the first-round marks.

### 5. The marker is lenient

Bias was +0.26 marks per answer [+0.06, +0.46] for the full setup on Haiku. Against the first-round marks the marker gave more than the human on 54 points and less on 23. Eight of the 10 worst misses were over-marks. Four gave credit for a vague or partly made statement, including a trap answer of seven generic lines that the human marked zero and the marker gave 1.5. About half of all point disagreements involved a part mark on a point worth one mark or more.

### 6. Strong answers were easy and middling answers were not

Against the first-round marks, all 7 strong answers were marked exactly. Middling answers had MAE 0.77, vague trap answers 0.83.

### 7. The calculation error was mostly in the human marks

Against the first-round marks the full setup had MAE 0.45 on calculation answers. The error analysis found that the human had applied follow-through on some answers and not others: of 39 follow-through awards that the code had verified by recomputation, the human had given marks on 21.

The human re-marked the 10 calculation test answers blind, with no sight of the first round or of any marker output. 9 of 85 points changed, on 3 answers: 8 were raised and 1 lowered. 5 of the 9 moved towards the marker, 3 away and 1 stayed at the same distance. After the correction:

| Calculation answers, full setup on Haiku | First-round marks | Corrected marks |
|---|---|---|
| MAE | 0.45 [0.10, 1.00] | 0.15 [0.05, 0.30] |
| Bias | +0.35 | +0.05 |
| Within 1 mark | 90% | 100% |
| Verified follow-through awards the human also gave | 21 of 39 | 33 of 39 |

No follow-through claim by the model was rejected by the recomputation. Unverified follow-through awards were rare (9 across all runs) and the human gave marks on at most 1 of them.

The overall MAE moved from 0.54 to 0.46 because of this correction alone. The holistic baseline got slightly worse on the corrected marks (0.64 to 0.66), because it under-marks calculations.

### 8. Calculations are where structured marking showed a clear gain

On the 10 calculation test answers, against the corrected marks:

| Setup on Haiku | MAE on calculation answers | Bias |
|---|---|---|
| Old matcher + LLM check | 1.35 [0.80, 1.85] | -1.35 |
| Holistic prompt with scheme | 0.60 [0.20, 1.15] | -0.50 |
| Rubric marking, one run | 0.10 [0.00, 0.25] | 0.00 |
| Full setup | 0.15 [0.05, 0.30] | +0.05 |

Rubric marking was 0.50 marks closer than the holistic prompt [0.05, 1.05]. This is the only rubric-against-holistic comparison whose interval excludes zero. For the full setup the difference was 0.45 [0.00, 1.05]. The holistic prompt under-marks calculations (bias -0.50): it does not award later steps that follow correctly from an early slip.

Three cautions. There are 10 answers to 2 questions. The result holds only on the corrected marks: against the first-round marks the difference was 0.10 [-0.30, +0.45] in the rubric's favour. And the correction round, though blind, was prompted by this marker's output.

### 9. A larger model bought a small, unproven gain at 26 times the cost

The full setup through the Batches API:

| Model | MAE | Bias | Within 1 mark | Single-run spread | Cost per answer |
|---|---|---|---|---|---|
| claude-haiku-5-5 | 0.50 [0.34, 0.68] | +0.28 | 85% | 0.13 | $0.0014 |
| claude-sonnet-5-5 | 0.54 [0.35, 0.75] | +0.29 | 88% | 0.08 | $0.0149 |
| claude-opus-5-5 | 0.41 [0.26, 0.57] | +0.06 | 90% | 0.05 | $0.0368 |

Opus was 0.09 marks closer than Haiku [-0.23, +0.06] and 0.12 closer than Sonnet [-0.28, +0.01]. Neither interval excludes zero. Opus is the only model whose bias interval includes zero [-0.14, +0.26], and it had the lowest spread. Sonnet was no closer than Haiku (+0.04 [-0.09, +0.17]) at 10 times the cost. All three had MAE 0.25 on calculation answers.

Two Haiku runs of the same setup, one direct and one through the Batches API, gave MAE 0.46 and 0.50. That difference is run-to-run noise, and it is half the size of the Haiku to Opus gap.

### 10. Human-written answers

The 8 human-written answers had MAE 0.56 [0.19, 1.12] on Haiku against 0.48 [0.31, 0.67] for the 32 AI-generated ones. On Opus the figures were 0.62 and 0.36. The intervals overlap heavily, so this evaluation cannot say whether the marker is worse on human-written answers. Point agreement was lower on them on every model (73% to 76% against 87% to 90%).

## What the evaluation cannot say

- **How good the human marks are.** There is one marker and no second round, so the human's own repeatability is unknown. The correction round changed 9 of 85 calculation points, which suggests it is not negligible.
- **Anything about real exam scripts.** 40 of the 48 answers were written by an AI model, and the questions were written for this project.
- **Anything about real IFoA questions, or about subjects other than CP1-style actuarial practice.**
- **Whether small differences are real.** With 40 answers, no difference smaller than about 0.2 marks can be told from noise. Answers to the same question are not independent, so the intervals are, if anything, too narrow.
- **Whether the setup would hold up on new data.** The setup for the model comparison was chosen on the test split. The setups differed too little for that choice to matter, but there is no untouched data left.

## Roadmap

1. Human ceiling: a second blind marking round, so the remaining error can be split between the marker and the human.
2. More calculation questions and answers, to narrow the calculation intervals.
3. Additional IFoA-style subjects, including calculation-heavy ones such as financial derivatives.
4. More human-written answers.
5. Tackling the leniency bias.
6. Evaluation on real exam answers, reported as aggregate results only.

The detailed ideas are in `docs/PHASE4_IDEAS.md`. None has been acted on: the prompt and the marking schemes were frozen for the evaluation.
