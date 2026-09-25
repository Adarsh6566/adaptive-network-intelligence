# Stage 0 — Part D: Research Framing

Covers Parts 14–17: the research question, success criteria, landscape, and scope boundaries.

---

## 14. The research question

### What is wrong with the current framing

Your working statement is:

> *How can we build a network intelligence system that continuously determines whether its current observations are sufficient, detects when the underlying network behavior has changed, and adapts its prediction model accordingly to maintain reliable future-state predictions?*

Three problems:

1. **"How can we build X" is an engineering goal, not a research question.** It has no answer that can be wrong. A research question must admit a negative answer.
2. **It bundles three separable sub-systems** (sufficiency assessment, drift detection, adaptation) into one deliverable. If the combined system works, you will not know which part was responsible; if it fails, you will not know which part failed.
3. **The implied hypothesis is near-tautological.** "An adaptive model beats a static model under drift" is true almost by construction, and where it isn't, it is usually because the adaptive model was compared against a strawman. Nobody will find this interesting, including you in six months.

### The sharper question hiding inside yours

The genuinely hard and under-examined thing in your problem statement is the **interaction** between the two degradations, not either alone:

- A drift detector consumes telemetry.
- If telemetry degrades, the detector's input distribution changes **even when the network is perfectly stationary**.
- So **observability change masquerades as behavior change**, and an adaptive system will retrain in response to its own broken plumbing — discarding a good model and refitting on biased (MNAR) data.

Traffic forecasting is a solved-ish, crowded field. Drift detection is a mature field. Missing-data imputation is a mature field. **The interaction is where an honest contribution is available**, and it happens to be exactly what you accidentally described.

### Primary research question

> **Under controlled degradation of telemetry and controlled changes in network behaviour, can a forecasting system reliably distinguish a change in the network's behaviour from a change in its own observability — and does acting on that distinction yield measurably better short-horizon link-utilization forecasts than observability-agnostic adaptation at equal computational budget?**

Why this is a better question: it can be answered **no**. It names the comparison (observability-agnostic adaptation), the control (equal compute), the target (short-horizon link utilization), and the conditions (controlled degradation, controlled change). Every term is measurable.

### Secondary research questions

**SRQ1 — Degradation profile.** How does forecast skill (relative to seasonal-naive) of each model family degrade as a function of missingness *rate*, and does the degradation differ significantly by missingness *mechanism* (MCAR vs MAR vs MNAR) at matched rate? **Is there a crossover point beyond which simpler models outperform more expressive ones?**

**SRQ2 — The masquerade effect.** Under a stationary generating process, how does each drift-detector family's false-alarm rate change as observability degrades? Can a detector that is given the missingness mask as an explicit input maintain a stable false-alarm rate where a mask-blind detector cannot?

**SRQ3 — The value of the trigger.** At equal total retraining compute, does drift-triggered adaptation achieve lower cumulative excess error than fixed-period retraining? Does the answer depend on drift shape (abrupt vs gradual vs recurring)?

**SRQ4 — The conditions under which structure pays.** Under what conditions — measured spatial correlation, node count, topology change, partial topology knowledge — does an explicit graph representation improve forecasts over a flat multivariate model *given identical feature access*? Does a graph model become **worse** than a flat one when the assumed topology is incorrect?

**SRQ5 — Uncertainty as a signal.** Do predictive uncertainty estimates remain calibrated as missingness increases and across drift events? Can the degree of miscalibration serve as a drift or observability-insufficiency signal that is cheaper or earlier than a dedicated detector?

### Hypotheses

Stated so that each could come out false. I have deliberately written some that I expect might fail, because those are the informative ones.

**H1 (Mechanism dominates rate).** At matched missingness rate, forecast skill degrades significantly faster under MNAR than under MCAR, for all model families; and the MNAR–MCAR gap grows with rate. *Falsifiable:* the gap may be within seed variance, or may not grow.
→ *Measured by:* skill vs. seasonal-naive across a rate × mechanism grid, with ≥5 seeds, reporting confidence intervals.

**H2 (Observability masquerades as drift).** Under a stationary generator, input-distribution-based drift detectors show a false-alarm rate that increases monotonically with missingness rate, whereas residual-based detectors and mask-conditioned detectors do not increase as steeply. *Falsifiable:* residual-based detectors may degrade just as badly once the target stream is also intermittent — which would itself be a finding worth reporting.
→ *Measured by:* false alarms per stationary hour at thresholds calibrated to a common ARL₀ on clean data.

**H3 (Triggered adaptation must earn its keep).** After an injected behaviour change, drift-triggered adaptation achieves lower cumulative excess error than (a) a static model **and** (b) fixed-period retraining matched on total retraining compute. *Falsifiable — and I estimate roughly even odds that (b) fails for abrupt drift and succeeds for rare/recurring drift.* Either outcome is publishable.
→ *Measured by:* area between the post-drift error curve and the pre-drift baseline until recovery; plus stability cost on stationary stretches.

**H4 (Graph value is conditional on structural change, not on structure).** With topology fixed, a graph-structured model provides no statistically significant improvement over a flat multivariate model given neighbour-lag features. Under topology change or link failure, the graph model degrades less. Under *incorrect* topology information, the graph model degrades **more** than the flat model. *Falsifiable in three separate places.*
→ *Measured by:* paired comparison on identical splits, matched tuning budget; degradation measured as skill drop across the change event.

**H5 (Uncertainty tracks epistemic conditions).** Empirical coverage of nominal-90% prediction intervals falls below nominal as missingness increases for models that do not model missingness explicitly; and interval width increases at drift onset before residual-based detectors fire. *Falsifiable:* intervals may simply be uniformly miscalibrated with no useful response to the treatment.
→ *Measured by:* PICP and mean width vs. missingness rate; lead/lag of width increase vs. detector alarm time.

---

## 15. What success means — evaluation dimensions

### Prediction quality

- **MAE** — primary. Interpretable in utilization units, robust to the bursty outliers that characterise traffic.
- **RMSE** — secondary. Penalises large errors, which matters operationally (missing a saturation event is worse than being slightly off at 20%). Report both; **if they disagree, that tells you the error is concentrated in spikes**, which is itself a result.
- **MAPE — do not use it.** Link utilization approaches zero at night and during idle periods, so percentage error explodes or divides by zero. MAPE will make your night-time results meaningless and your averages garbage. This is not a stylistic preference; it is a correctness issue.
- **Use instead, for scale-free comparison:**
  - **MASE** — MAE divided by the in-sample MAE of the naive (or seasonal-naive) forecast. MASE < 1 means you beat naive. Scale-free, defined at zero, directly interpretable.
  - **Skill score** — `1 − MAE_model / MAE_seasonal-naive`. **Report this as the headline number for every experiment.** Raw MAE across different missingness levels is not comparable; skill is.
- **nRMSE by capacity** if you want a per-link normalised absolute measure.
- **Stratified reporting:** error by utilization band (low / medium / near-saturation). Because utilization is capacity-truncated, aggregate error hides that near-saturation behaviour is a different regime.
- **Always evaluate against PCAP-derived ground truth**, never against degraded observations. Otherwise at high missingness you are scoring only the easy samples, and your error will *improve* with missingness — a real and embarrassing artefact.

### Robustness

- Skill as a function of **missingness rate** (sweep 0–80%) × **mechanism** (MCAR/MAR/MNAR) × **type** (missing/sampled/delayed/noisy/corrupted). The headline artefact is a **degradation curve**, not a single number.
- **Breakdown point:** the missingness rate at which skill first drops below zero (i.e. the model becomes worse than seasonal-naive). A single, comparable, highly communicative number per model family.
- **Crossover points** between model families — where does simple overtake complex?

### Adaptation

- **Recovery time:** bins until rolling error returns within *x*% of the pre-drift level. Fix *x* in advance.
- **Cumulative excess error until recovery** — the recommended headline; captures depth × duration in one number.
- **Stability cost:** error increase on stationary stretches attributable to unnecessary adaptation.
- **Compute accounting:** total retrain-seconds, so "matched budget" comparisons are actually matched.

### Drift detection

- **Detection delay** (bins from the injected event to the alarm) — but *only reported at a matched false-alarm rate*, otherwise it is trivially gameable by lowering the threshold.
- **False alarms per stationary hour** (equivalently ARL₀). Calibrate thresholds to a common ARL₀ on clean stationary data before comparing anything.
- **Missed detection rate.**
- **Delay-vs-false-alarm curves** — the honest comparison, analogous to an ROC. A detector is a *family* of operating points, not a point.
- **And the metric that actually matters:** downstream forecast error of the adaptation policy each detector drives. A detector with beautiful ROC curves that triggers unhelpful retraining is useless.

### Efficiency

- Training time; incremental update time; inference latency per step; peak memory; model size.
- **Why this is not padding:** telemetry arrives every 10 s. A model that takes 30 s to update cannot be adapted online. Efficiency here is a *feasibility constraint*, not a nice-to-have, and it is what makes the equal-compute comparison in H3 meaningful.

### Reliability / uncertainty

- **PICP vs nominal**, and **mean interval width**, always reported together.
- **CRPS** as the single proper scoring rule.
- **Calibration under treatment:** coverage as a function of missingness rate; coverage over time across drift events.

### Cross-cutting requirements

- Chronological splits only. Never shuffle time series.
- ≥5 seeds; report variance; use paired tests over matched splits (a Diebold-Mariano-style test for forecast comparison, or simple paired bootstrap).
- **Report negative results.** Given the design, several hypotheses probably fail. A rigorous negative result — "graph structure did not help below N nodes", "triggered retraining tied with periodic" — is a genuine contribution and is far more publishable than an unconvincing positive one.

---

## 16. Research landscape

**Honesty note, and please take it seriously:** what follows is a map of research *areas* and well-established *method families*, written from general knowledge. It contains **no citations, and you should not cite anything on this basis.** Treat every claim below as a hypothesis about the literature that you must verify. Doing that verification — a proper survey with real papers, in the areas named — is a substantial part of Stage 0's remaining work and is not something I can do for you here. Search terms are given for each area.

### Established knowledge (settled, not contribution territory)

- **Network traffic is strongly autocorrelated, diurnal/weekly-seasonal, bursty, and often self-similar/long-range dependent.** This has been known since the 1990s. Do not "discover" it.
- **Naive and seasonal-naive forecasts are strong baselines for short horizons**, and a large fraction of published deep-learning forecasting gains shrink or vanish under careful baseline tuning. Take this as a warning about your own future results.
- **Classical statistical forecasting** — ARIMA/SARIMA, exponential smoothing / Holt-Winters, VAR, linear state-space models with Kalman filtering — is mature and well understood, including its native handling of missing observations.
- **Concept drift taxonomy and detection** — abrupt/gradual/incremental/recurring; detector families including CUSUM, Page-Hinkley, DDM/EDDM, ADWIN; the stability-plasticity tradeoff — is a mature subfield with textbook treatments.
- **Deep time-series forecasting architectures** — LSTM/GRU, temporal convolutional networks, and later families such as DeepAR and N-BEATS — are well studied.
- **Spatio-temporal graph forecasting** is well established, largely developed on *traffic (road) networks*: the DCRNN / STGCN / Graph-WaveNet family. **Note carefully: road-traffic forecasting is a different problem from computer-network forecasting** despite the shared word "traffic", and transferring results between them requires justification you should not skip.
- **Conformal prediction** provides distribution-free coverage guarantees under exchangeability.
- **Network emulation and simulation tooling** — Mininet/Containernet, ns-3, GNS3 — is mature and adequate for our purposes.

*Search terms:* `network traffic forecasting survey`, `self-similar network traffic`, `concept drift detection survey`, `spatio-temporal graph neural network traffic forecasting`, `conformal prediction time series`.

### Current research (active, crowded, competitive)

- **Deep and graph-based network traffic prediction**, including transformer variants. Crowded. Improvements are often small and contested.
- **Network digital twins** — building high-fidelity models of networks for what-if analysis. Heavy, systems-oriented, and its evaluation standards are still unsettled.
- **Network anomaly and intrusion detection.** Enormous literature, largely security-motivated. **Adjacent to us but not our problem** — see §17.
- **Time-series imputation with deep models** — the GRU-D / BRITS / SAITS lineage, and diffusion-based imputers. Active and improving.
- **Continual and online learning under drift** — replay, regularisation, dynamic architectures.
- **Uncertainty quantification for forecasting** — deep ensembles, quantile and distributional forecasting, and adaptive conformal methods for non-exchangeable data.
- **Learning-based network telemetry** — sketches, adaptive sampling, deciding *what* to measure under a budget. **This is the closest neighbour to your "is my observation sufficient?" sub-question, and you should survey it carefully before claiming anything.**

*Search terms:* `network digital twin survey`, `time series imputation deep learning`, `adaptive conformal inference distribution shift`, `continual learning concept drift`, `telemetry sampling budget network measurement`, `sketch-based network measurement`.

### Limitations that appear repeatedly (your opportunity)

These are the patterns I would expect you to find, and which you should verify and then cite:

1. **Complete-data assumption.** Forecasting work usually assumes clean, complete telemetry. Missing-data work usually assumes a stationary process. **The two are rarely studied jointly**, which is precisely your gap.
2. **MCAR-only missingness.** When missingness *is* simulated, it is typically uniform random, because that is trivial to implement. **Load-correlated (MNAR) missingness — the realistic case — is comparatively rarely isolated as a treatment.**
3. **Weak baselines.** Many results do not include a properly tuned seasonal-naive or a classical statistical model at matched budget.
4. **Public datasets are fixed recordings.** You cannot inject a controlled link failure into a historical trace, so causal claims about drift response are hard to make. **Your emulated testbed is a genuine methodological advantage here** — it buys you interventions and ground truth that trace-based work cannot have.
5. **Drift detection evaluated in isolation** from the downstream task, on detection metrics alone, rather than on the forecast quality the adaptation actually delivers.
6. **Adaptation compared against no adaptation** rather than against periodic retraining at matched compute.
7. **Reproducibility.** Non-public testbeds, unspecified splits, single seeds.

### What could make this project different — stated with appropriate modesty

**Do not claim novelty.** You have not done the survey yet, and there is a real chance that parts of this exist. What you can honestly say at this stage is that the following *combination* appears under-served, and that your contribution would most likely be **empirical and methodological rather than architectural**:

- A **reproducible benchmark and controlled testbed** where observability degradation and behavioural drift are *independently manipulable factors* over a single immutable ground-truth capture.
- A **factorial characterisation** of how model families degrade across the missingness-rate × mechanism × drift-type grid — including **crossover and breakdown points**, which are actionable engineering guidance.
- **Explicit measurement of the masquerade effect**: quantifying how much observability change is misread as behaviour change, per detector family.
- **A negative-results-welcome stance** on graph models and on adaptation triggers, with matched-budget comparisons.

Two of those are benchmarks and characterisations, not new methods. **That is fine.** For a student research project, a rigorous benchmark that changes what people believe is worth more than a marginal architecture that nobody reproduces.

### Open problems (genuinely unsolved — be humble here)

- Distinguishing sensor/observability failure from genuine system change, in general, is **not solved** and may be fundamentally ambiguous without side information. Your testbed gives you the side information (logs, redundant endpoint counters) that makes a *partial* answer possible. Do not oversell this.
- Formal guarantees for online learning under simultaneous non-stationarity and non-random missingness.
- Valid uncertainty quantification under distribution shift — conformal's exchangeability assumption is broken exactly when you need it most.
- Deciding what to measure under a budget, jointly with learning from what you measured (an active-sensing problem). **Attractive, and explicitly out of scope for now.**

---

## 17. Project boundaries

### This project IS

- A study of **short-horizon forecasting of link utilization** in a controlled, emulated network.
- A study of how that forecasting degrades under **deliberately and reproducibly injected observability degradation**.
- A study of how it degrades under **deliberately injected behavioural change**, and of the **interaction** between the two.
- A **comparative evaluation across model families**, from naive to structured, under matched budgets.
- A study of whether **drift detection and adaptation** measurably help, relative to honest baselines.
- A study of whether **uncertainty estimates stay trustworthy** under these conditions.
- A **reproducible experimental apparatus**: fixed captures, seeded masks, published configs.

### This project IS NOT

| Excluded | Why |
|---|---|
| **Generic anomaly detection** | Different problem (identify unusual points) with different metrics. Our question is *forecast reliability*, not outlier flagging. Drift ≠ anomaly, and conflating them is the fastest route to scope collapse. |
| **Cybersecurity / intrusion detection** | Adversarial threat models, attack datasets, and a completely different literature. A malicious actor is out of scope. |
| **Generic traffic prediction for its own sake** | Crowded and without our conditions, uninteresting. Prediction here is the *instrument*, not the goal. |
| **A network digital twin** | Digital twins aim at high-fidelity simulation of the whole network. We aim at forecasting one observable under degraded observation. Enormously larger scope and different evaluation standards. |
| **Autonomous network control / RL** | Closing the loop (acting on predictions to change the network) adds a control problem, a safety problem, and an evaluation problem. We stop at *prediction and confidence*. |
| **LLM-based network agents** | No defensible connection to the research question. Would be buzzword-driven. |
| **Real production network deployment** | We need interventions and ground truth. Production gives neither. |
| **Beating state-of-the-art forecast accuracy on public benchmarks** | Not our claim. Our claim is about *behaviour under degradation*, and chasing leaderboard numbers would actively distort the experimental design. |
| **Topology or routing prediction** | Different problem class (discrete/structural). Explicitly deferred. |
| **Packet-level or sub-second forecasting** | Different physics, and infeasible telemetry. Out of scope. |

### The scope test

Before adding anything, ask: **does this change what the answer to the primary research question is?** If the honest answer is "no, but it would look impressive," it is out. Apply this test especially hard to GNNs, transformers, and anything with "foundation model" in its name.
