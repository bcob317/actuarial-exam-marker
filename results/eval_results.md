# Evaluation results

The human marks used here include the correction round: the calculation test answers were re-marked with follow-through applied consistently. The same tables against the first-round marks are in `eval_results_original_marks.md`. Both sets of marks are kept in `data/public/marks/`.

How to read these tables

- Every figure is on the test split only. Square brackets are 95% bootstrap intervals from resampling answers. With this few answers the intervals are wide, and a difference between two rows means little unless the interval on the difference excludes zero.
- MAE is the mean absolute difference from the human mark, in marks. Bias is the mean signed difference: positive means the marker gave more than the human.
- Within 1 is the share of answers within one mark of the human mark. Spearman is the rank correlation of the totals.
- Point precision is the share of points the marker awarded that the human also awarded. Point recall is the share of points the human awarded that the marker also awarded. Point agreement is the share of points given exactly the same mark. The holistic prompt gives only a total, so it has no point metrics.
- Run spread is the mean standard deviation of an answer's total across repeated runs. For a single-run setup it is over three independent runs; for the median of three it is over three independent medians.
- Answers are resampled individually, although answers to the same question are not independent, so the intervals are if anything too narrow.

## Original and corrected marks side by side

### All test answers

| Setup | n | MAE, original | MAE, corrected | Bias, original | Bias, corrected | Within 1, original | Within 1, corrected |
|---|---|---|---|---|---|---|---|
| Old matcher: embeddings only | 40 | 2.73 [2.16, 3.29] | 2.80 [2.23, 3.38] | -2.73 [-3.29, -2.16] | -2.80 [-3.38, -2.23] | 28% [15, 42] | 28% [15, 42] |
| Old matcher: embeddings + LLM check | 40 | 1.18 [0.84, 1.49] | 1.20 [0.85, 1.52] | -1.10 [-1.44, -0.72] | -1.18 [-1.51, -0.80] | 48% [32, 65] | 48% [32, 65] |
| Holistic prompt, no scheme | 40 | 1.01 [0.72, 1.31] | 1.01 [0.72, 1.31] | +0.34 [-0.09, +0.76] | +0.26 [-0.16, +0.69] | 65% [50, 80] | 62% [48, 78] |
| Holistic prompt with scheme (baseline) | 40 | 0.64 [0.44, 0.86] | 0.66 [0.45, 0.90] | +0.44 [+0.19, +0.70] | +0.36 [+0.06, +0.64] | 80% [68, 92] | 78% [65, 90] |
| Rubric marking | 40 | 0.54 [0.34, 0.78] | 0.46 [0.28, 0.66] | +0.36 [+0.12, +0.62] | +0.29 [+0.07, +0.53] | 85% [72, 95] | 88% [78, 98] |
| + calibration example | 40 | 0.54 [0.35, 0.75] | 0.46 [0.30, 0.64] | +0.31 [+0.09, +0.55] | +0.24 [+0.03, +0.45] | 88% [75, 98] | 90% [80, 98] |
| + extra credit | 40 | 0.53 [0.35, 0.72] | 0.45 [0.30, 0.61] | +0.35 [+0.12, +0.57] | +0.28 [+0.09, +0.46] | 85% [75, 95] | 88% [78, 98] |
| + median of 3 runs | 40 | 0.54 [0.36, 0.74] | 0.46 [0.30, 0.62] | +0.34 [+0.11, +0.56] | +0.26 [+0.06, +0.46] | 82% [70, 92] | 85% [72, 95] |
| claude-haiku-5-5 (batch, full setup) | 40 | 0.57 [0.39, 0.78] | 0.50 [0.34, 0.68] | +0.35 [+0.11, +0.59] | +0.28 [+0.05, +0.47] | 82% [70, 92] | 85% [72, 95] |
| claude-sonnet-5-5 (batch, full setup) | 40 | 0.64 [0.42, 0.88] | 0.54 [0.35, 0.75] | +0.36 [+0.10, +0.64] | +0.29 [+0.05, +0.54] | 85% [72, 95] | 88% [78, 98] |
| claude-opus-5-5 (batch, full setup) | 40 | 0.49 [0.31, 0.69] | 0.41 [0.26, 0.57] | +0.14 [-0.07, +0.38] | +0.06 [-0.14, +0.26] | 88% [78, 98] | 90% [80, 98] |

### Calculation answers only

| Setup | n | MAE, original | MAE, corrected | Bias, original | Bias, corrected | Within 1, original | Within 1, corrected |
|---|---|---|---|---|---|---|---|
| Old matcher: embeddings only | 10 | 3.55 [2.65, 4.25] | 3.85 [2.95, 4.50] | -3.55 [-4.25, -2.65] | -3.85 [-4.50, -2.95] | 10% [0, 30] | 10% [0, 30] |
| Old matcher: embeddings + LLM check | 10 | 1.25 [0.75, 1.70] | 1.35 [0.80, 1.85] | -1.05 [-1.65, -0.40] | -1.35 [-1.85, -0.80] | 40% [10, 70] | 40% [10, 70] |
| Holistic prompt, no scheme | 10 | 0.60 [0.25, 1.00] | 0.60 [0.25, 1.05] | -0.20 [-0.75, +0.25] | -0.50 [-0.95, -0.05] | 90% [70, 100] | 80% [50, 100] |
| Holistic prompt with scheme (baseline) | 10 | 0.50 [0.20, 0.85] | 0.60 [0.20, 1.15] | -0.20 [-0.60, +0.20] | -0.50 [-1.05, -0.05] | 90% [70, 100] | 80% [50, 100] |
| Rubric marking | 10 | 0.40 [0.00, 0.95] | 0.10 [0.00, 0.25] | +0.30 [-0.10, +0.85] | +0.00 [-0.15, +0.15] | 90% [70, 100] | 100% [100, 100] |
| + calibration example | 10 | 0.50 [0.10, 1.05] | 0.20 [0.05, 0.45] | +0.40 [-0.05, +1.00] | +0.10 [-0.10, +0.35] | 90% [70, 100] | 100% [100, 100] |
| + extra credit | 10 | 0.50 [0.10, 1.05] | 0.20 [0.05, 0.45] | +0.40 [-0.05, +1.00] | +0.10 [-0.10, +0.35] | 90% [70, 100] | 100% [100, 100] |
| + median of 3 runs | 10 | 0.45 [0.10, 1.00] | 0.15 [0.05, 0.30] | +0.35 [-0.05, +0.90] | +0.05 [-0.10, +0.20] | 90% [70, 100] | 100% [100, 100] |
| claude-haiku-5-5 (batch, full setup) | 10 | 0.55 [0.15, 1.05] | 0.25 [0.05, 0.45] | +0.25 [-0.25, +0.85] | -0.05 [-0.35, +0.20] | 90% [70, 100] | 100% [100, 100] |
| claude-sonnet-5-5 (batch, full setup) | 10 | 0.65 [0.25, 1.15] | 0.25 [0.05, 0.45] | +0.05 [-0.50, +0.70] | -0.25 [-0.45, -0.05] | 90% [70, 100] | 100% [100, 100] |
| claude-opus-5-5 (batch, full setup) | 10 | 0.55 [0.15, 1.05] | 0.25 [0.05, 0.45] | +0.15 [-0.35, +0.80] | -0.15 [-0.40, +0.05] | 90% [70, 100] | 100% [100, 100] |

### What the correction round changed

10 answers were re-marked, covering 85 marking points. 9 points changed on 3 answers: 8 were raised and 1 lowered. The capped totals of these answers went from 36.5 to 39.5 marks in all.

The re-marking was done without sight of the first round or of any marker output. For each changed point, the table says whether the new mark is closer to or further from what each marker gave.

| Marker | Changed points | Moved towards the marker | Moved away | Same distance |
|---|---|---|---|---|
| Rubric marking (claude-haiku-5-5) | 9 | 5 | 3 | 1 |
| + median of 3 runs (claude-haiku-5-5) | 9 | 5 | 3 | 1 |
| Full setup, batch (claude-haiku-5-5) | 9 | 5 | 3 | 1 |
| Full setup, batch (claude-sonnet-5-5) | 9 | 5 | 3 | 1 |
| Full setup, batch (claude-opus-5-5) | 9 | 5 | 3 | 1 |

## Setup comparison on claude-haiku-5-5

40 test answers, effort medium, prompt `rubric-v3`, baseline prompt `holistic-v1`. Ground truth: marker `ben`. Old matcher: ran with thresholds 0.82 and 0.52.

Each row from "Rubric marking" down adds one change to the row above it.

| Setup | n | MAE | Bias | Within 1 | Spearman | Point precision | Point recall | Point agreement | Run spread |
|---|---|---|---|---|---|---|---|---|---|
| Old matcher: embeddings only | 40 | 2.80 [2.23, 3.38] | -2.80 [-3.38, -2.23] | 28% [15, 42] | 0.47 [0.25, 0.64] | 100% [100, 100] | 4% [1, 7] | 61% [51, 70] | n/a |
| Old matcher: embeddings + LLM check | 40 | 1.20 [0.85, 1.52] | -1.18 [-1.51, -0.80] | 48% [32, 65] | 0.86 [0.76, 0.92] | 93% [87, 97] | 50% [39, 61] | 77% [72, 82] | n/a |
| Holistic prompt, no scheme | 40 | 1.01 [0.72, 1.31] | +0.26 [-0.16, +0.69] | 62% [48, 78] | 0.72 [0.46, 0.89] | n/a | n/a | n/a | 0.11 |
| Holistic prompt with scheme (baseline) | 40 | 0.66 [0.45, 0.90] | +0.36 [+0.06, +0.64] | 78% [65, 90] | 0.86 [0.71, 0.94] | n/a | n/a | n/a | 0.14 |
| Rubric marking | 40 | 0.46 [0.28, 0.66] | +0.29 [+0.07, +0.53] | 88% [78, 98] | 0.91 [0.81, 0.96] | 82% [73, 89] | 92% [86, 96] | 85% [81, 89] | 0.08 |
| + calibration example | 40 | 0.46 [0.30, 0.64] | +0.24 [+0.03, +0.45] | 90% [80, 98] | 0.91 [0.80, 0.97] | 83% [76, 89] | 92% [87, 96] | 86% [82, 89] | 0.12 |
| + extra credit | 40 | 0.45 [0.30, 0.61] | +0.28 [+0.09, +0.46] | 88% [78, 98] | 0.94 [0.87, 0.98] | 84% [77, 90] | 92% [86, 96] | 86% [82, 89] | 0.13 |
| + median of 3 runs | 40 | 0.46 [0.30, 0.62] | +0.26 [+0.06, +0.46] | 85% [72, 95] | 0.93 [0.85, 0.98] | 84% [77, 90] | 91% [85, 96] | 85% [81, 89] | 0.06 |

### Change in MAE from the row above

Paired on the same answers. Negative is an improvement.

| Setup | Compared with | Change in MAE | 95% interval |
|---|---|---|---|
| Holistic prompt with scheme (baseline) | Holistic prompt, no scheme | -0.35 | [-0.62, -0.04] |
| Rubric marking | Holistic prompt with scheme (baseline) | -0.20 | [-0.41, +0.00] |
| + calibration example | Rubric marking | +0.00 | [-0.11, +0.11] |
| + extra credit | + calibration example | -0.01 | [-0.12, +0.09] |
| + median of 3 runs | + extra credit | +0.01 | [-0.03, +0.05] |
| + median of 3 runs | Holistic prompt with scheme (baseline) | -0.20 | [-0.41, +0.00] |
| + median of 3 runs | Old matcher: embeddings + LLM check | -0.74 | [-1.08, -0.39] |

### Calculation answers: change in MAE

The same paired comparison on the calculation answers only. Negative is an improvement.

| Setup | Compared with | Change in MAE | 95% interval |
|---|---|---|---|
| Rubric marking | Holistic prompt with scheme (baseline) | -0.50 | [-1.05, -0.05] |
| + median of 3 runs | Holistic prompt with scheme (baseline) | -0.45 | [-1.05, +0.00] |
| Rubric marking | Old matcher: embeddings + LLM check | -1.25 | [-1.75, -0.75] |
| + median of 3 runs | Old matcher: embeddings + LLM check | -1.20 | [-1.75, -0.60] |

### By question type

| Setup and group | n | MAE | Bias | Within 1 | Spearman | Point precision | Point recall | Point agreement | Run spread |
|---|---|---|---|---|---|---|---|---|---|
| Old matcher: embeddings only: bookwork | 15 | 2.03 [1.37, 2.70] | -2.03 [-2.70, -1.37] | 33% [13, 60] | 0.57 [0.38, 0.83] | 100% [100, 100] | 6% [0, 13] | 65% [52, 77] | n/a |
| Old matcher: embeddings only: application | 15 | 2.87 [1.80, 3.90] | -2.87 [-3.90, -1.80] | 33% [13, 60] | 0.59 [0.44, 0.78] | 100% [100, 100] | 4% [0, 9] | 71% [57, 83] | n/a |
| Old matcher: embeddings only: calculation | 10 | 3.85 [2.95, 4.50] | -3.85 [-4.50, -2.95] | 10% [0, 30] | 0.36 [0.22, 0.72] | 100% [100, 100] | 2% [0, 4] | 25% [15, 39] | n/a |
| Old matcher: embeddings + LLM check: bookwork | 15 | 1.00 [0.50, 1.53] | -1.00 [-1.53, -0.50] | 53% [27, 80] | 0.73 [0.32, 0.91] | 96% [82, 100] | 44% [22, 61] | 76% [67, 85] | n/a |
| Old matcher: embeddings + LLM check: application | 15 | 1.30 [0.67, 1.93] | -1.23 [-1.90, -0.57] | 47% [20, 73] | 0.91 [0.71, 0.98] | 86% [68, 96] | 50% [24, 69] | 82% [75, 88] | n/a |
| Old matcher: embeddings + LLM check: calculation | 10 | 1.35 [0.80, 1.85] | -1.35 [-1.85, -0.80] | 40% [10, 70] | 0.71 [-0.01, 0.97] | 97% [92, 100] | 57% [48, 66] | 66% [58, 76] | n/a |
| Holistic prompt, no scheme: bookwork | 15 | 1.10 [0.57, 1.73] | +1.03 [+0.47, +1.70] | 60% [33, 87] | 0.60 [0.00, 0.96] | n/a | n/a | n/a | 0.10 |
| Holistic prompt, no scheme: application | 15 | 1.20 [0.77, 1.70] | +0.00 [-0.73, +0.80] | 53% [27, 80] | 0.84 [0.53, 0.97] | n/a | n/a | n/a | 0.13 |
| Holistic prompt, no scheme: calculation | 10 | 0.60 [0.25, 1.05] | -0.50 [-0.95, -0.05] | 80% [50, 100] | 0.82 [0.30, 1.00] | n/a | n/a | n/a | 0.09 |
| Holistic prompt with scheme (baseline): bookwork | 15 | 0.70 [0.33, 1.10] | +0.70 [+0.33, +1.10] | 73% [47, 93] | 0.87 [0.64, 0.96] | n/a | n/a | n/a | 0.09 |
| Holistic prompt with scheme (baseline): application | 15 | 0.67 [0.30, 1.07] | +0.60 [+0.20, +1.03] | 80% [60, 100] | 0.96 [0.83, 0.99] | n/a | n/a | n/a | 0.15 |
| Holistic prompt with scheme (baseline): calculation | 10 | 0.60 [0.20, 1.15] | -0.50 [-1.05, -0.05] | 80% [50, 100] | 0.58 [-0.14, 1.00] | n/a | n/a | n/a | 0.21 |
| Rubric marking: bookwork | 15 | 0.50 [0.20, 0.87] | +0.37 [+0.00, +0.77] | 87% [67, 100] | 0.88 [0.67, 0.99] | 78% [59, 91] | 90% [77, 98] | 82% [76, 88] | 0.09 |
| Rubric marking: application | 15 | 0.67 [0.33, 1.03] | +0.40 [-0.03, +0.83] | 80% [60, 100] | 0.92 [0.68, 0.98] | 75% [58, 87] | 88% [74, 96] | 84% [78, 90] | 0.12 |
| Rubric marking: calculation | 10 | 0.10 [0.00, 0.25] | +0.00 [-0.15, +0.15] | 100% [100, 100] | 0.96 [0.79, 1.00] | 95% [92, 100] | 97% [92, 100] | 92% [86, 98] | 0.00 |
| + calibration example: bookwork | 15 | 0.43 [0.20, 0.70] | +0.37 [+0.10, +0.67] | 87% [67, 100] | 0.94 [0.79, 0.99] | 80% [64, 92] | 92% [81, 99] | 82% [76, 89] | 0.13 |
| + calibration example: application | 15 | 0.67 [0.37, 1.00] | +0.20 [-0.27, +0.63] | 87% [67, 100] | 0.92 [0.69, 0.98] | 77% [61, 88] | 88% [74, 97] | 86% [80, 91] | 0.13 |
| + calibration example: calculation | 10 | 0.20 [0.05, 0.45] | +0.10 [-0.10, +0.35] | 100% [100, 100] | 0.96 [0.79, 1.00] | 94% [89, 98] | 97% [92, 100] | 92% [86, 97] | 0.09 |
| + extra credit: bookwork | 15 | 0.53 [0.27, 0.80] | +0.40 [+0.07, +0.73] | 87% [67, 100] | 0.94 [0.78, 0.99] | 79% [61, 91] | 90% [77, 98] | 82% [75, 88] | 0.12 |
| + extra credit: application | 15 | 0.53 [0.27, 0.83] | +0.27 [-0.10, +0.63] | 80% [60, 100] | 0.96 [0.80, 0.99] | 81% [68, 90] | 89% [75, 97] | 87% [81, 92] | 0.15 |
| + extra credit: calculation | 10 | 0.20 [0.05, 0.45] | +0.10 [-0.10, +0.35] | 100% [100, 100] | 0.96 [0.79, 1.00] | 94% [89, 98] | 97% [92, 100] | 91% [85, 96] | 0.11 |
| + median of 3 runs: bookwork | 15 | 0.60 [0.30, 0.90] | +0.47 [+0.13, +0.80] | 80% [60, 100] | 0.91 [0.71, 0.98] | 78% [60, 91] | 90% [77, 98] | 80% [73, 87] | 0.04 |
| + median of 3 runs: application | 15 | 0.53 [0.27, 0.83] | +0.20 [-0.17, +0.57] | 80% [60, 100] | 0.95 [0.80, 0.99] | 82% [69, 91] | 88% [73, 96] | 87% [81, 92] | 0.09 |
| + median of 3 runs: calculation | 10 | 0.15 [0.05, 0.30] | +0.05 [-0.10, +0.20] | 100% [100, 100] | 0.96 [0.79, 1.00] | 94% [88, 98] | 95% [89, 99] | 89% [82, 96] | 0.05 |

### By answer source

| Setup and group | n | MAE | Bias | Within 1 | Spearman | Point precision | Point recall | Point agreement | Run spread |
|---|---|---|---|---|---|---|---|---|---|
| Old matcher: embeddings only: ai_generated | 32 | 2.47 [1.83, 3.11] | -2.47 [-3.11, -1.83] | 34% [19, 50] | 0.55 [0.30, 0.72] | 100% [100, 100] | 5% [1, 9] | 64% [52, 75] | n/a |
| Old matcher: embeddings only: human | 8 | 4.12 [3.50, 4.75] | -4.12 [-4.75, -3.50] | 0% [0, 0] | n/a | n/a | 0% [0, 0] | 48% [33, 58] | n/a |
| Old matcher: embeddings + LLM check: ai_generated | 32 | 0.97 [0.64, 1.33] | -0.94 [-1.30, -0.59] | 56% [41, 72] | 0.86 [0.72, 0.93] | 93% [86, 98] | 55% [41, 66] | 80% [75, 85] | n/a |
| Old matcher: embeddings + LLM check: human | 8 | 2.12 [1.62, 2.69] | -2.12 [-2.69, -1.62] | 12% [0, 38] | 0.77 [0.29, 0.98] | 90% [78, 100] | 37% [21, 50] | 65% [55, 73] | n/a |
| Holistic prompt, no scheme: ai_generated | 32 | 1.16 [0.81, 1.53] | +0.34 [-0.16, +0.91] | 56% [38, 72] | 0.69 [0.36, 0.90] | n/a | n/a | n/a | 0.11 |
| Holistic prompt, no scheme: human | 8 | 0.44 [0.12, 0.81] | -0.06 [-0.44, +0.44] | 88% [62, 100] | 0.63 [-0.19, 0.99] | n/a | n/a | n/a | 0.12 |
| Holistic prompt with scheme (baseline): ai_generated | 32 | 0.70 [0.45, 0.98] | +0.33 [-0.02, +0.69] | 78% [62, 91] | 0.86 [0.71, 0.94] | n/a | n/a | n/a | 0.17 |
| Holistic prompt with scheme (baseline): human | 8 | 0.50 [0.12, 1.00] | +0.50 [+0.12, +1.00] | 75% [38, 100] | 0.70 [-0.05, 1.00] | n/a | n/a | n/a | 0.03 |
| Rubric marking: ai_generated | 32 | 0.45 [0.25, 0.67] | +0.23 [+0.00, +0.48] | 88% [75, 97] | 0.91 [0.82, 0.97] | 83% [71, 91] | 92% [84, 97] | 88% [84, 91] | 0.09 |
| Rubric marking: human | 8 | 0.50 [0.06, 1.12] | +0.50 [+0.06, +1.12] | 88% [62, 100] | 0.75 [0.10, 1.00] | 80% [66, 93] | 90% [81, 100] | 74% [67, 85] | 0.06 |
| + calibration example: ai_generated | 32 | 0.47 [0.30, 0.66] | +0.19 [-0.05, +0.42] | 91% [81, 100] | 0.92 [0.82, 0.97] | 84% [74, 91] | 92% [84, 97] | 88% [85, 91] | 0.13 |
| + calibration example: human | 8 | 0.44 [0.06, 0.94] | +0.44 [+0.06, +0.94] | 88% [62, 100] | 0.75 [0.10, 1.00] | 81% [69, 93] | 92% [82, 100] | 76% [67, 87] | 0.06 |
| + extra credit: ai_generated | 32 | 0.44 [0.28, 0.61] | +0.22 [+0.00, +0.44] | 91% [81, 100] | 0.95 [0.88, 0.98] | 85% [75, 92] | 91% [83, 97] | 88% [84, 92] | 0.14 |
| + extra credit: human | 8 | 0.50 [0.12, 1.00] | +0.50 [+0.12, +1.00] | 75% [38, 100] | 0.79 [0.20, 1.00] | 83% [72, 93] | 94% [85, 100] | 77% [68, 87] | 0.09 |
| + median of 3 runs: ai_generated | 32 | 0.44 [0.28, 0.61] | +0.19 [-0.03, +0.41] | 91% [81, 100] | 0.95 [0.88, 0.98] | 85% [75, 92] | 90% [81, 96] | 87% [84, 91] | 0.05 |
| + median of 3 runs: human | 8 | 0.56 [0.19, 1.12] | +0.56 [+0.19, +1.12] | 62% [25, 88] | 0.70 [-0.05, 1.00] | 82% [68, 93] | 94% [85, 100] | 76% [66, 87] | 0.09 |

### Cost and failures

| Setup | Model calls | Input tokens | Output tokens | Cost | Per answer | Per 100 marks of questions | Failed answers |
|---|---|---|---|---|---|---|---|
| Old matcher: embeddings only | 0 | 0 | 0 | $0.0000 | $0.00000 | $0.0000 | 0 |
| Old matcher: embeddings + LLM check | 257 | 90,128 | 48,630 | $0.0333 | $0.00083 | $0.0171 | 0 |
| Holistic prompt, no scheme | 40 | 27,615 | 18,917 | $0.0122 | $0.00031 | $0.0063 | 0 |
| Holistic prompt with scheme (baseline) | 40 | 54,320 | 24,389 | $0.0176 | $0.00044 | $0.0090 | 0 |
| Rubric marking | 40 | 102,200 | 65,655 | $0.0384 | $0.00096 | $0.0197 | 0 |
| + calibration example | 40 | 120,440 | 63,555 | $0.0383 | $0.00096 | $0.0196 | 0 |
| + extra credit | 40 | 139,720 | 69,109 | $0.0413 | $0.00103 | $0.0212 | 0 |
| + median of 3 runs | 121 | 422,112 | 210,907 | $0.1164 | $0.00291 | $0.0597 | 0 |

Cost is for the runs that produce the scored mark (one run, or three for the median), at list prices. The embedding model in the old matcher runs locally and is not costed.

### Follow-through awards

Counted over every single run of the calculation answers. A verified award was recomputed in code from the candidate's own figures. An unverified award could not be recomputed and rests on the model's judgement. A rejected claim is one the model made that the recomputation refused, so no marks were given.

| Setup | Runs of calculation answers | Kind | Count | Human also gave the point marks | Human gave the same mark |
|---|---|---|---|---|---|
| Rubric marking | 30 | verified | 39 | 33 of 39 | 33 of 39 |
| Rubric marking | 30 | unverified | 1 | 0 of 1 | 0 of 1 |
| Rubric marking | 30 | rejected | 0 | none | none |
| + calibration example | 30 | verified | 39 | 33 of 39 | 33 of 39 |
| + calibration example | 30 | unverified | 2 | 1 of 2 | 0 of 2 |
| + calibration example | 30 | rejected | 0 | none | none |
| + extra credit | 90 | verified | 118 | 99 of 118 | 99 of 118 |
| + extra credit | 90 | unverified | 6 | 0 of 6 | 0 of 6 |
| + extra credit | 90 | rejected | 0 | none | none |

## Model comparison: median of 3 runs setup, through the Batches API

The full `median3` setup on each model, 40 test answers, batch prices.

| Model | n | MAE | Bias | Within 1 | Spearman | Point precision | Point recall | Point agreement | Run spread |
|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 40 | 0.50 [0.34, 0.68] | +0.28 [+0.05, +0.47] | 85% [72, 95] | 0.93 [0.82, 0.98] | 83% [75, 89] | 90% [83, 95] | 85% [81, 89] | 0.13 |
| claude-sonnet-5-5 | 40 | 0.54 [0.35, 0.75] | +0.29 [+0.05, +0.54] | 88% [78, 98] | 0.90 [0.79, 0.96] | 83% [76, 89] | 92% [87, 96] | 84% [81, 88] | 0.08 |
| claude-opus-5-5 | 40 | 0.41 [0.26, 0.57] | +0.06 [-0.14, +0.26] | 90% [80, 98] | 0.94 [0.87, 0.97] | 86% [79, 92] | 91% [85, 95] | 86% [82, 90] | 0.05 |

Run spread here is the standard deviation of the three single runs behind each median, so it is comparable with the single-run rows above, not with the median row.

| Model | Model calls | Input tokens | Output tokens | Cost | Per answer | Per 100 marks of questions | Failed answers |
|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 120 | 419,160 | 210,294 | $0.0572 | $0.00143 | $0.0293 | 0 |
| claude-sonnet-5-5 | 120 | 419,160 | 103,989 | $0.5945 | $0.01486 | $0.3049 | 0 |
| claude-opus-5-5 | 120 | 419,160 | 132,154 | $1.4706 | $0.03677 | $0.7542 | 0 |

Costs are from the token usage the Batches API reported for each request, at batch prices. A CP1 paper is 100 marks, so the last cost column is roughly the cost of marking one candidate's paper.

### Difference in MAE between models

Paired on the same answers. Negative means the first model is closer to the human marks.

| Model | Compared with | Difference in MAE | 95% interval | Cost ratio |
|---|---|---|---|---|
| claude-sonnet-5-5 | claude-haiku-5-5 | +0.04 | [-0.09, +0.17] | 10x |
| claude-opus-5-5 | claude-haiku-5-5 | -0.09 | [-0.23, +0.06] | 26x |
| claude-opus-5-5 | claude-sonnet-5-5 | -0.12 | [-0.28, +0.01] | 2x |

### By question type

| Model and group | n | MAE | Bias | Within 1 | Spearman | Point precision | Point recall | Point agreement | Run spread |
|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5: bookwork | 15 | 0.53 [0.27, 0.83] | +0.40 [+0.07, +0.73] | 80% [60, 100] | 0.91 [0.72, 0.99] | 77% [59, 91] | 87% [73, 96] | 80% [73, 86] | 0.11 |
| claude-haiku-5-5: application | 15 | 0.63 [0.33, 0.93] | +0.37 [-0.07, +0.73] | 80% [60, 100] | 0.94 [0.72, 0.99] | 80% [67, 89] | 88% [74, 97] | 87% [82, 92] | 0.18 |
| claude-haiku-5-5: calculation | 10 | 0.25 [0.05, 0.45] | -0.05 [-0.35, +0.20] | 100% [100, 100] | 0.97 [0.79, 1.00] | 94% [88, 98] | 94% [86, 99] | 88% [82, 95] | 0.09 |
| claude-sonnet-5-5: bookwork | 15 | 0.57 [0.23, 0.90] | +0.43 [+0.07, +0.80] | 80% [60, 100] | 0.89 [0.68, 0.97] | 80% [63, 92] | 90% [77, 98] | 81% [74, 88] | 0.06 |
| claude-sonnet-5-5: application | 15 | 0.70 [0.33, 1.13] | +0.50 [+0.07, +0.97] | 87% [67, 100] | 0.94 [0.75, 0.99] | 78% [64, 88] | 93% [84, 100] | 85% [79, 91] | 0.08 |
| claude-sonnet-5-5: calculation | 10 | 0.25 [0.05, 0.45] | -0.25 [-0.45, -0.05] | 100% [100, 100] | 0.99 [0.92, 1.00] | 95% [91, 100] | 92% [83, 99] | 88% [82, 95] | 0.09 |
| claude-opus-5-5: bookwork | 15 | 0.47 [0.20, 0.77] | +0.13 [-0.23, +0.47] | 87% [67, 100] | 0.88 [0.59, 0.99] | 81% [64, 93] | 87% [73, 97] | 82% [74, 90] | 0.05 |
| claude-opus-5-5: application | 15 | 0.47 [0.20, 0.77] | +0.13 [-0.20, +0.50] | 87% [67, 100] | 0.96 [0.82, 0.99] | 83% [71, 92] | 91% [80, 97] | 88% [82, 93] | 0.05 |
| claude-opus-5-5: calculation | 10 | 0.25 [0.05, 0.45] | -0.15 [-0.40, +0.05] | 100% [100, 100] | 0.97 [0.79, 1.00] | 95% [91, 100] | 94% [86, 99] | 89% [84, 95] | 0.05 |

### By answer source

| Model and group | n | MAE | Bias | Within 1 | Spearman | Point precision | Point recall | Point agreement | Run spread |
|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5: ai_generated | 32 | 0.48 [0.31, 0.67] | +0.20 [-0.05, +0.42] | 91% [81, 100] | 0.94 [0.85, 0.98] | 84% [74, 91] | 89% [80, 95] | 87% [84, 90] | 0.14 |
| claude-haiku-5-5: human | 8 | 0.56 [0.19, 1.12] | +0.56 [+0.19, +1.12] | 62% [25, 88] | 0.70 [-0.05, 1.00] | 81% [68, 93] | 90% [80, 98] | 76% [66, 87] | 0.09 |
| claude-sonnet-5-5: ai_generated | 32 | 0.50 [0.33, 0.70] | +0.19 [-0.06, +0.45] | 91% [81, 100] | 0.92 [0.83, 0.97] | 85% [75, 92] | 92% [85, 97] | 87% [84, 90] | 0.09 |
| claude-sonnet-5-5: human | 8 | 0.69 [0.12, 1.44] | +0.69 [+0.12, +1.44] | 75% [38, 100] | 0.49 [-0.38, 1.00] | 80% [67, 93] | 92% [82, 100] | 74% [64, 86] | 0.03 |
| claude-opus-5-5: ai_generated | 32 | 0.36 [0.22, 0.50] | +0.02 [-0.17, +0.22] | 97% [91, 100] | 0.95 [0.88, 0.98] | 89% [81, 94] | 92% [85, 97] | 90% [86, 93] | 0.04 |
| claude-opus-5-5: human | 8 | 0.62 [0.19, 1.12] | +0.25 [-0.38, +0.88] | 62% [25, 100] | 0.62 [-0.16, 1.00] | 79% [65, 93] | 87% [76, 96] | 73% [65, 83] | 0.06 |

## Charts

![accuracy by setup](charts/accuracy_by_setup.png)
![error by type](charts/error_by_type.png)
![marker vs human](charts/marker_vs_human.png)
![accuracy and cost by model](charts/accuracy_and_cost_by_model.png)
![marker vs human claude-haiku-5-5](charts/marker_vs_human_claude-haiku-5-5.png)
![marker vs human claude-sonnet-5-5](charts/marker_vs_human_claude-sonnet-5-5.png)
![marker vs human claude-opus-5-5](charts/marker_vs_human_claude-opus-5-5.png)
