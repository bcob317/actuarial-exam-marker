# Ideas for Phase 4

Recorded during the Phase 3 evaluation. None of these has been acted on: the prompt (`rubric-v3`) and the marking schemes were frozen for the evaluation. Evidence for each is in `results/eval_results.md` and `results/error_analysis.md`.

## About the marker

1. **Partial credit.** The marker gives half of a one-mark point for a statement in the right area, and full marks for a two-word note, more readily than the human. Options: tell the judge what half of a point requires; or make more points all-or-nothing in the schemes.
2. **Vague statements.** The vague trap answer pub-103-a5 earned 1.5 against a human zero. In each case the marker's own reason listed what was missing. A check in code, or a second pass that asks "does the reason describe a point that was made?", could catch this.
3. **Asking for the scheme's wording.** In pub-106-a1 the marker refused two points whose idea was present in different words. This pulls against idea 1, so any prompt change needs the regression check on both kinds of answer.
4. **Extra credit.** It moved the score away from the human on average and did not improve MAE (change -0.01, interval -0.12 to +0.09). Consider leaving it off by default, or capping it at half a mark.
5. **Calibration examples.** One example per question made no measurable difference (change 0.00, interval -0.11 to +0.11). Either the examples need the human's comments (none were written), or there need to be more of them, or the feature is not worth its tokens.
6. **Median of three runs.** It did not change accuracy (change +0.01) but halved run-to-run spread (0.13 to 0.06) at three times the cost. Its value is repeatability, not accuracy. It could be reserved for answers flagged for review.
7. **Unverified follow-through (decision 9).** The human gave marks on none of the 9 unverified awards seen across setups. The sample is tiny, but it points towards refusing them.

## About the evaluation

8. **Mark a second round.** A sample re-marked as `ben_r2` would give the human's own repeatability, which is the ceiling for the marker. The error analysis found several places where the human marks look inconsistent.
9. **Decide the follow-through rule for human marking.** The human applied follow-through on some calculation answers and not others. Until the human marks follow one rule, calculation accuracy cannot be read.
10. **More answers, and more human-written ones.** With 8 human-written answers the by-source comparison has no power. With 10 calculation answers the Spearman interval runs from 0.06 to 1.00.
11. **Resample by question.** The bootstrap resamples answers. Answers to the same question are correlated, so a bootstrap that resamples questions would give more honest, wider intervals. With 8 questions it would be very wide.
12. **The setup was chosen on the test split.** The setups differ too little for this to matter here, but a tuning split would be needed before any prompt work.
13. **Holistic baseline is closer than expected.** A single prompt with the scheme reaches MAE 0.64 against 0.54 for rubric marking, and the interval on the difference includes zero. The rubric's advantage on this data is that it shows its working per point, not a proven gain in accuracy. The write-up should say so.
14. **Real exam questions.** Nothing has been evaluated on real exam questions.
