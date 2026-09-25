# Stage 0 — Part C: The Methods Design Space

Covers Parts 9–13. Nothing here is a decision. Everything here is a set of options plus the experiment that would let us choose between them.

---

## 9. Why this project must not begin with a GNN

### The argument

1. **In time-series forecasting, naive baselines are shockingly strong.** Network traffic is highly autocorrelated and strongly diurnal. `ŷ_{t+1} = y_t` (persistence) is a formidable one-step competitor, and `ŷ_{t+1} = y_{t+1−P}` (seasonal naive, P = one day) is often better than published deep-learning results at longer horizons. If you start with a GNN you will get a number, feel good about it, and have **no idea whether it is good**, because you will have nothing to compare it to.

2. **A reviewer's first question is "what does a linear model do?"** If you cannot answer, the work is not evaluable. This is not pedantry; it is the difference between a result and a demo.

3. **The project's actual research question is comparative.** You are not asking "how low can MAE go?" You are asking "**how do different model families degrade under missingness and drift?**" That question is *meaningless* without the simple families in the comparison. The baselines are not a warm-up; **they are half your experimental result.**

4. **Simple models may win under exactly the conditions you are studying.** A Kalman filter handles missing observations *natively and optimally* under its assumptions — it just skips the update step and propagates uncertainty. A deep model must be told what to do with a gap. It is entirely plausible that your headline finding is "beyond ~40% MNAR missingness, a linear state-space model beats a GRU." **That would be a genuinely valuable result**, and you can only get it by building both.

5. **Scale.** A testbed with 10–20 nodes gives a graph with a few dozen edges. GNNs earn their keep on large graphs with shared structure and inductive transfer. On 20 nodes you can hand a flat model every neighbour's features as extra columns and it has the same information. **Structure in the architecture only pays when the structure is too large or too variable to encode as features** — and knowing whether that threshold is crossed is an experiment, not an assumption.

6. **Cost of debugging.** When a GNN underperforms, the cause could be the architecture, the graph construction, the normalisation, the imputation, the horizon, or a data bug. With a ladder, each rung isolates one source of difficulty.

### The baseline ladder as *families*, not specific models

Treat each rung as a **capability being added**, and require each rung to *earn* its place with a measured, tuned-budget-matched gain on held-out data. If a rung does not beat the one below it, **stop there and report that** — a well-supported negative result is a real contribution.

| Rung | Capability added | Representative members | What it tests |
|---|---|---|---|
| **B0** | None — memory of one step | Persistence `ŷ_{t+1}=y_t` | The floor. Any model that loses to this is broken. |
| **B0s** | Periodicity | Seasonal naive `ŷ_{t+1}=y_{t+1−P}` | Is there exploitable seasonality at all, and at what period? |
| **B1** | Smoothing / short memory | Moving average, EWMA, Holt-Winters | Is the signal mostly trend+noise? How much does denoising alone buy? |
| **B2** | Explicit linear temporal structure and a principled missing-data story | ARIMA/SARIMA, VAR, **linear state-space / Kalman filter** | Two distinct things: (a) does linear autoregression beat smoothing; (b) **how far does *principled* handling of missingness get you without any deep learning?** The Kalman rung is the most important one in the whole ladder for this project. |
| **B3** | Non-linearity, feature engineering, native missing handling | Ridge/Lasso on lag features; gradient-boosted trees (LightGBM/XGBoost) | Very strong, very fast to retrain — which makes it a **serious adaptation baseline**, not a strawman. Tree ensembles handle NaN natively, which is a genuine advantage here. |
| **B4** | Learned temporal representation, multivariate | Small GRU/LSTM, temporal CNN (TCN), or a lightweight attention model | Does a learned representation beat engineered lags at this data scale? |
| **B5** | Explicit relational/spatial structure | Spatio-temporal graph models (the DCRNN / STGCN / Graph-WaveNet family) | Does *architectural* structure beat *feature-encoded* structure? |

### Rules that make the ladder a valid experiment

These matter more than the model choices:

- **Identical inputs, identical windows, identical splits** for every rung. Chronological splits only — no shuffling, ever.
- **Identical missing-data handling across rungs**, unless the missing-data handling *is* the treatment, in which case vary it as a labelled factor. Otherwise you are comparing imputers and calling it a comparison of forecasters.
- **Matched tuning budget.** Report the number of hyperparameter trials per rung. "My GRU beat ARIMA" after 200 GRU trials and 1 ARIMA fit is not a result.
- **Multiple seeds** and report variance. A 2% MAE difference with 5% seed-to-seed spread is nothing.
- **Report skill relative to B0s**, not raw MAE. Raw MAE is incomparable across links, missingness levels, and time periods.

---

## 10. Temporal graphs — what they are and when they're pointless

### Graph representation of a network

A graph **G = (V, E)**. The choices:

- **Nodes V** could be: physical devices (routers/switches); interfaces; hosts; subnets/prefixes; or — the unintuitive but often better choice — **links themselves** (the line graph), when your target is a per-link quantity.
- **Edges E** could be: physical links; routing adjacencies; or **observed communication** (an edge exists if traffic was seen between the endpoints). These give *completely different graphs*. The physical graph is fixed and sparse; the communication graph is dense, weighted, and changes every interval.
- **Node attributes:** recent utilization history, device CPU, port count, role (leaf/spine/host), capacity.
- **Edge attributes:** capacity, current utilization, latency, loss, queue depth, administrative weight, up/down status.

**What changes over time:** attributes change every bin; the communication-graph *edge set* changes every bin; the physical edge set changes only on failure or reconfiguration. These three timescales are why a "temporal graph" is not one thing.

### Temporal graph = a sequence of snapshots

Discrete-time formulation: G_1, G_2, …, G_T, with G_t = (V, E_t, X_t, W_t) — a fixed node set, a time-varying edge set, time-varying node features X_t and edge features W_t. (There is also a continuous-time event-stream formulation; ignore it for now — snapshots match our binned telemetry naturally.)

### Your example, worked

```
t1:  A → B,  A → C
t2:  A → B,  A → C,  A → D
```

**As a flat feature table**, you would have columns like `bytes_A_B`, `bytes_A_C`, `bytes_A_D`. At t1, `bytes_A_D` = 0. At t2 it is positive. A flat model sees a column change from 0 to nonzero — **indistinguishable from any other feature changing value.** It has no representation of the fact that a *new relationship came into existence*.

What the graph adds:
1. **The edge set is itself data.** "|E| grew from 2 to 3" and "A's out-degree grew" are first-class observations. In a flat table they are not represented at all unless you hand-engineer them (and if you do hand-engineer them, you have just done by hand what the graph does structurally — which is itself an informative comparison to run).
2. **Permutation equivariance and parameter sharing.** A GNN learns one function "aggregate from neighbours" applied at every node, instead of a separate weight per column. With many nodes, that is a huge reduction in parameters and a big win in sample efficiency.
3. **Inductive generalisation to unseen structure.** A flat model has a fixed input width — a new node D that was never in training has *no column*, and the model cannot accept it at all without retraining. A GNN can process a graph it has never seen, because it learned a local rule, not a global layout. **This is the strongest argument for a graph model in our specific project**, because "topology changes" is one of your listed perturbations.
4. **Locality as an inductive bias.** Traffic on a link is most influenced by adjacent links. A GNN encodes that; a flat model must learn it from data.
5. **Structural features come for free** — degree, centrality, path existence, connected components.

### Where a graph is NOT necessary — state this honestly

- **Small, fixed topology.** With ~20 links that never change, give a flat multivariate model all links' lags as columns. It has *strictly the same information*. The GNN's advantages (sharing, inductive transfer) have nothing to bite on, and you pay complexity for nothing.
- **Weak spatial coupling.** If links are largely independent, per-link univariate models will match anything fancier. **Measure this first**: compute the cross-correlation matrix of link utilizations. If off-diagonal correlations are near zero, a graph model cannot help, and you will have saved yourself weeks.
- **When the graph you have is wrong.** Under partial topology information — one of our central conditions! — a GNN is propagating information along edges that may not exist. **A graph model can be actively worse than a flat model when the structure is uncertain.** This is an excellent, testable, slightly counterintuitive hypothesis for us.
- **When the target is aggregate.** Predicting total network throughput needs no per-node structure.
- **When a flat model can be given neighbour features.** This is the control condition that makes the comparison honest: *flat model + explicit neighbour-lag columns* vs *GNN*. If the GNN does not beat that, the gain was information, not architecture.

> **The decision rule we will adopt:** a graph model enters the ladder only when we can show (a) measurable spatial correlation, and (b) that a flat model with neighbour features does *not* capture it, or (c) that we need inductive transfer to topologies unseen in training. Otherwise it stays out, and we say why.

---

## 11. Change detection — the design space

The question: *"has behaviour changed enough that the current model is no longer reliable?"* Note that phrasing already commits to something useful — **we care about changes that hurt the model, not all changes.** A distribution can shift in ways the model is invariant to.

### Three families

**(a) Error-based / performance monitoring.** Watch the model's own residuals; declare drift when they degrade.
- Members: CUSUM and Page-Hinkley on residuals; DDM/EDDM; ADWIN (adaptive windowing with a statistical guarantee).
- **Pro:** directly measures the thing you care about — model reliability. Low false alarms on harmless covariate shift.
- **Con:** needs ground-truth targets. *In forecasting this is nearly free* — the truth arrives one horizon later — which makes this family far more viable here than in classification settings. **Con that matters for us:** if the *target* is also missing, the residual stream itself becomes intermittent.
- **Detects:** concept drift (P(Y|X)). **Misses:** covariate shift that has not yet hurt performance, i.e. it is inherently *reactive*.

**(b) Input-distribution monitoring.** Compare the recent input window to a reference window.
- Members: two-sample tests (KS per feature, Maximum Mean Discrepancy for multivariate), Population Stability Index, density-ratio estimation, a domain classifier trained to tell recent-from-reference apart.
- **Pro:** unsupervised, no labels, can detect change *before* error rises.
- **Con:** flags shifts the model does not care about → false alarms. And — **critically for us** — **this family is the one that breaks under missingness.** Masking values *changes the input distribution by construction*. An MMD test between a 0%-missing reference and a 40%-missing recent window will fire loudly even on a perfectly stationary network. **This is the masquerade effect, and it is directly measurable. Experiment: hold behaviour fixed, sweep missingness, count false alarms per detector family.** I expect this to be one of the cleanest results in the project.

**(c) Representation / embedding drift.** Monitor the distribution of a model's internal representations.
- Members: distance between embedding distributions, reconstruction error of an autoencoder, feature-attribution drift.
- **Pro:** captures multivariate structure compactly; model-aware.
- **Con:** requires a model with representations (rules out B0–B3); harder to interpret; the representation itself changes when you adapt, so the reference keeps moving.

### Dimensions we must decide experimentally

1. **Reference window:** fixed initial window, sliding, or a curated "known-good" reference?
2. **Test window size:** small = fast detection, more false alarms; large = the opposite. This is the fundamental tradeoff and it has no universally right answer.
3. **Threshold calibration:** set from a target false-alarm rate (an ARL₀ — average run length under no change) measured on a stationary hold-out. **Do this empirically per detector.** Comparing detectors at different operating points is meaningless; you must compare **detection delay at matched false-alarm rate**, which is an ROC-style comparison, not a single number.
4. **Missingness-awareness:** does the detector take the mask as an explicit input, or is it blind to it? **This is our key treatment variable.** A detector conditioned on the observed-value subset, or one that tests only the *observed* marginals, may be robust where a naive one is not.
5. **Does it localise?** "Something changed" vs "link L7's relationship to L2 changed." Localisation is far more useful operationally and is a natural place for structure to help.
6. **Severity, not just a binary.** Drift magnitude should probably drive *how much* to adapt.

**We will not pick a winner now.** We will implement at least one from each family and compare on: detection delay (bins), false alarms per stationary hour, missed detections, and — the one that actually matters — **downstream forecast error of the adaptation policy each detector drives.** A detector is only as good as the adaptation it triggers.

---

## 12. Adaptation — the design space

"Adapt the model" has at least eight meanings, and they differ enormously in cost and risk. The governing tradeoff is **stability vs plasticity**: adapt too slowly and you stay wrong; adapt too fast and you destroy good knowledge on noise (catastrophic forgetting).

| Strategy | What it does | Advantages | Disadvantages |
|---|---|---|---|
| **Full retrain from scratch** | Refit on a window of recent data | Simple; no stale parameters; the obvious correctness reference | Expensive; discards all prior knowledge; needs enough post-drift data to be worth it |
| **Sliding/expanding window retrain** | Same, with a policy on which data to keep | The window length becomes a tunable stability/plasticity knob | Choosing the window is itself a hard problem; a fixed window is wrong for both abrupt and gradual drift |
| **Fine-tuning** | Warm-start from current weights, few steps on recent data | Cheap; retains prior knowledge | Can catastrophically forget; can also fail to move far enough if drift is severe |
| **Partial / modular update** | Freeze the encoder, retrain only the head (or only normalisation statistics) | Very cheap; targeted; preserves learned representations | Only works if the drift is confined to the part you retrain — an assumption you must test, not assert |
| **Online / incremental learning** | Update on every sample or mini-batch as it arrives | No trigger needed; continuous tracking; handles gradual drift gracefully | Learning-rate sensitive; noisy; can drift into degeneracy; hard to roll back |
| **Recursive estimation** | Recursive least squares, or Kalman parameter update | Principled, cheap, has a built-in forgetting factor and native uncertainty | Restricted to models with the right structure (mostly linear) |
| **Model switching / model pool** | Keep several trained models, activate the best for the current regime | **Excellent for recurring drift** — remembers the nightly backup instead of relearning it every night | Memory grows; needs a regime-identification mechanism; cold start on genuinely novel regimes |
| **Dynamic ensembling** | Keep many models, reweight continuously (e.g. exponentially-weighted experts) | Smooth, no hard trigger, strong theoretical regret guarantees, degrades gracefully | Higher inference cost; can be sluggish if weights adapt slowly |

### The trigger dimension, which is orthogonal

- **Always-on** (online learning) — no detector needed.
- **Periodic / blind** (retrain every N hours) — **the baseline everyone forgets and which frequently wins.**
- **Triggered** (retrain when the detector fires) — the interesting case, and the only one that justifies building a detector at all.
- **Severity-scaled** — adapt in proportion to detected drift magnitude.

> **The comparison that decides the project's second hypothesis:** triggered adaptation must be compared against **periodic retraining at equal total compute.** If drift-triggered retraining uses 12 retrains and periodic uses 12 retrains and they tie, the detector added nothing — and you should say so. Most papers that claim adaptation wins are quietly comparing against *no* adaptation, which is a rigged fight. Do not do that.

### Metrics adaptation needs that point-forecast metrics don't give you

- **Recovery time:** bins from the drift onset until rolling error returns within *x*% of its pre-drift level.
- **Cumulative excess error** (regret-like): the area between the post-drift error curve and the pre-drift baseline, integrated until recovery. **This is the better headline metric** — it captures both how bad the degradation was and how long it lasted, in one number.
- **Stability cost:** error increase on *stationary* stretches caused by unnecessary adaptation. Adaptation is not free, and this measures the price.

---

## 13. Uncertainty

### Why it matters here, concretely

> Prediction A: latency 40 ms, high confidence.
> Prediction B: latency 70 ms, low confidence.

An operator does different things with these. With A they can safely leave capacity alone. With B, the *right* action may be to provision headroom precisely *because* the estimate is unreliable, or to go collect better telemetry. **A point forecast conveys none of this.** And a system whose whole premise is "observations are sometimes inadequate" is incoherent if it cannot say *when* they were inadequate. Uncertainty is not a nice-to-have in this project; it is arguably the main output.

### The decomposition that matters

- **Aleatoric uncertainty** — irreducible randomness in the process. More data does not help. Example: the inherent burstiness of packet arrivals. It should be roughly *constant* for a given regime.
- **Epistemic uncertainty** — the model's ignorance. More or better data *does* help. Example: a topology the model has never seen; a 5-minute gap in telemetry; a brand-new application.

**Every condition in this project's title produces epistemic uncertainty.** Missing telemetry, topology change, distribution shift, unseen behaviour — all of them mean "the model is being asked about a region it does not know." So a well-behaved epistemic estimate should *rise* under exactly the conditions we inject. That gives us a strong, falsifiable prediction: **epistemic uncertainty should increase with missingness rate and spike at drift onset.** If it doesn't, the uncertainty estimator is broken — and testing that is a real experiment.

It also suggests something better: **uncertainty may itself be a drift signal**, cheaper and earlier than a dedicated detector. Worth testing directly.

### Approaches (survey only — no commitment)

| Approach | Idea | Pros | Cons |
|---|---|---|---|
| **Quantile regression** | Train to predict quantiles via pinball loss | Cheap; distribution-free; gives intervals directly | Quantiles can cross; mostly captures aleatoric uncertainty |
| **Heteroscedastic output head** | Predict mean and variance; optimise Gaussian NLL | Simple; input-dependent noise | Assumes a Gaussian; captures aleatoric, not epistemic; can be unstable to train |
| **Deep ensembles** | Train *M* models, use their spread | Strong empirical baseline; captures epistemic well | M× training and inference cost |
| **MC dropout** | Dropout at inference, sample repeatedly | Cheap to add | Approximate; quality depends heavily on the dropout rate; often poorly calibrated |
| **Bayesian last layer / Laplace** | Full posterior on the final layer only | Much cheaper than full Bayesian NN; principled | Only the last layer is Bayesian |
| **Conformal prediction** | Use held-out residual quantiles to build intervals with finite-sample coverage guarantees | **Distribution-free, model-agnostic — wraps any rung of our ladder, including B0** | **Assumes exchangeability, which drift breaks by definition.** Needs adaptive variants (e.g. adaptive conformal inference) for the non-stationary case |
| **Kalman filter posterior** | The filter maintains a covariance natively | Principled; **variance grows automatically during missing observations** — exactly the behaviour we want, for free | Linear-Gaussian assumptions |

> Note the pleasing symmetry: the two methods that handle *missingness* most gracefully (Kalman filtering, conformal prediction) are also the two that give uncertainty most cheaply, and neither is a deep model. That is a strong hint about where the honest baselines in this project are, and another reason not to start at B5.

### Evaluating uncertainty

- **PICP** (prediction-interval coverage probability) vs the nominal level — does a 90% interval contain the truth 90% of the time?
- **Mean interval width** — reported *alongside* coverage, always. An infinitely wide interval has perfect coverage and zero value. **Neither number means anything alone.**
- **CRPS** (continuous ranked probability score) — a proper scoring rule for the whole predictive distribution; the single best summary metric.
- **Calibration under treatment** — the actually novel measurement: plot coverage as a function of missingness rate, and coverage over time across a drift event.
