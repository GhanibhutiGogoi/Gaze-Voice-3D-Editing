# GazeVoice 2D vs 3D study — metric formulas and worked definitions

**26 December 2026.** This is the “how exactly is it computed” companion to `GazeVoice_Study2_Variable_Dictionary.md`.

## 0. Notation

- Participant `i` = 1…24. Condition `c(i)` ∈ {2D, 3D}; 12 participants per condition.
- Room `r` ∈ {1, 2, 3}.
- Task type `k` ∈ {1=Resize, 2=Recolour, 3=Move, 4=Add prop}.
- Goal `g` = one independently checked required change within a task (for example, “rotate the middle vase 90°” and “scale the middle vase 1.5×” are two goals of Task 1).
- `G(i,r,k)` = number of required goals for that participant × room × task (from the frozen task specification).
- `y(i,r,k,g) ∈ {0,1}` = 1 if goal `g` was verified correct within tolerance.
- `N_started` = number of trials actually started (task revealed and attempt begun). Trials not run are reported separately and are **not** counted as failures.

The maximum trial table is 24 participants × 3 rooms × 4 tasks = **288 trials**. The primary analysis collapses the three rooms for each participant × task (see §7).

---

## 1. Task success and goal accuracy

### 1.1 Goal success count and goal accuracy

```
goal_success_count(i,r,k) = Σ_g y(i,r,k,g)          over g = 1…G(i,r,k)
goal_accuracy(i,r,k)      = goal_success_count(i,r,k) / G(i,r,k)     ∈ [0,1]
```

Report as a percentage if you like: `100 × goal_accuracy`.

### 1.2 Task success (all-or-nothing)

```
task_success(i,r,k) = 1  if  goal_success_count(i,r,k) = G(i,r,k)
                          AND unintended_change_count(i,r,k) = 0
                          AND the task finished within time_limit
                       0  otherwise
                       NA if the task was not run
```

“No unintended change” includes edits to any non-target object/part. The time limit and exact tolerances come from the frozen task specification.

### 1.3 Rates over trials

For a condition c (or a task k within condition c):

```
task_success_rate(c) = [Σ_{i:c(i)=c} Σ_r Σ_k task_success(i,r,k)] / N_started(c)
```

If you want a per-task rate, restrict the numerator and denominator to that `k`. If you want a participant-level rate:

```
task_success_rate_i = [Σ_r Σ_k task_success(i,r,k)] / N_started_i
task_success_rate(c) = (1/12) Σ_{i:c(i)=c} task_success_rate_i   (all participants have the same number of trials)
```

**Define the denominator in the paper.** I recommend the trial-level rate above, with not-run trials reported separately. Do not silently count a not-run trial as a failure.

### 1.4 Goal accuracy — two ways to summarise

**Per-trial mean (recommended primary):** average the trial-level `goal_accuracy` over the three rooms for each participant × task. This gives every task type equal weight and works even when tasks have different numbers of goals.

```
GA(i,k) = (1/3) Σ_r goal_accuracy(i,r,k)
GA(c,k) = (1/12) Σ_{i:c(i)=c} GA(i,k)
```

**Pooled / micro average (report as secondary):**

```
GA_pooled(c) = Σ_{i:c} Σ_r Σ_k goal_success_count(i,r,k) / Σ_{i:c} Σ_r Σ_k G(i,r,k)
```

Why both? `GA_pooled` weights tasks with more goals more heavily; `GA(i,k)` gives each task type equal weight. State which is primary. I recommend the equal-weight per-task mean.

### 1.5 Worked example — Task 1 in Room 1

Task 1 has two required goals: rotate the middle vase 90° and make it 1.5× taller.

Participant P01: rotate correct `1`, scale wrong `0`; both neighbours untouched; within the time limit.

```
goal_total          = 2
goal_success_count  = 1
goal_accuracy       = 1/2 = 0.50 (50%)
task_success        = 0  (not all goals correct)
```

If P01 later succeeds in Rooms 2 and 3:

```
P01, Task 1 success = (0 + 1 + 1)/3 = 0.667
P01, Task 1 goal accuracy = (0.50 + 1.00 + 1.00)/3 = 0.833
```

The “two changes” task is therefore **not scored twice as harshly**: goal accuracy shows partial progress and task success still requires the complete result.

### 1.6 Partial success and first attempt

```
partial_success = 1 if 0 < goal_accuracy < 1, else 0
first_attempt_success = 1 if the first attempt satisfied all goals with no error, else 0   (optional)
```

### 1.7 What people usually call “completion rate”

“Completion rate” has two common meanings. State which you mean:

- **trial task-success rate** = `task_success` / `N_started` (defined above);
- **participant completion rate** = number of participants who completed all assigned trials ÷ number who enrolled (or started).

If a participant withdraws or a trial is not run, report it separately — do not fold it into `task_success = 0` unless you state that convention. I would use the label **task success rate** rather than the ambiguous “completion rate”.

```
timeout_rate(c) = # trials with completion_status = failure_timeout / N_started(c)
```

---

## 2. Completion time

For a trial that ends in success:

```
completion_time_s(i,r,k) = (trial_end_ts − trial_start_ts) / 1000
```

`trial_start_ts` = the moment the task card/prompt is revealed (or the first interaction begins — write down which one and keep it fixed for all participants/tasks). `trial_end_ts` = the moment the final state is verified correct.

**If the trial times out**, do not record it as a successful completion time. Record `completion_status = failure_timeout` and the time limit (e.g. `time_limit_s`). Report the timeout rate separately. If you need a summary for survival models, use the timeout as a censored observation; do not silently put the cap into the successful-time mean.

Summaries (report by condition and task):

```
mean   = (1/n) Σ x_j
SD     = sqrt( Σ(x_j − mean)^2 / (n−1) )
median = middle value of the sorted x_j  (mean of the two middle values for even n)
Q1, Q3 = 25th and 75th percentiles; IQR = Q3 − Q1
95% CI of mean ≈ mean ± t_{0.975, n−1} × SD/√n
```

For skewed completion times use **median [IQR]**, not mean±SD. If you want an effect size for a condition difference: Hodges–Lehmann estimate or difference in medians with bootstrap CI; normal-theory d only if the distribution justifies it.

Optional, only if your logs support it:

```
active_user_time_s = sum of intervals where the participant was interacting
ai_wait_time_s     = sum of intervals waiting for the system
total_time_s       = (room end − room start) = active + wait + reading / transitions
```

Label these as secondary and state how each interval was defined.

---

## 3. Error metrics

The word “error rate” is ambiguous; use the three separate definitions below.

### 3.1 Wrong-object edits

```
wrong_object_edit(i,r,k)       = 1 if any edit was applied to a non-target object/part, else 0
wrong_object_edit_count(i,r,k) = number of non-target objects/parts that were edited (0, 1, 2 …)
```

Condition/task summaries:

```
wrong_object_edit_rate(c,k) = (# trials with wrong_object_edit = 1) / N_started(c,k)
wrong_object_edits_per_trial(c,k) = [Σ wrong_object_edit_count] / N_started(c,k)
```

Report both. An example: if 18 of 144 started trials have a wrong-object edit, the wrong-object-edit rate is 18/144 = 12.5%.

### 3.2 Unintended changes

```
unintended_change_count(i,r,k) = number of non-target objects/parts changed in any way
unintended_change_rate(c,k)    = # trials with unintended_change_count ≥ 1 / N_started
```

This includes spill-over even if the intended target also ended up correct.

### 3.3 Other error events (optional; only if you log them)

Examples: wrong attribute/value, wrong operation, missing goal. Define each count; do not call any of them “the error rate” without a denominator.

```
error_events_per_task(c) = [Σ all defined error events] / N_started(c)
goal_failure_rate(c)     = 1 − goal_accuracy(c)    (state this is a complement, not an independent measure)
```

---

## 4. Action / control metrics

Per trial you have non-negative counts: `undo_count`, `spoken_stop_count`, `retry_count`, `repair_count`, `rescue`, `technical_failure`.

```
undo_rate(c)         = [Σ undo_count] / N_started(c)           (undos per started trial)
undo_any_rate(c)     = # trials with undo_count ≥ 1 / N_started(c)
stop_rate(c)         = [Σ spoken_stop_count] / N_started(c)
stop_any_rate(c)     = # trials with spoken_stop_count ≥ 1 / N_started(c)
retry_rate(c)        = # trials with retry_count ≥ 1 / N_started(c)
rescue_rate(c)       = # trials with rescue = 1 / N_started(c)
technical_failure_rate(c) = # trials with technical_failure = 1 / N_started(c)
```

Because undo and stop counts are usually zero-inflated: report the total count, the mean per trial, the % of trials with at least one, and the median (IQR) for trials that had one. Do not report only a mean.

Optional:

```
first_attempt_success_rate(c) = # first_attempt_success = 1 / N_started(c)
```

`repair_count` counts user repair actions after an error; `rescue` marks researcher help/answer; keep them distinct.

---

## 5. Questionnaire scale scoring

### 5.1 SUS (10 items, 1–5)

For participant `i`, room `r`, with item response `x_j`:

```
SUS(i,r) = 2.5 × [ Σ_{j∈{1,3,5,7,9}} (x_j − 1) + Σ_{j∈{2,4,6,8,10}} (5 − x_j) ]
```

Range 0–100. If any item is missing, the total is **NA** (do not average the answered items). Per-room scores exist (one per participant × room); report all three and the per-participant mean over rooms.

### 5.2 Raw NASA-TLX (six subscales, 0–100)

```
RTLX(i,r) = [T1 + T2 + T3 + T4 + T5 + T6] / 6
```

Use the unweighted mean; do not use the pairwise-comparison weights. Higher = worse on all six as administered (T4 is worded “0 = perfect, 100 = failure”); report meaning clearly. Report the six subscales separately as well.

### 5.3 UEQ-S (8 items, 1–7)

First convert to the official −3…+3 direction:

```
u_j = x_j − 4
```

(Check that a higher `u_j` means the positive adjective on the right of the form.)

```
UEQ_pragmatic(i,r) = (u_1 + u_2 + u_3 + u_4) / 4
UEQ_hedonic(i,r)   = (u_5 + u_6 + u_7 + u_8) / 4
UEQ_overall(i,r)   = (u_1 + … + u_8) / 8
```

### 5.4 Single items

Comfort `C1`, overall experience `C2`, perceived control `E3`, helpfulness `E1`, reuse intention `E2`, task difficulty `TQ1`, confidence `TQ2` are each one 1–7 integer. Report them individually as median (IQR) and by condition; do not add them into a “total”.

### 5.5 Aggregating survey scores

Per participant, average the per-room scale scores across the three rooms (if all have the same completion):

```
SUS_i = (SUS(i,1)+SUS(i,2)+SUS(i,3)) / 3
SUS_condition = (1/12) Σ_{i:c(i)=c} SUS_i
```

Same pattern for TLX, UEQ-S, comfort, etc. When comparing conditions, use these participant-level means (independent between-subject observations), not the 36 room-level observations as if independent.

---

## 6. Descriptive statistics and simple comparisons

```
mean, median, SD, IQR, min, max, and n
```

Report these separately for each condition and each task.** For a proportion, report `k/n` and its 95% Wilson interval** rather than only a p-value. For a condition difference:

- continuous: difference in means or medians with 95% CI; effect size `d = (mean_3D − mean_2D)/pooled SD` if appropriate;
- binary: risk difference in success rates (with CI), or odds ratio;
- with only 12 participants per condition, treat all inferential tests as exploratory and do not over-interpret p ≈ .05.

## 7. Primary analysis data set (the key aggregation)

Do **not** put 288 trial rows into an ordinary independent-samples test. Build a participant × task table first:

```
SUCCESS(i,k) = (1/3) Σ_r task_success(i,r,k)             ∈ {0,1/3,2/3,1}
GOAL(i,k)    = (1/3) Σ_r goal_accuracy(i,r,k)            ∈ [0,1]
TIME(i,k)    = median_r [completion_time_s(i,r,k) | success]  (or mean if pre-specified)
WRONG(i,k)   = (1/3) Σ_r wrong_object_edit_count(i,r,k)
```

Then a 2 × 4 mixed design with condition between-subjects and task type within-subject. With the aligned-rank transform or non-parametric approach where normal assumptions fail:

```
Y(i,k) = μ + C(i) + Task(k) + C(i)×Task(k) + b_i + e(i,k)
```

where `b_i` is a random participant effect. For binary success a logistic mixed model with a random participant intercept is equivalent in spirit (`logit P(y=1) = … + b_i`). **Room** is a counterbalanced blocking factor; include `room_order` as a covariate or examine as a robustness check: do not make it a primary effect. If a room has unequal workload (extra required changes), do not compare room means directly — use goal-level scoring and equal-weight task means as above.

For the per-room questionnaire the analogous model is a repeated-measures model over the three rooms (if you report it at all); the condition comparison can use the participant-level mean across rooms.

## 8. Small worked computation summary

Suppose 24 participants, four task types, three rooms (288 trials), all started.

- Task success count = 210 → `task_success_rate = 210/288 = 0.729` (72.9%).
- Wrong-object-edit trials = 19 → `wrong_object_edit_rate = 19/288 = 0.066` (6.6%). Mean wrong objects per trial = 23/288 = 0.080.
- Goal total across all trials = 720; successful goals = 590 → pooled goal accuracy = 590/720 = 0.819 (81.9%).
- Participant P01, Task 1 across three rooms: successes 0,1,1 → `SUCCESS(P01,1)=0.667`; goal accuracy 0.50,1,1 → `GOAL(P01,1)=0.833`.
- SUS: item responses `[4,2,5,1,5,2,5,1,4,2]` → odd items 4,5,5,5,4 → (3+4+4+4+3)=18; even items 2,1,2,1,2 → (3+4+3+4+3)=17; total 2.5×(18+17)=87.5. Always use the formula, not a quick average of raw items.

Keep all raw item and trial data; compute these derived values with a script and keep that script in the repo.
