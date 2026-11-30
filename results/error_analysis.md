# Error analysis: the 10 worst misses

Setup: the full pipeline (rubric marking, one calibration example, extra credit, median of 3 runs) on `claude-haiku-5-5`, direct calls, test split. Figures come from `results/eval/setups_claude-haiku-5-5.json`.

**Note (added after the correction round):** this analysis was done against the first-round human marks. Cases 1 and 8 are the two follow-through cases; after the calculation answers were re-marked with follow-through applied consistently, the marker's error on calculation answers fell from 0.45 to 0.15 marks. The other eight cases are unaffected. See `eval_results.md` for both sets of results.

The 10 answers below have the largest absolute difference between the marker's total and the human total. Ties are broken by the sum of per-point differences. Across all 40 test answers the differences were: 18 exact, 10 of half a mark, 5 of one mark, 6 of one and a half, and 1 of two and a half.

`answer_design_key.json` was used here and nowhere else. It records what each AI-generated answer was written to be.

## Summary by category

| Category | Count | Answers |
|---|---|---|
| Gave credit for a vague or partly made statement | 4 | pub-103-a6, pub-102-a2, pub-103-a5, pub-103-a4 |
| Gave credit for a related point the human did not accept | 2 | pub-106-a6, pub-105-a6 |
| Calculation: follow-through awarded where the human gave nothing | 2 | pub-108-a3, pub-108-a2 |
| Missed a valid point | 1 | pub-106-a1 |
| Other: withheld credit the human gave for a vague statement | 1 | pub-101-a2 |

Eight of the ten are over-marks. That matches the whole test set: the marker gave more than the human on 54 marking points and less on 23, and its bias is +0.34 marks per answer.

## The cases

| # | Answer | Type | Source and design | Human | Marker | Difference | Category |
|---|---|---|---|---|---|---|---|
| 1 | pub-108-a3 | calculation | AI, middling | 2.5 | 5 | +2.5 | Follow-through |
| 2 | pub-106-a6 | application | human | 5.5 | 7 | +1.5 | Related point |
| 3 | pub-103-a6 | bookwork | human | 3 | 4.5 | +1.5 | Vague or partly made |
| 4 | pub-106-a1 | application | AI, middling | 5 | 3.5 | -1.5 | Missed a valid point |
| 5 | pub-102-a2 | bookwork | AI, middling | 2 | 3.5 | +1.5 | Vague or partly made |
| 6 | pub-103-a5 | bookwork | AI, trap: vague but plausible | 0 | 1.5 | +1.5 | Vague or partly made |
| 7 | pub-105-a6 | application | human | 3.5 | 5 | +1.5 | Related point |
| 8 | pub-108-a2 | calculation | AI, trap: early slip | 4 | 5 | +1.0 | Follow-through |
| 9 | pub-101-a2 | bookwork | AI, trap: vague but plausible | 1 | 0 | -1.0 | Other |
| 10 | pub-103-a4 | bookwork | AI, middling | 3.5 | 4.5 | +1.0 | Vague or partly made |

1. **pub-108-a3.** The candidate left the bond stress out, so the total assets figure is wrong. The marker penalised that step, then awarded total assets, free assets and solvency cover as verified follow-through (2.5 marks), and half a mark for a bare "does not have enough capital". The human gave none of the later steps. The human also gave nothing for the liabilities step, where the candidate's figure matches the scheme. This one answer accounts for most of the calculation error.
2. **pub-106-a6.** The marker gave full marks for anti-selection and for member understanding. The human gave neither: the candidate's anti-selection point is about who accepts, where the scheme's point is about selection against the scheme. In the other direction the human gave half a mark for independent advice, which the marker could not find in the answer.
3. **pub-103-a6.** Three half marks on one-mark points where the candidate made part of the point ("fit and proper" without authorisation, disclosure without charges or timing, fair sales without advertising or cooling-off), a half mark for "regular audits" against monitoring through returns, and half a mark of extra credit for investment restrictions.
4. **pub-106-a1.** The marker refused two one-mark points the human gave in full: fair value (the candidate asks whether the offer is fair and describes what is given up, without the word value) and company strength (the candidate says the lower deficit is good for the company and may make the scheme more secure). The marker's stated reasons ask for the scheme's wording more than its idea.
5. **pub-102-a2.** Terse notes. The marker accepted "params appropriate", "results sense checked" and "can be run with diff scenarios". The human gave nothing for any of them.
6. **pub-103-a5.** Written as a trap: seven generic one-line statements. The human gave zero. The marker gave half marks for "ensure information is available", "ensure products are appropriate" and "monitor firms and intervene", and its own reasons note what is missing in each. This is the failure the evidence rule and the prompt were meant to prevent.
7. **pub-105-a6.** Full mark for anti-selection and a half for business mix. The human gave neither.
8. **pub-108-a2.** Written as a follow-through trap: a slip in the first step, correct method after. The marker awarded the dependent steps as verified follow-through. The human awarded three of the six and withheld the rest, including the final solvency cover. The total was capped at the maximum, which hid half of the raw difference.
9. **pub-101-a2.** Also a vague trap, but here the human gave two half marks (management information, change in business mix) for generic statements and the marker gave nothing.
10. **pub-103-a4.** Two-word notes ("disclosure of charges", "compensation fund"). The human gave half of each one-mark point. The marker gave full marks.

## Patterns across the whole test set

- **Partial credit is the largest single source of point disagreements.** Of the 77 points where the two differ, about half are points where one side gave a part mark on a point worth one mark or more. The marker is quicker than the human to give half for a statement in the right area, and quicker to give full marks for a two-word note.
- **Strong answers are easy.** All 7 strong answers were marked exactly. Middling answers (MAE 0.77), vague traps (0.83) and answers with valid points outside the scheme (0.83) are where the error is.
- **Extra credit is small and one-sided.** It added 4.5 marks across 6 of the 40 answers. The human marks have no equivalent, so every extra half mark that is not absorbed by the cap moves the marker away from the human. Answers written with valid points outside the scheme were over-marked by 0.83 on average.
- **Human-written answers.** MAE 0.56 against 0.53 for AI-generated answers, with 8 answers against 32. Five of the 8 were exact and the other three were each over-marked by 1.5. The interval is far too wide to say the two sources differ.
- **Follow-through.** In single runs of the rubric setup the code verified 39 follow-through awards, and the human had given marks on 21 of them. By answer: 3 of 3 and 1 of 1 where the human followed the candidate's figures through, 3 of 6 on one answer and 0 of 3 on another. So the disagreement is about whether follow-through was applied by the human, not about the marker's arithmetic. The unverified awards were few (1, 2 and 6 across the three setups) and the human gave marks on none of them. No follow-through claim was rejected by the recomputation.
- **The human marks contain some inconsistencies.** Case 1 has a correct step marked zero, case 2 has half a mark with nothing in the answer to support it, and cases 6 and 9 treat similar vague answers differently. There is no second round of human marks, so the human's own repeatability is unknown and the marker is being measured against a ceiling of unknown height.

## What this does not show

These are 40 answers to 8 questions, marked once by one person, and the intervals in `eval_results.md` are wide. The categories above were assigned by reading the cases, not by a rule. Nothing in the prompt or the schemes was changed in response. Ideas for Phase 4 are in `docs/PHASE4_IDEAS.md`.
