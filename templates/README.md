# Importing your own marks

`human_marks_template.csv` shows the format. The rows in it are examples that refer to the three example questions in `tests/fixtures/data/public/questions/`; replace them with your own.

## The CSV

Columns: `question_id, answer_id, point_id, marks_awarded, max_marks, marker, comment`

- **Per-point marks:** one row for every marking point of the question, with `0` where no mark was earned. `max_marks` is what that point is worth.
- **Total only:** one row with `point_id` left blank. `max_marks` is the question's maximum. These answers count towards the total-mark metrics but not the per-point ones.
- **Second round:** mark the same answer again with `marker` set to your name plus `_r2`, for example `ben_r2`. The comparison report then shows how closely your two rounds agree.

## Starting from a pre-filled sheet

Rather than typing every row, generate a sheet with every point at 0 and edit only the points you award:

```bash
python -m marker.prefill_marks --question pub-107 --answers my-a1 my-a2 --out my_marks.csv --data public
```

- `--data public` reads the marking schemes in `data/public/questions/`.
- `--append` adds more answers, another question or a second round to a sheet that already exists. Without it, an existing file is never overwritten.
- `--marker ben_r2` writes the rows for a second round.
- `--pairs pairs.csv` takes `question_id,answer_id` lines, for several questions at once.

The sheet holds ids and numbers only, never the text of a marking scheme.

## Calculations

Mark calculations with follow-through: penalise a mistake once, at the step where it was made, and award later steps that follow correctly from the candidate's own figure by the right method.

## The answers

One file per answer, named `<answer_id>.md` or `<answer_id>.txt`, in an `answers/` folder next to the CSV.

## Import

```bash
python -m marker.import_marks --csv my_marks.csv --answers answers --dest public
```

Only import questions and answers you wrote yourself.

Every check runs first. If anything is wrong, the full list of problems is printed and nothing is imported. Importing a set with the same name again replaces it.

## Compare

```bash
python -m marker.compare --marks my_marks
```

This runs the marker on the imported answers and writes `results/compare_my_marks.md`.
