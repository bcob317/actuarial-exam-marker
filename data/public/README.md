# Public data

The public set is original questions written for this project in the style of IFoA subject CP1. No IFoA exam material is included.

## What is here

| Path | What it is |
|---|---|
| `questions/pub-101.json` to `pub-108.json` | 8 original questions with marking schemes: 3 bookwork, 3 application, 2 calculation. Drafted by an AI model, then reviewed and approved by the project's author. |
| `answers/` | 48 answers, 6 per question |
| `answers_index.json` | The source of each answer: `ai_generated` (40) or `human` (8) |
| `marks/human.json` | The human marker's marks for every marking point of every answer, imported from `marking/marks_sheet.csv` |
| `marks/human_v2.json` | The correction round: the 10 calculation test answers re-marked blind with follow-through applied consistently. The first-round marks are kept. |
| `marking/` | The marks sheets as they were filled in on the marking page, and the lists of answers they were built from |
| `splits.json` | Train or test for each answer. Fixed seed, never changed once assigned. |
| `answer_design_key.json` | What each AI-generated answer was written to be (strong, middling, weak or a trap). It was not opened during marking and is used only in the error analysis. |
| `REVIEW.md`, `QUESTIONS_ONLY.md` | The questions in readable form, with and without the marking points |

The answers were marked blind on the local marking page (`python -m marker.marking_page`), which shows only the question, the scheme and the answer.

Three small example questions with sample answers live in `tests/fixtures/`. They exercise the schema, the tests and the prompt regression check, and are not part of the evaluation.

## Question file format

One JSON file per question in `questions/`. The schema is defined and validated in `marker/schema.py`.

| Field | Meaning |
|---|---|
| `question_id` | Unique id, also used on the command line |
| `question_type` | `bookwork`, `application` or `calculation` |
| `context` | Optional scenario text shown before the question |
| `question_text` | The question |
| `max_marks` | The most an answer can score |
| `marking_points` | Each has an `id`, a `description`, `marks` and optional `alternatives` that should also be accepted |
| `sample_answers` | Each has an `answer_id`, the answer `text`, the `marker` who marked it, and `human_marks` giving a mark for every marking point |

Calculation questions can also give each marking point:

| Field | Meaning |
|---|---|
| `value` | The scheme's figure for that step |
| `tolerance` | How far from `value` still counts as right. Without it, 0.1% of the value. |
| `formula` | The step in terms of earlier points, for example `"1000 * p2"`. It may use numbers, earlier point ids and `+ - * / ** ( )`. |

These drive follow-through marking. A mistake is penalised once, at the step where it was made. A later step is still awarded when its method is right and its figure follows from the candidate's own earlier figure. The marker checks that by recomputing `formula` from the candidate's figures, and flags every follow-through award for review.

Rules the loader enforces:

- Marks are multiples of 0.5.
- A point worth 0.5 is all or nothing. A point worth 1 or more can earn any half-mark step up to its value.
- The marking points must add up to at least `max_marks`. They usually add up to more, and the total is capped.
- `human_marks` must cover every marking point.
