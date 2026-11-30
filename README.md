# actuarial-exam-marker

**The questions here are original, written for this project in the style of IFoA subject CP1 (Actuarial Practice). They are not IFoA questions.**

A rubric-based LLM marker for written actuarial exam answers, with an evaluation harness that measures it against human marks. Given a question, its marking scheme and a candidate's answer, it judges every marking point, quotes the words that earn each mark, checks those quotes and any calculations in code, and returns a mark in half-mark steps with a confidence flag.

On 40 held-out answers to 8 original CP1-style questions, a single run on `claude-haiku-5-5` lands within 0.46 marks of the human marker on average (95% interval 0.28 to 0.66) and within 1 mark on 88% of answers, for a tenth of a cent per answer, or about 2 cents for a 100-mark paper. That is 0.74 marks closer than the embedding-based system it replaces. On calculation answers, step-by-step points and follow-through recomputed in code bring the error down to 0.10 marks, against 0.60 for a single holistic prompt (10 answers). The evaluation also caught inconsistent human marking: checking the marker's follow-through awards point by point showed that the human had applied follow-through unevenly, and a blind re-mark confirmed it.

> This project is not affiliated with or endorsed by the Institute and Faculty of Actuaries (IFoA). No IFoA exam material is included: no past papers, marking schemes or examiners' reports. Every question, marking scheme and answer in `data/public/` was written for this project.

## Headline results

40 test answers, questions worth 3 to 7 marks. MAE is the mean absolute difference from the human mark, in marks. Square brackets are 95% bootstrap intervals.

| Setup | Model | MAE | Bias | Within 1 mark | Cost per answer |
|---|---|---|---|---|---|
| Old system: embedding matcher | local embeddings | 2.80 [2.23, 3.38] | -2.80 | 28% | none |
| Old system: embedding matcher + LLM check | claude-haiku-5-5 | 1.20 [0.85, 1.52] | -1.18 | 48% | $0.0008 |
| Baseline: one holistic prompt with the scheme | claude-haiku-5-5 | 0.66 [0.45, 0.90] | +0.36 | 78% | $0.0004 |
| Rubric marking, one run | claude-haiku-5-5 | 0.46 [0.28, 0.66] | +0.29 | 88% | $0.0010 |
| Full setup, batch | claude-haiku-5-5 | 0.50 [0.34, 0.68] | +0.28 | 85% | $0.0014 |
| Full setup, batch | claude-sonnet-5-5 | 0.54 [0.35, 0.75] | +0.29 | 88% | $0.0149 |
| Full setup, batch | claude-opus-5-5 | 0.41 [0.26, 0.57] | +0.06 | 90% | $0.0368 |

The full setup is rubric marking with one calibration example, extra credit and the median of 3 runs. Positive bias means the marker gave more than the human.

What the results show:

- **Accuracy.** Rubric marking on Haiku has a mean absolute error of 0.46 marks [0.28, 0.66] on questions worth 3 to 7 marks, and is within 1 mark of the human on 88% of answers. On Opus the full setup reaches 0.41 [0.26, 0.57] and 90%, with a bias of +0.06.
- **Cost.** One run on Haiku costs $0.0010 per answer, about $0.02 for a 100-mark paper. The full setup through the Batches API costs $0.0014 per answer on Haiku ($0.03 per paper) and $0.0368 on Opus ($0.75 per paper).
- **Improvement over the old system.** The full setup is 0.74 marks closer to the human than the embedding matcher with its LLM check (interval 0.39 to 1.08), and the within-1-mark rate rises from 48% to 85%. The old matcher awarded 4% of the points the human awarded without its LLM check, and 50% with it; the rubric marker awards 92%.
- **Improvement over a holistic prompt.** Rubric marking is 0.20 marks closer than a single prompt that sees the same marking scheme (interval 0.00 to 0.41), and it returns a mark and a quoted piece of evidence for every point, which a total cannot.
- **Calculations.** On calculation answers rubric marking has an error of 0.10 marks [0.00, 0.25] against 0.60 [0.20, 1.15] for the holistic prompt: 0.50 marks closer, interval 0.05 to 1.05. Details are in the next section.
- **Human marking.** The evaluation exposed inconsistent human marking. Of 39 follow-through awards the code had verified by recomputation, the human had given marks on 21. After a blind re-mark of the calculation answers the figure was 33 of 39, and the full setup's measured error on calculations fell from 0.45 marks to 0.15.
- **Upgrades.** Calibration examples and extra credit did not measurably improve accuracy on this test set. Taking the median of 3 runs did not change accuracy either, but it halved run-to-run variation (0.13 to 0.06 marks), so the same answer gets the same mark far more reliably, at three times the cost per answer.
- **Models.** Haiku is the best value for money. Opus is the most accurate and the least biased, 0.09 marks closer than Haiku (interval -0.06 to +0.23) at 26 times the cost. Sonnet was no closer than Haiku at 10 times the cost.

Full tables, by question type and by answer source, are in [results/eval_results.md](results/eval_results.md). The write-up is in [docs/LEARNINGS.md](docs/LEARNINGS.md), and the 10 worst misses are in [results/error_analysis.md](results/error_analysis.md).

## Where structured marking matters: calculations

Calculation answers are where marking point by point made a measurable difference. MAE on the 10 calculation test answers, against the corrected human marks:

| Setup (claude-haiku-5-5) | MAE on calculation answers | Bias |
|---|---|---|
| Old system: embedding matcher + LLM check | 1.35 [0.80, 1.85] | -1.35 |
| Baseline: one holistic prompt with the scheme | 0.60 [0.20, 1.15] | -0.50 |
| Rubric marking, one run | 0.10 [0.00, 0.25] | 0.00 |
| Full setup | 0.15 [0.05, 0.30] | +0.05 |

Rubric marking was 0.50 marks closer to the human than the holistic prompt on these answers, with a 95% interval of 0.05 to 1.05 on the difference. The interval excludes zero, but only just, and three things limit what it shows:

- **There are 10 answers, to 2 questions.** A single answer marked 2.5 marks out moves the MAE by 0.25.
- **It holds only on the corrected marks.** Against the first-round human marks it was 0.10 marks closer, with an interval of -0.30 to +0.45. The correction is described below, and was done blind, but it was prompted by this marker's output.
- **For the full setup the interval touches zero** (0.45 marks closer, interval 0.00 to 1.05).

Why it helps:

- **The scheme is a list of steps, each with its own mark.** The judge decides each step separately, so a slip in step 2 does not blur its view of steps 3 to 9. A holistic prompt sees a wrong final answer and under-marks: its bias on calculations was -0.50.
- **Follow-through is recomputed in code.** Each step in the scheme carries a formula in terms of earlier steps. When the judge says a later step follows from the candidate's own wrong figure, the code recomputes that step from the candidate's figures and keeps the mark only if it matches. Across all runs no follow-through claim failed that check, and after the correction round the human had given marks on 33 of the 39 awards it verified.

On bookwork and application answers the rubric marker and the holistic prompt were much closer, and no difference there is established.

## Charts

![Accuracy as each change is added](results/charts/accuracy_by_setup.png)

![Accuracy and cost by model](results/charts/accuracy_and_cost_by_model.png)

![Marker against human](results/charts/marker_vs_human.png)

![Error by question type](results/charts/error_by_type.png)

## How it works

```mermaid
flowchart TD
    Q[Question and marking scheme] --> P[Prompt: scheme, optional calibration example, answer]
    A[Candidate's answer] --> P
    P --> J[Judge: one schema-constrained call per run, a verdict, marks and quotes for every point]
    J --> V[Checks in code]
    V --> V1[Every point present, marks in half steps]
    V --> V2[Every quote found verbatim in the answer, or the point is not awarded]
    V --> V3[Calculations recomputed from the candidate's own figures for follow-through]
    V1 --> M[Median mark per point across runs]
    V2 --> M
    V3 --> M
    M --> C[Sum, add capped extra credit, cap at the question maximum]
    C --> R[Mark, per-point evidence, confidence and review flags, token cost]
```

Design choices, each with a reason:

- **One mark per marking point, not one mark per answer.** Real marking schemes list more points than the maximum, and the total is capped. Judging each point gives a result a person can check.
- **Nothing the model returns is trusted as a mark.** Point ids, mark steps, the cap and the evidence quotes are all checked in code. A point with marks but no quote found in the answer is not awarded.
- **Follow-through for calculations.** A mistake is penalised once, at the step where it was made. A later step earns its mark when it follows from the candidate's own figure by the right method. The code verifies this by recomputing each step's formula, and flags every follow-through award for review.
- **No temperature.** Current Claude models reject sampling parameters. Variation is handled by an effort setting and by taking the median of repeated runs.
- **A failed call is an error, never a zero.**
- **Every upgrade has a switch** in `config.toml`, so the evaluation can add them one at a time.

Why this design replaced an earlier similarity-based marker is in [docs/DESIGN.md](docs/DESIGN.md).

## Run it

Python 3.11 or later.

```bash
python -m venv venv && ./venv/bin/pip install -e ".[dev,eval]"
```

### Without an API key

The stub judge is an offline word-overlap heuristic. It exists so the pipeline, the tests and the report can run on a fresh clone. Its marks mean nothing.

```bash
./venv/bin/python -m pytest
```

```bash
./venv/bin/python -m marker.mark --judge stub --no-log --question pub-107 --answer-file data/public/answers/pub-107-a3.md
```

```bash
./venv/bin/python -m marker.compare --marks human --judge stub --no-log
```

The saved evaluation results ship with the repository, so the tables and charts can be rebuilt with no key and no model calls:

```bash
./venv/bin/python -m eval.run_eval report
```

### With an API key

Copy `.env.example` to `.env` and put your `ANTHROPIC_API_KEY` in it. The default model is `claude-haiku-5-5`.

Mark one answer file against a question:

```bash
./venv/bin/python -m marker.mark --question pub-104 --answer-file data/public/answers/pub-104-a2.md
```

Compare the marker with the human marks on all 48 public answers and write a report:

```bash
./venv/bin/python -m marker.compare --marks human
```

Rerun the setup comparison (about 1,100 calls on Haiku, around 70 cents):

```bash
./venv/bin/python -m eval.run_eval setups
```

Print a cost estimate for the model comparison before running it:

```bash
./venv/bin/python -m eval.run_eval models --estimate
```

Submit it through the Batches API, then collect and score it:

```bash
./venv/bin/python -m eval.run_eval models --submit
```

```bash
./venv/bin/python -m eval.run_eval models --collect
```

### Mark your own answers

`templates/README.md` explains the marks sheet. `python -m marker.prefill_marks` writes a sheet with every point at 0, and `python -m marker.marking_page --sheet <csv>` opens a local page that shows one answer beside its marking points and saves each click. The page shows only the question, the scheme and the answer.

## The data

`data/public/` holds 8 original questions written for this project in the style of IFoA subject CP1 (Actuarial Practice): 3 bookwork, 3 application and 2 calculation, with 100 marking points between them. They are CP1-style, not CP1: none is an IFoA question, and no IFoA exam material is included.

There are 48 answers, 6 per question:

- 40 were written by an AI model to a design: strong, middling, weak, or one of three traps (vague but plausible, an early calculation slip with correct method after, valid points that are not in the scheme).
- 8 were written by a human, one per question.

One human marker gave a mark to every marking point of every answer, blind, without seeing the design or any marker output: 600 point marks. One answer per question is held out for calibration examples. The other 40 are the test split, fixed by seed.

## The human-marking correction

The first evaluation showed the marker over-marking calculation answers by 0.35 marks. The error analysis traced this to the human marks, not the marker. The marker awards follow-through and the code verifies it by recomputation. The human had applied follow-through on some answers and not others: of 39 verified follow-through awards, the human had given marks on 21.

So the human re-marked the 10 calculation test answers, blind, with no sight of the first round or of any marker output, applying follow-through consistently. 9 of 85 points changed, on 3 answers. 5 of the 9 moved towards the marker, 3 moved away and 1 stayed at the same distance.

| Full setup on Haiku | First-round marks | Corrected marks |
|---|---|---|
| MAE, calculation answers | 0.45 [0.10, 1.00] | 0.15 [0.05, 0.30] |
| MAE, all answers | 0.54 [0.36, 0.74] | 0.46 [0.30, 0.62] |
| Verified follow-through awards the human also gave | 21 of 39 | 33 of 39 |

Both rounds are kept in `data/public/marks/`, and every table is reported against both: [corrected](results/eval_results.md) and [first round](results/eval_results_original_marks.md). The headline numbers above use the corrected marks.

The lesson is about the evaluation as much as the marker: two thirds of the measured calculation error was the ground truth being inconsistent, and it only showed up because the marker's follow-through was checked in code and could be compared point by point.

## Limitations

- **48 answers, 40 in the test split.** Intervals are wide. No difference smaller than about 0.2 marks can be told from noise here, and that covers most of the comparisons between LLM setups and between models. In particular, the interval on rubric marking against the holistic prompt reaches zero (0.00 to 0.41), and the interval on Opus against Haiku spans it (-0.06 to +0.23), so neither gain is established.
- **10 calculation answers, to 2 questions.** The calculation result is the clearest one here and rests on the least data. It holds on the corrected marks; against the first-round marks rubric marking was 0.10 marks closer than the holistic prompt, with an interval of -0.30 to +0.45.
- **One human marker, and no human ceiling yet.** The marks are one person's judgement, made once. The correction round changed 9 of 85 calculation points, so the human's own inconsistency is not small. Until a second blind marking round measures how closely the human agrees with themselves, the remaining 0.4 to 0.5 marks of error cannot be split between the marker and the human.
- **Mostly AI-generated answers.** 40 of the 48 answers were written by an AI model. The marker agreed slightly less often on the 8 human-written answers, but 8 is too few to tell; see [results/eval_results.md](results/eval_results.md). More human-written answers are on the roadmap.
- **CP1-style only.** The questions are written in the style of one actuarial subject. Nothing here has been tested on other subjects, on real IFoA questions or on real exam scripts.
- **The marker is lenient.** It gives about a quarter of a mark more than the human per answer on Haiku, and it gave credit for vague statements in 4 of its 10 worst misses.
- **The intervals are optimistic.** Answers were resampled individually, although answers to the same question are not independent.
- **No untouched data is left.** The setup for the model comparison was chosen on the test split.

## Cost

List prices at the time of the runs. The model comparison used the Batches API, which is half price.

| | Per answer | Per 100 marks of questions |
|---|---|---|
| Rubric marking, one run, Haiku | $0.0010 | $0.02 |
| Full setup, Haiku, batch | $0.0014 | $0.03 |
| Full setup, Sonnet, batch | $0.0149 | $0.30 |
| Full setup, Opus, batch | $0.0368 | $0.75 |

A CP1 paper carries 100 marks, so the last column is roughly what a paper of that length would cost to mark. The whole evaluation, including every repeated run, cost $2.80. Token usage and cost are logged for every run.

## Roadmap

1. **Human ceiling.** A second blind marking round by the same marker, to measure how closely a person agrees with themselves on these answers. That is the ceiling any marker can reach, and it is needed before the remaining error can be attributed.
2. **More calculation questions and answers**, to narrow the calculation intervals. The clearest result here rests on 10 answers to 2 questions.
3. **Additional IFoA-style subjects**, including calculation-heavy ones such as financial derivatives, where step-by-step marking with follow-through should matter most.
4. **More human-written answers.** 8 is too few to say whether the marker is worse on them.
5. **Tackling the leniency bias**: tighten what earns half of a point, and reject awards whose own stated reason says the point was not fully made.
6. **Evaluation on real exam answers**, reported as aggregate results only.

The detailed list is in [docs/PHASE4_IDEAS.md](docs/PHASE4_IDEAS.md). None of it was done during the evaluation: the prompt and the schemes were frozen so the scores could not be tuned.

## Repository layout

| Path | Purpose |
|---|---|
| `marker/` | The marker: schema, prompt, judge, checks, pipeline, command line, and the tools for hand marking and importing marks |
| `eval/` | The evaluation harness: setups, response cache, batches, report |
| `data/public/` | The questions, answers, human marks and split |
| `results/` | Evaluation tables, charts, the error analysis, the saved evaluation results and the prompt regression baseline |
| `docs/` | The design note, the learnings and the ideas held for later |
| `templates/` | The human marks sheet template, example answers and how to use them |
| `tests/` | The test suite, which needs no API key. `tests/fixtures/` holds three small example questions used by the tests and the prompt regression check. |
| `scripts/`, `.githooks/` | The pre-commit check that keeps local-only data and `.env` out of commits. Enable it with `git config core.hooksPath .githooks`. |
| `config.toml` | Model, effort, number of runs, feature switches and prices |
| `pyproject.toml` | Package metadata and dependencies |
| `.env.example` | The environment variables to set. Copy it to `.env`. |

## Licence

MIT. See [LICENSE](LICENSE).
