# GazeVoice 2D vs 3D study — variable dictionary and measurement plan

**26 December 2026.** Current design: **24 participants, 12 in 2D and 12 in 3D, between-subjects; same four task types in three rooms; one condition per participant.**

The four task types are **1 Resize, 2 Recolour, 3 Move, 4 Add prop**. Every participant does every task type in each room, so the full crossing is **participant × room (1–3) × task type (1–4) = up to 12 trials per participant, 288 trials in total**. Define every variable on this trial table first, then aggregate.

---

## 1. Design and identifier variables

| Variable | Values / coding | Level | Note |
|---|---|---|---|
| `participant_id` | `P002`…`P024` (never names) | participant | Use the same ID on all forms |
| `condition` | `2D` / `3D` | participant, between | 12 per group; one condition per participant |
| `room_id` | `1` / `2` / `3` | within | Room 1 = Layout A, Room 2 = Layout B (rotated), Room 3 = Layout C (rotated) |
| `layout` | `A` / `B` / `C` | within | corresponds to room 1/2/3 |
| `task_id` | `1` Resize · `2` Recolour · `3` Move · `4` Add prop | within | the same task type appears in all rooms |
| `room_order` | `1`, `2`, `3` (position in the session) | within | e.g. room 3 was experienced first → `room_order = 1` |
| `room_sequence` | e.g. `1-2-3`, `2-1-3`, … | participant | the permutation actually used; use for counterbalancing checks |
| `task_order_index` | 1–4 | within | record the actual order; the screenshot suggests fixed order 1→2→3→4 |
| `trial_index` | 1–12 | within | chronological trial number, 1 = first trial of the session |
| `session_date`, `start_time`, `end_time` | date/time | session | record any interruption or break |
| `session_duration_min` | minutes | session | check it against the 30–40 min recruitment claim |
| `experimenter_id`, `observer_id` | code | session | who ran / scored |
| `build_version`, `scene_version` | text/version | session | freeze before data collection |
| `device_2d` | monitor model / resolution / mouse+keyboard etc. | session | record what the 2D condition actually uses |
| `device_3d` | headset model / controller / PC | session | record exact hardware and software |

---

## 2. Participant background (ask once; **not** an analysis grouping)

These are measured/descriptive variables. The current decision is that **everybody is treated as a new user** — do not label “expert/novice”, and do not run experience-group comparisons. If you later want to explore experience, pre-register it as an exploratory covariate; otherwise just report the distributions.

| Variable | Values / coding |
|---|---|
| `age` | years (protocol inclusion 18–40) |
| `first_language` | text |
| `glasses_contacts` | none / glasses / contacts |
| `vr_uses` | 0 / 1–5 / 6+ |
| `vr_familiarity` | 0–5 |
| `unity_hours_total` | 0 / <2 / 2–20 / 20+ plus exact hours |
| `unity_hours_6mo` | hours |
| `independent_project_6mo` | yes/no |
| `used_3d_tool` | yes/no |
| `editing_2d_experience` | no / occasional / regular + years |
| `genai_frequency` | 0 never · 1 1–2 days/wk · 2 3–4 days/wk · 3 5–7 days/wk |
| `voice_assistant_frequency` | never / rarely / monthly / weekly / daily |
| `prior_vr_discomfort` | 0–10 (NA if never used VR) |
| `gender` | optional — not in v3 yet; the ethics protocol ticks “Males/Females”, so add if required |
| `recruitment_source` | e.g. WeChat post, mailing list, friend |
| `consent_written`, `consent_audio`, `consent_quote` | yes/no each |

---

## 3. Objective performance variables — the four from the screenshot

The screenshot names four objective performance numbers. Record all four **on every trial**.

### 3.1 Task Completion Time

| Variable | Definition / coding |
|---|---|
| `trial_start_ts`, `trial_end_ts` | timestamps: start at task reveal/first prompt; end when the task is verified finished |
| `completion_time_s` | `trial_end_ts − trial_start_ts` in seconds, up to the time limit; **for a timeout, store the time limit and set `completion_status = timeout`; do not present it as a successful completion time** |
| `time_limit_s` | the cap fixed for every participant/task; record it. Confirm the current value — the 90 s cap came from the old 30-min plan |
| `timeout` | 0/1 — hit the cap without success |
| `completion_status` | `success` / `failure_timeout` / `participant_stop` / `technical_failure` / `not_run` / `other` |
| `active_user_time_s` | optional, from logs: time the participant was actually interacting, excluding AI wait |
| `ai_wait_time_s` | optional, from logs: time waiting for the system/model. Label clearly as optional/secondary |

Note: the screenshot's definition is “seconds from card reveal to finished edit”; use this as the primary time definition. If a task is unrevealed or never started, mark **not run**, not failure.

### 3.2 Goal Accuracy

Score **elemental goals**, not a vague “task done” impression. A task can contain several required changes (e.g. Resize: rotate the middle object 90° **and** scale it 1.5×; Recolour: three cushions **plus** the frame; Move: two chairs; Add prop: create and place the object, etc.).

| Variable | Definition / coding |
|---|---|
| `goal_total` | number of independently checkable required goals for that task in that room (from the frozen task spec) |
| `goal_success_count` | number of those goals that were verified correct |
| `goal_accuracy` | `goal_success_count / goal_total` — 0–1 (report as %, e.g. 2/2 = 100%, 1/2 = 50%) |
| `task_success` | **1** only if all required goals are correct within tolerance and no unintended non-target change occurred (and within the time limit); otherwise **0**; `NA` if not run |
| `partial_success` | 1 if `0 < goal_accuracy < 1` (also report the goal breakdown) |
| `first_attempt_success` | optional: 1 if the first command attempts/elements did not leave an error after executing; else 0 |

Examples of goal-level checks (use the frozen per-room task spec for the exact numbers):

- Task 1 Resize: rotation correct (0/1) · scale correct (0/1) · only the middle target changed.
- Task 2 Recolour: each cushion correct · frame correct · no other material changed.
- Task 3 Move: each chair final position and facing correct · other chairs untouched.
- Task 4 Add prop: required object created · correct location on the desk (resting, no clipping/floating).

If one task has two changes and another has one, counting **goal-level** results is how you avoid making “more changes” count as “bigger failure”. Also report the all-or-nothing `task_success`.

### 3.3 Wrong-Object Edits

| Variable | Definition / coding |
|---|---|
| `wrong_object_edit` | 1 if an **edit** (not just a glance/selection) was applied to an object or part other than the intended target; else 0 |
| `wrong_object_edit_count` | number of wrong objects/parts edited in this trial (0, 1, 2 …) |
| `unintended_change_count` | number of **non-target** objects/parts changed, any kind (includes spill-over; even if the intended target also succeeded) |
| `wrong_attribute_or_value` | optional: wrong colour/angle/size/position outside tolerance — count separately |
| `error_events_total` | optional sum of the error events you define; always state its components |

Report both “**% of trials with ≥1 wrong-object edit**” and “**wrong-object edits per trial**”. Do not collapse “wrong object”, “wrong attribute” and “forgot a change” into one undefined “error rate”.

### 3.4 Undos & Spoken Stops

| Variable | Definition / coding |
|---|---|
| `undo_count` | number of undo actions during this trial (Ctrl+Z / spoken Undo / menu — record which if relevant) |
| `spoken_stop_count` | number of spoken “stop” commands during this trial (if the condition has a spoken stop; otherwise `NA`) |
| `retry_count` | number of additional attempts after the first attempt |
| `repair_count` | number of user repair actions after an error (a repair is allowed; count it once per attempt) |
| `rescue` | 1 if the experimenter had to help or give an answer; 0 otherwise |
| `technical_failure` | 1 if a system/connection/tracking failure interrupted the trial; 0 otherwise |
| `log_file` | path/name of the command-log file for the trial |
| `scored_by` | who verified the outcome (researcher/observer) |
| `notes` | free-text: what happened, whether a repair succeeded, any other event |

Optional (from the old plan, keep only if your logger supports them): `first_attempt_success`, `message_count`, `model_retry_count`, `head_gaze_validation_error_deg`, `gaze_fallback_count`, `latency_ms`.

---

## 4. Per-room questionnaire variables (after each room, 26 items + optional open question)

Store **raw item scores** first; compute scales later. `room_order` tells you which room the questionnaire refers to.

| Variable | Items | Coding / derived |
|---|---|---|
| `sus_1` … `sus_10` | SUS | 1–5, original order |
| `sus_total` | SUS | odd (1,3,5,7,9) = x−1; even (2,4,6,8,10) = 5−x; sum ×2.5 → 0–100; missing item → NA |
| `tlx_mental`, `tlx_physical`, `tlx_temporal`, `tlx_performance`, `tlx_effort`, `tlx_frustration` | NASA-TLX | 0–100 each; higher = worse on all six (Performance anchored 0 perfect → 100 failure) |
| `tlx_overall` | NASA-TLX | unweighted mean of the six (Raw TLX) |
| `ueq_1` … `ueq_8` | UEQ-S | 1–7 raw; convert to −3…+3 by subtracting 4; reversals handled per the official scoring |
| `ueq_pragmatic`, `ueq_hedonic`, `ueq_overall` | UEQ-S | mean U1–U4; mean U5–U8; mean all 8 |
| `comfort` | C1 | 1–7 (higher = more comfortable) |
| `overall_experience` | C2 | 1–7 (higher = better) |
| `room_open_text` | O1 | free text — code later |
| optional: `tq_difficulty`, `tq_confidence` | per task, after each task | 1–7 each; attach `task_id`; do not add to the 26 |

---

## 5. End-of-study questionnaire variables (once, after all rooms)

| Variable | Coding |
|---|---|
| `e1_helpfulness` | 1–7 (higher = more helpful) |
| `e2_reuse_intention` | 1–7 (higher = more likely) |
| `e3_perceived_control` | 1–7 (higher = more in control) |
| `e4_preferred_room` | 1 / 2 / 3 + `e4_why` text |
| `e5_hardest_task` | 1 / 2 / 3 / 4 + `e5_why` text |
| `e6_improvement_text` | free text |
| `e7_room_rank_1…3` | ranks 1–3 (optional room-analysis item) + `e7_why` |

**Interview variables:** `i1_hardest_moment`, `i2_feedback_state`, `i3_improvement_use`, `i4_room_difference`, `i5_prior_experience_compare` (free text/transcript). With optional coding: `theme_id`, `theme_name`, `quote_id`, `coder_id`, `agreement`.

---

## 6. Session / control / quality variables

Record these so that differences can be interpreted and ruled out:

- `session_duration_min`, `room_start_ts`, `room_end_ts`, `break_after_room`
- `room_sequence`, `room_order` (counterbalance), `trial_index`
- `condition_assignment_method` (how 2D vs 3D was assigned — randomisation list/order)
- `device_2d`, `device_3d`, `build_version`, `scene_version`
- `experimenter_id`, `observer_id`, `interruption_text`, `protocol_deviation`
- `quality_issue` (e.g. microphone/headset/tracking issue), `data_missing_flag`
- `withdrawn`, `withdraw_stage`, `withdraw_reason` (for participant flow)
- `recruitment_source`, `consent_*`

---

## 7. Derived / analysis variables

| Derived variable | Formula |
|---|---|
| `participant_task_success` | mean of `task_success` over the 3 rooms, for each participant × task type → one value per participant per task (the primary unit) |
| `participant_overall_success_rate` | mean of the four task-type success rates (equal weight per task type) |
| `task_completion_rate` | number of trials with `task_success = 1` ÷ number of trials started; state the denominator. Do not count not-run tasks as failures — report them separately |
| `goal_accuracy_participant_task` | mean of `goal_accuracy` over 3 rooms for each participant × task |
| `wrong_object_edit_rate` | number of trials with `wrong_object_edit = 1` ÷ number of trials started (also report count per trial) |
| `wrong_object_edits_per_task_mean` | mean of `wrong_object_edit_count` |
| `timeout_rate` | number of `completion_status = failure_timeout` ÷ trials started |
| `median_completion_time_s` | median over successful trials (report IQR; report timeouts separately, never as successful times) |
| `effective_efficiency` | e.g. successful task count per minute, or 1/median time for successful trials (optional) |
| `undo_rate`, `stop_rate`, `retry_rate` | count ÷ trials started (or counts per task), per condition |
| `room_survey_SUS`, `room_tlx_overall`, `room_ueq_overall`, `room_comfort`, `room_overall` | per-room means; report by condition and room (secondary/descriptive) |

**Reports to state explicitly**

- `completion rate` is ambiguous; in the paper write **“task success rate”** (= `task_success` / attempts) and define whether trials at the time limit count as failure. If you use “completion rate”, give the numerator and denominator.
- `error rate` is also ambiguous. Report **wrong-object-edit rate**, **goal accuracy**, and optionally **error events per task** separately. Never call `1 − accuracy` or `wrong-object edits` the same thing as “error rate”.
- Keep timeouts in the data as their own category; do not drop them or treat them as a completion time.
- `first_attempt_success` and `repair_count` separate “first try worked” from “eventually fixed it”.

---

## 8. Primary vs secondary measures

**Primary (task-level):**

1. `task_success` (all goals correct, no unintended change)
2. `goal_accuracy`
3. `completion_time_s` (successful trials; timeout rate separately)
4. `wrong_object_edit_count` / `wrong_object_edit`
5. `undo_count`, `spoken_stop_count` (the screenshot's fourth number)

Analyse at the **participant × task** level (average the three rooms) with condition (between) × task type (within), and report each task separately as well. Do not pool raw trials as if they were independent.

**Secondary (room-level survey):**

SUS, Raw TLX, UEQ-S, comfort, overall experience, and end-of-study help/usefulness/control. If you compare rooms, remember the rooms are also the layouts: if task workload differs by room, the room comparison is confounded — treat room as a counterbalance/block factor, not a headline finding.

**Qualitative:**

O1, E6, and the five interview questions; code them (themes; ideally two coders and κ ≥ .75).

---

## 9. Practical data layout

Use three tables (plus the interview files):

1. **`trials.csv`** — one row per participant × room × task (max 288): identifiers, task, timing, `goal_*`, `task_success`, error counts, undo/stop counts, status, notes.
2. **`room_survey.csv`** — one row per participant × room (max 72): SUS items/total, TLX items/overall, UEQ-S items/scales, comfort, overall, O1.
3. **`endsurvey.csv`** — one row per participant: E1–E7, interview transcript file, consent flags.
4. **`background.csv`** — one row per participant: B1–B12 + optional gender/recruitment source.

The CSV template `GazeVoice_Study2_trial_record_template.csv` contains the first table's column headings.

### Minimum answer to "what parameters are we measuring"

- **Completion/success:** `task_success`, `goal_accuracy`, `goal_success_count/goal_total`, `completion_status`, `timeout`.
- **Errors:** `wrong_object_edit` / count, `unintended_change_count`, optional wrong-attribute count.
- **Time:** `completion_time_s`, `timeout`; optional active vs AI-wait time.
- **Actions:** `undo_count`, `spoken_stop_count`, `retry_count`, `repair_count`, `rescue`, `technical_failure`.
- **Subjective:** SUS, Raw NASA-TLX, UEQ-S, comfort, overall experience, optional TQ1–TQ2, E1–E7.
- **Background/control:** condition, room, task, room order, device/build, participant background, session metadata.
