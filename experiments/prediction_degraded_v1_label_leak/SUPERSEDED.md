# SUPERSEDED: Stage 4 Part B results with training-label leakage

These are the Stage 4 Part B outputs as first produced on 2026-10-06, preserved unchanged as
historical evidence. **Do not cite them.** The current results are in
[`../prediction_degraded/`](../prediction_degraded/).

**Defect.** The fitted models (`ar_ols`, `ridge_short`, `ridge_full`) were trained on rows
whose label came from the complete series even when the mask had removed that bin. Their
inputs were degraded, their labels were not. At 80 % missingness about 80 % of training
labels were values the collector never delivered. Found by the final research-readiness
audit on 2026-10-27; fixed in commit `b8aeccf` (`pb_core.build_rows(target_mask=...)`,
`pb_ladder.training_rows`), with regression tests in `code/stage4b/test_stage4b.py` §8b.

**What is still valid here.** Every row for `persistence`, `seasonal_naive`, `drift`, `ewma`
and `window_mean`, every rate-0 row, the hyperparameters, and every strict-strategy
coverage figure are byte-identical in the corrected run. Only the fitted models' rows at
rates above 0 changed, and they changed substantially (for example c4 `ridge_full`, lofc,
80 %: ΔMAE +0.0066 here, +0.1007 corrected).

**What is not.** Any ranking, fragility or robustness statement involving the fitted
models, including the former headlines "EWMA falls from 1st to 5th" and "the complete-data
winner is the most fragile". The comparison is in `docs/stage4/prediction-under-missingness.md`.
