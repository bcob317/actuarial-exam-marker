# Design note

This marker replaced an earlier one that matched answers to marking points by text similarity. This note says why that approach fell short and what the rubric design does instead. The measured comparison is in [LEARNINGS.md](LEARNINGS.md) and [the results tables](../results/eval_results.md).

## Why the similarity-based marker fell short

The original marker split an answer into segments, embedded each segment and each marking point, and awarded a point when the best-matching segment was similar enough. A language model was asked only about borderline matches, and it saw one marking point and one segment, nothing else.

Three problems could not be fixed without replacing it.

**1. It measured similarity, not whether the point was made.**

- A correct point in the candidate's own words often scored below the threshold and earned nothing.
- A statement on the same topic that said the opposite could score above it and earn full marks, because embeddings do not register negation or direction.
- The borderline check never saw the question, the rest of the answer or the rest of the scheme, so it could not use context.
- A point was all or nothing. There was no part credit.
- Similarity cannot tell a right number from a wrong one, so calculations could not be marked at all.

On the evaluation set the matcher alone awarded 4% of the points the human awarded. With the borderline check it still under-marked by 1.18 marks per answer.

**2. It had no cap.**

Marking schemes list more points than the question's maximum, and the total is cut off at the maximum. The original marker summed every awarded point and stopped there, so a thorough answer could score more than the question was worth.

**3. It could not be evaluated.**

- There were no human-marked answers to compare against, so there was no accuracy figure and no way to tell whether a change helped.
- The marker read from a database and would not mark the same answer twice, so it could not be run over a fixed set of files.
- There was no baseline and no way to switch a feature off to see what it contributed.

## The rubric design

The replacement asks a model to do what a human marker does: read the whole answer against the whole scheme and decide each point. Code then checks everything the model returns.

| Stage | What happens | Where |
|---|---|---|
| Prompt | The question, every marking point and the full answer go to the model in one call. | `marker/prompts.py` |
| Judge | The reply is constrained to a schema: for every point, a verdict, marks in half-mark steps, evidence quotes and a one-sentence reason. | `marker/judge.py` |
| Checks | Every point must be present with a valid mark. Every quote must appear verbatim in the answer, or the point is not awarded. | `marker/validate.py` |
| Calculations | A mistake is penalised once. A later step earns its mark when it follows from the candidate's own figure, and the code confirms this by recomputing the step's formula. | `marker/numeric.py`, `marker/validate.py` |
| Aggregation | The mark for a point is the median across repeated runs. | `marker/pipeline.py` |
| Cap | Point marks are summed, capped extra credit is added, and the total is cut off at the question maximum. This is done in code, never in the prompt. | `marker/pipeline.py` |
| Flags | An answer is flagged for human review when runs disagree, a quote fails, extra credit is given or follow-through is awarded. | `marker/pipeline.py` |

How this answers the three problems:

- **Judgement.** The model sees the question, the scheme and the full answer, so paraphrase, negation and context are handled by reading. Part credit and calculations are supported.
- **Cap.** The cap is one line of code applied to every total.
- **Evaluation.** The marker is plain functions over files. It runs on a fresh clone from `data/public/`, a stub judge lets the tests run with no API key, and each upgrade has a switch in `config.toml` so the harness in `eval/` can add them one at a time and score each against the human marks.

Two rules keep the model's output from being trusted more than it should be:

- A mark with no verbatim quote behind it is removed.
- A failed model call is reported as an error. It is never counted as zero.

## What the comparison showed

Both markers were run on the same 40 test answers. Figures are mean absolute error in marks against the human marker, with 95% intervals.

| Marker | Error | Bias |
|---|---|---|
| Similarity matcher | 2.80 [2.23, 3.38] | -2.80 |
| Similarity matcher with the borderline check | 1.20 [0.85, 1.52] | -1.18 |
| Rubric marking, one run | 0.46 [0.28, 0.66] | +0.29 |

The similarity matcher stays in the evaluation as an optional comparison arm. Its code is not in this repository, so that arm is skipped on a fresh clone and its saved results are used in the report.
