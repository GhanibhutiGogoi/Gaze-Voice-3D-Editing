# GazeVoice Study 2 — Current Parameter List

**Version:** 1.0  
**Date:** 2026-12-30  
**Design:** 24 participants planned; 12 in 2D desktop and 12 in 3D VR. Condition is between-subject. Each participant completes four standalone scenes, with one task per scene. Task is within-subject. This gives 96 task trials if all 24 participants complete all four scenes.

This list supersedes the room-based measurement documents for the current four-scene study. Code-recorded fields below are requirements to implement or verify; their presence in the latest build has not yet been checked.

## 1. Task and scene identifiers

| Scene | Task | Spatial demand |
|---|---|---|
| T1 | Resize an object | Object/property edit |
| T2 | Recolor an object | Object/property edit |
| T3 | Move an object | Depth-dependent placement |
| T4 | Add a prop | Depth-dependent layout and placement |

## 2. Parameters recorded directly by the code system

Record a trial identifier on every related event so trial, command, and scene-state logs can be joined without using participant names.

| Parameter / field | Definition or value |
|---|---|
| `participant_id` | Coded participant identifier, not the participant's name |
| `condition` | `2D` or `3D`; each participant has only one condition |
| `scene_id` | Current standalone scene identifier |
| `task_id` | `T1`, `T2`, `T3`, or `T4` |
| `task_order` | Presentation position of this task for this participant |
| `trial_index` | Unique trial index within the study session |
| `app_version`, `scene_version`, `device_id` | Versions and equipment needed to reproduce the trial |
| `task_start_timestamp` | Time when the task becomes active after its instruction |
| `task_end_timestamp` | Time when validation succeeds, the task times out, or the task stops |
| `completion_time_s` | `task_end_timestamp - task_start_timestamp`, excluding any predefined paused interval |
| `task_status` | `completed`, `timeout`, `stopped`, `withdrawn`, or `technical_failure` |
| `command_id`, `command_timestamp` | Unique identifier and timestamp for every issued command |
| `command_transcript` | Recognized command text used by the system |
| `command_count` | Number of participant commands in the trial |
| `retry_count` | Number of repeated attempts after an unsuccessful attempt |
| `undo_count` | Number of undo actions |
| `stop_count` | Number of stop/cancel actions |
| `action_timestamp` | Time of each scene-changing action |
| `action_target_object_id` | Object selected or changed by the system |
| `action_property` | Property changed, such as scale, color, position, or object addition |
| `old_value`, `new_value` | Object/property state before and after each action |
| `gaze_target_object_id` | Object identified from the gaze selection |
| `gaze_target_coordinates` | Recorded gaze/target coordinates where available |
| `gaze_tracking_loss_count` | Number of gaze-tracking loss events |
| `targeting_fallback_count` | Number of times the system used a fallback targeting method |
| `speech_latency_ms` | Time from speech input completion to available transcript |
| `model_latency_ms` | Time from model request to model response |
| `execution_latency_ms` | Time from parsed command to completed scene action |
| `total_system_latency_ms` | End-to-end waiting time for each command |
| `final_object_states` | Final position, rotation, scale, color, and added-object states needed for validation |
| `automatic_goal_results` | Result of each deterministic task-goal validator, where implemented |
| `technical_error_events` | Timestamped crashes, disconnections, failed requests, and other system failures |

Use synchronized timestamps across speech, model, gaze, and scene logs. Keep raw event logs as well as the derived trial-level counts.

## 3. Parameters requiring code logs plus task validation or observer review

A logged edit establishes that an action occurred. These parameters establish whether the action was correct, which may require the task instruction, command transcript, and final scene state.

| Parameter | Definition / calculation |
|---|---|
| `goal_total` | Number of predefined atomic goals for the task |
| `goal_success_count` | Number of atomic goals satisfied at task end |
| `goal_accuracy` | `goal_success_count / goal_total`; primary performance outcome |
| `task_success` | `1` when every required goal is correct and there is no disqualifying unintended change; otherwise `0` |
| `wrong_object_edit_count` | Number of edits affecting an object other than the requested or task-specified object |
| `wrong_object_trial` | `1` if the trial contains at least one wrong-object edit; otherwise `0` |
| `wrong_object_trial_rate` | Number of valid trials with `wrong_object_trial = 1` divided by valid trials |
| `wrong_attribute_count` | Correct object but wrong property, such as color instead of scale |
| `wrong_value_count` | Correct object and property but incorrect value, direction, color, size, or placement |
| `unintended_change_count` | Changes outside those required by the task |
| `first_attempt_success` | `1` if the task is completed correctly before any repeated attempt or repair; otherwise `0` |
| `repair_count` | Number of actions taken to correct an error or unintended effect |
| `researcher_assistance_count` | Number of hints, rescues, manual corrections, or other interventions |
| `protocol_deviation` | Any departure from the approved procedure, with a short reason |
| `exclusion_flag` and `exclusion_reason` | Predefined data-quality exclusion and its reason, such as system outage or interrupted trial |

Freeze task-specific goal checklists, final-state tolerances, repair definitions, and exclusion rules before data collection. A retry caused solely by technical failure should be distinguished from a repair caused by participant or system error.

## 4. Parameters collected through questionnaires, interview, and researcher records

| Parameter | Collection point | Number / format |
|---|---|---|
| Background information | Before the tasks | Five items: age, first language, glasses/contact-lens use, VR experience, and 3D editing experience |
| `mental_demand` | After every scene | Raw NASA-TLX rating |
| `physical_demand` | After every scene | Raw NASA-TLX rating |
| `temporal_demand` | After every scene | Raw NASA-TLX rating |
| `perceived_performance` | After every scene | Raw NASA-TLX rating; preserve the official direction when scoring |
| `effort` | After every scene | Raw NASA-TLX rating |
| `frustration` | After every scene | Raw NASA-TLX rating |
| `targeting_confidence` | After every scene | One custom rating |
| `spatial_clarity` | After every scene | One custom rating |
| `sus_01` to `sus_10` | After all scenes | Ten standard SUS items |
| `sus_score` | Derived from final SUS | Standard SUS scoring, range 0–100 |
| `comfort` | After all scenes | One final rating |
| `controllability` | After all scenes | One final rating |
| `improvement_response` | After all scenes | One open response |
| Interview responses | After the final questionnaire | One interview with four prompts |
| Interaction strategies and uncertainty | Observation notes and interview | Researcher notes linked to `participant_id`, `task_id`, and time |
| Repair behavior and feedback comprehension | Observation notes and interview | Researcher notes; do not infer these from counts alone |
| `breaks_and_interruptions` | During the session | Researcher session log |
| `withdrawal_status` | During or after the session | Researcher session log |
| Consent choices | Before participation | Required consent plus separate optional recording/quotation choices |

The questionnaire burden is 50 items in total: 5 background + 32 post-scene + 13 final items. The four interview prompts are separate.

## 5. Main outcomes by research question

| Research question | Main parameters |
|---|---|
| RQ1 — accuracy and efficiency | `goal_accuracy`, `task_success`, `completion_time_s`, `command_count`, system latencies |
| RQ2 — task effects, strategies, errors, and repair | Task ID, wrong-object/attribute/value errors, `repair_count`, `first_attempt_success`, per-scene Raw NASA-TLX, observation and interview notes |
| RQ3 — perceived experience | SUS, six Raw NASA-TLX dimensions, comfort, controllability, targeting confidence, spatial clarity |
| RQ4 — immersive VR versus desktop | Condition differences in the same performance and experience parameters, especially wrong-object errors and the condition-by-task-complexity relationship |

## 6. Analysis rules to apply consistently

1. Use **`goal_accuracy` as the primary performance outcome**.
2. Use **`completion_time_s` among successful trials as a secondary outcome**. Report failed and timed-out trials separately rather than treating them as successful completion times.
3. Report counts and rates for wrong-object errors, repairs, retries, undo, stop, researcher assistance, and technical failures.
4. Compare 2D and 3D between participants and compare tasks within participants.
5. For depth-dependent performance advantage, examine whether the 3D-versus-2D difference is larger for T3–T4 than for T1–T2; report task-level estimates and uncertainty.
6. Keep Raw NASA-TLX dimensions separately as well as reporting their unweighted mean if a total workload score is used.
7. Preserve trial-level data. Do not replace the four task results with an average across rooms.

## 7. Minimum records to retain

- One trial-level row per participant per task: 96 rows for 24 complete participants.
- One event-level record per command and scene action, linked by `participant_id` and `trial_index`.
- One post-scene questionnaire record per participant per task.
- One final questionnaire and interview record per participant.
- One observer/session record documenting assistance, interruptions, technical failures, deviations, and exclusions.
