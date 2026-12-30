# GazeVoice Study 2 — questionnaire draft (DRAFT, 2026-12-26)

This is a **working draft** built from the long `GazeVoice_DIS2027_Explainer.srt` ("verbatim survey suite") and the questionnaire design rules in the Week 2 / Week 10 slides. It is not final: confirm the protocol with your teammate, collect the exact published items from the original instrument papers, and pilot it with the two practice pilots.

The design rule in one line:

> **Same short battery after every mode → one preference ranking at the end → an interview that explains why.**

---

## 0. Before you print anything: three decisions

1. **Which protocol is current?** The long DIS 2027 explainer: 18 fresh participants + 2 pilots, 3 modes, 6 timed tasks, 85 min. The shorter "4 Room Tasks" explainer: 18 participants, 4 tasks, 65 min. The old repo plan: 12 participants, one condition. They do not agree. Resolve this first (see `GazeVoice_DIS2027_Reader_Guide.md` §1).
2. **Exactly what is in the battery?** The explainer names: 10-item SUS (1–5), Raw NASA-TLX, UEQ-S, Borg arm fatigue + neck fatigue, 12-item Witmer Presence, pre/post 16-item SSQ, and condition-gated A1–A6. Confirm whether SSQ is after every mode or only before/after the whole session, and whether the full 12-item Presence Questionnaire is given in every mode.
3. **Who owns A1–A6?** Their wording is not in any file. I propose wording in §5 below; your teammate should approve it, or give you their version.

---

## 1. Session flow (questionnaire parts only)

| Block | Time point | Content | Approx. time |
|---|---|---|---:|
| Q0 | Arrival | Consent, screening, demographics, experience | 8–10 min |
| Q0b | Before VR | SSQ baseline | 1–2 min |
| Q1 | After mode C1 | Mode battery: SUS, NASA-TLX, UEQ-S, Borg (arm + neck), Presence, SSQ | 6–8 min |
| Q2 | After mode C2 | Same battery, same order | 6–8 min |
| Q3 | After mode C3 | Same battery, then desktop handoff, then A5–A6 | 7–10 min |
| Q4 | After all modes | Preference ranking (1st/2nd/3rd) + one open question | 2–3 min |
| Q5 | End | Semi-structured interview (3 questions) | 5–8 min |

Do **not** ask the whole battery after each of the six tasks. Six tasks × 3 modes = 18 administrations. Ask the battery once per mode, after its six tasks. (IEEE VR 2025 could administer its battery after each task because it had only two long tasks.)

---

## 2. Q0 — Screening + demographics (once, before anything)

Keep this short and neutral. Use a participant ID, never a name on the questionnaire.

- Participant ID: `P__`  •  Condition order (filled by researcher): `____`
- Age: `____`  •  First language: `____`
- Do you wear glasses/contact lenses for the headset? ☐ no ☐ glasses ☐ contact lenses
- **VR experience:** "How many times have you used a VR headset before?" ☐ 0 ☐ 1–5 ☐ 6+
- **VR familiarity:** "How familiar are you with VR headsets?" 0 (not at all) … 5 (very familiar)
- **3D/Unity experience:**
  - Total hours using Unity (or another 3D engine): ☐ 0 ☐ <2 ☐ 2–20 ☐ 20+  •  exact: `____` h
  - In the last 6 months: how many hours? `____` h
  - Have you completed an independent 3D project/scene in the last 6 months? ☐ yes ☐ no
  - Have you ever used a 3D modelling / game engine tool at all? ☐ yes ☐ no
- **Experience group (researcher only):** ☐ Expert (≥20 h total and recent project or ≥5 h in last 6 months)  ☐ Novice (≤2 h total and no independent project)  ☐ Intermediate
  - The Study 2 target is 9 experts + 9 novices; record intermediate separately if any.
- **Prior LLM/generative-AI use** (the DIS 2026 scale): "How often do you use generative-AI tools (e.g. ChatGPT, Claude, Copilot)?" ☐ 0 never ☐ 1 1–2 days/week ☐ 2 3–4 days/week ☐ 3 5–7 days/week
- **Prior VR discomfort** (optional, if you want a retrospective item): "When you have used VR before, how much discomfort did you feel?" 0 none … 10 extreme. Mark "not applicable" if no prior VR.
- **Consent and data:** participant read information sheet, consent recorded: ☐ yes

Question wording notes:

- Keep the "expert / novice" definition in the researcher sheet only; do not let the participant see a label that could change their behaviour.
- The old n=12 question "used Unity for >20h **or** attended the Interactive AI course → yes" was ambiguous and does not match the expert/novice definition. Use the separate numeric questions above.

---

## 3. Q1–Q3 — the battery after each mode

Read this before each block (same sentence every time, neutral tone):

> "These questions are about the mode you just used — the six tasks in this round. There are no right or wrong answers. Please answer about this mode only. You can skip any question."

Label the mode: **C1 Manual** / **C2 Voice-only** / **C3 Head-gaze + voice** (whatever names the final protocol uses; keep them identical on every form).

### 3.1 SUS — 10 items, 1–5

"For each statement, score 1 = strongly disagree, 2 = disagree, 3 = neutral, 4 = agree, 5 = strongly agree."

1. I think that I would like to use this system frequently.
2. I found the system unnecessarily complex.
3. I thought the system was easy to use.
4. I think that I would need the support of a technical person to be able to use this system.
5. I found the various functions in this system were well integrated.
6. I thought there was too much inconsistency in this system.
7. I would imagine that most people would learn to use this system very quickly.
8. I found the system very cumbersome to use.
9. I felt very confident using the system.
10. I needed to learn a lot of things before I could get going with this system.

Notes:

- Use these ten items, in this order, with these labels. Do **not** shorten to five items, do **not** use a 0–5 slider, do **not** reword.
- Scoring: odd items (1,3,5,7,9) = response − 1; even items (2,4,6,8,10) = 5 − response; sum × 2.5 → 0–100. One missing item → total NA.
- SUS is not accuracy. Do not call 68 "a pass mark".

### 3.2 Raw NASA-TLX — six subscales

Use the standard six dimensions, one item each:

- Mental demand — How mentally demanding was this mode?
- Physical demand — How physically demanding was this mode?
- Temporal demand — How hurried or rushed was the pace of this mode?
- Performance — How successful were you in accomplishing what you were asked to do?
- Effort — How hard did you have to work to accomplish your level of performance?
- Frustration — How insecure, discouraged, irritated, stressed and annoyed were you?

"Raw" means **unweighted**: the overall score is the mean of the six subscales; do not run the pairwise comparisons to get weights and do not use the weighted TLX.

Scale: the original TLX is 0–100 (with 21 tick marks); the IEEE VR 2025 and UIST 2025 papers used small-range versions (1–10 / 10-point). **Pick one and keep it identical for C1–C3**; record which you used in the method section. Do not compare an absolute mean from a 1–10 version with an absolute mean from a 0–100 version.

Direction: for Mental, Physical, Temporal, Effort and Frustration, higher is worse. For Performance, higher means *better* performance. Keep the original direction and say how you treat it in the analysis; do not silently reverse it.

### 3.3 UEQ-S — 8 items, 7-point semantic differential

Use the official UEQ-S form (not a paraphrase). It has two 4-item halves:

- **Pragmatic quality:** obstructive–supportive, complicated–easy, inefficient–efficient, confusing–clear.
- **Hedonic quality:** boring–exciting, not interesting–interesting, conventional–inventive, usual–leading edge.

Each item is a 7-point row between the two adjectives (score −3 … +3 or 1 … 7, taking care of direction). Official scoring: reverse where required, then pragmatic = mean of its 4 items, hedonic = mean of its 4, overall = mean of all 8. Report the subscales, not only the overall.

Instruction: "For each pair of words, choose the point that best describes your experience of this mode."

### 3.4 Borg CR10 — arm fatigue + neck fatigue

Use a single 0–10 Borg CR10 item for perceived exertion in the arm and a second separate item for the neck. Do not merge them into one "fatigue" score.

Suggested wording (adapt only if the team's protocol has its own):

- "How much effort/fatigue did you feel in your **arm** during this mode?" 0 = nothing at all … 10 = extremely strong.
- "How much effort/fatigue did you feel in your **neck** during this mode?" 0 = nothing at all … 10 = extremely strong.

The neck item is new and specific to this head-gaze paper. Report it separately (it is one of the "honest head-gaze ergonomics" contributions).

### 3.5 Presence — the 12 selected Witmer items, 7-point

The UIST 2025 paper's 12-item short Presence Questionnaire (three subscales: realism, quality of interface, self-evaluation of performance; 7-point). Use the original 12 items and the original 7-point labels; get the item list from the original Witmer & Singer instrument or from the UIST paper's description. Scoring: report the mean and the subscale means as the original defines.

If full PQ is too long for the 85-minute budget, the fallback is to give the 12 items only after C3 or only after C1 and C3 — but then say so and do not make a 3-mode comparison on presence.

### 3.6 Simulator Sickness Questionnaire — 16 items, 0–3

Administer the SSQ at baseline (before VR) and after each mode. 16 symptoms rated 0 = none, 1 = slight, 2 = moderate, 3 = severe. Use the official scoring: nausea, oculomotor, disorientation subscales and total score; do not sum raw items ad hoc.

Never hide a high SSQ because a participant is "important for the data": stop/rest rules take priority (this is a safety instrument, not just a dependent variable).

### 3.7 Optional single open question after each mode

> "What was the most confusing or uncertain moment in this mode, if any? What did you do?"

One question. Leave a couple of lines. This is your qualitative hook into that mode; code the answers.

---

## 4. Q4 — end-of-study comparative block (all modes seen)

1. "Rank the three modes from most preferred (1) to least preferred (3)."
   - C1 Manual `__`  C2 Voice-only `__`  C3 Head-gaze + voice `__`
2. (Optional, copied from DIS 2026's three subjective measures)
   - "Which mode gave you the greatest sense of **control**?" `__`
   - "Which mode did you perceive as the most **efficient**?" `__`
   - "Why?" (one or two lines) `____`
3. "If you could choose one mode for your own 3D editing work, which would it be and why?" (open)

Keep this block short. It is the direct comparison across conditions; a ranking avoids absolute scale anchors and directly answers "which?".

---

## 5. A1–A6 — proposed condition-gated control and handoff items (custom)

The explainer says these exist but gives no wording. These six are a **proposal**; mark them as "custom, not validated"; put them apart from SUS/TLX/UEQ-S; do not include them in a validated total.

All with 1 = strongly disagree … 7 = strongly agree, unless otherwise stated. "This mode" = the mode just used.

| ID | When | Proposal |
|---|---|---|
| A1 | every mode | "I felt in control of the edits in this mode." |
| A2 | every mode | "I could predict what the system was going to do next." |
| A3 | every mode | "When I was waiting, I could tell whether the system was still working or had failed." |
| A4 | every mode | "When the result was not what I meant, I could get back to what I wanted." |
| A5 | C3 only, after the 5-min desktop handoff | "Taking the edit from VR into the Unity Editor was easy." |
| A6 | C3 only, after the 5-min desktop handoff | "The result I saw in the Editor matched what I had built in VR." |

Optional seventh (C3 only, after handoff): "I would trust this workflow for a real edit." — if you add it, rename it A7 and pre-register.

Notes:

- A3 / A4 target the explainer's RQ3 ("agency during waits, clutter and bulk requests").
- A5 / A6 target the RQ4 handoff, and belong only after C3. Asking all 18 participants these after C1 or C2 would be meaningless.
- Keep "mode" and "handoff" wording; never name GazeVoice in C1.
- If you reword, say so in the paper; these are not validated scales.

---

## 6. Q5 — interview guide (after all modes; ~5–8 min)

Use the old v2.0 protocol as a base, then make it compare the three modes. Semi-structured: ask the same core questions, probe with "can you give an example?" but do not lead.

1. **Hardest / uncertainty.** "Tell me about a moment in this study when you were most unsure what to do next. What did you do?"
2. **Feedback / state.** "How could you tell whether the system was listening, working, done or had failed? What was unclear?"
3. **Improvement / use.** "What would you use this for? What one thing should be improved first, and why?"
4. **Comparison (optional, if time).** "Which of the three modes did you trust most for a precise edit? Why?" — and "Which mode would you choose for a quick rough edit? Why?"
5. **Handoff probe (only people who did C3).** "Tell me about the moment you moved from the headset to the Desktop Unity Editor. What was easy or awkward?"

Interview rules from the slides: open questions, no leading, probe for examples, move from broad to specific. "Tell me about a moment…" is the model phrase. Do not say "Didn't you think it was tiring?" Do not invent quotes. Obtain separate consent for audio/quote use; use notes if declined.

Code the interviews (thematic analysis, Week 12): transcribe → initial codes → candidate themes → review against all transcripts → report themes with anonymised quotes and counter-examples. If you claim agreement, report it (the explainer targets κ ≥ .75 between two coders).

---

## 7. Scoring sheet (put this next to the analysis script)

| Measure | Scoring |
|---|---|
| SUS | odd − 1, even 5 − response, sum × 2.5 → 0–100; missing item → NA; per mode |
| Raw NASA-TLX | unweighted mean of the six subscale responses; keep the scale you used (1–10 or 0–100) and report it |
| UEQ-S | official: pragmatic 4-item mean, hedonic 4-item mean, overall mean of 8; 7-point scale |
| Borg arm | single 0–10 value, per mode; lower is better |
| Borg neck | single 0–10 value, per mode; report separately |
| Presence (12) | mean and subscales; 7-point |
| SSQ | pre baseline + post per mode; use official subscale/total scoring |
| Ranking | count of 1st/2nd/3rd choices per mode; report complete distribution |
| A1–A6 | report each item (median/IQR or counts), separate; do not create a total |

Analysis reminders:

- Within-subject 3 modes → Friedman for the omnibus test, Wilcoxon signed-rank for pairwise post-hoc with Holm–Bonferroni correction; report effect sizes. The explainer additionally mentions ART-ANOVA for expertise interactions and Mann–Whitney U for the observational RQ4.
- With n=18 report distributions and effect sizes, not only p-values. Do not claim "18 proves generalisable".
- Define missing data in advance: a missing SUS item makes the total NA; do not average the answered items.
- Pre-register/test the scoring code on the pilot data before formal collection.

---

## 8. Copy-from-where — a one-page traceability table

| Piece | Where the design came from | What you copy |
|---|---|---|
| Ranking preference / control / efficiency | DIS 2026 (Valadez et al.) | wording and timing (once at the end); do not call it a validated scale |
| "Most efficient strategy" open question | IEEE VR 2025 (Chen et al.) | ask after each task or at the end; code for strategies |
| Per-task SUS + NASA-TLX + UEQ-S | IEEE VR 2025 | repeat the same battery after each condition (not after each of your six tasks) |
| Borg CR10 arm fatigue | UIST 2025 (Wang et al.) | single item 0–10; add a separate neck item |
| Presence (12 items, 7-point) | UIST 2025 | 3 subscales, 12 items |
| UEQ-S (8 items) | IEEE VR 2025, UIST 2025 | official 8-item form |
| SUS 10 items, 1–5 | IEEE VR 2025, plus the explained plan | full 10-item copyrighted-free-in-research instrument; score 0–100 |
| NASA-TLX | IEEE VR 2025, UIST 2025 | six subscales, Raw/unweighted |
| SSQ 16 items pre/post | none of the three reference papers (they did not use SSQ); this is the plan's own addition | official SSQ; VR safety |
| A1–A6 | not in any file — proposed here | condition-gated custom items; label "custom" |

**Do not write "adapted from DIS 2026 questionnaire"** — DIS 2026 did not use a questionnaire. For every instrument, cite its original source (Brooke 1996; Hart & Staveland 1988; Schrepp et al. 2017; Borg; Witmer & Singer 1998; Kennedy et al. 1993) and, for the survey-suite concept specifically, cite the explainer/team plan as an internal document, not a publication.

---

## 9. Final checklist before data collection

- [ ] Protocol version agreed (18 / 3 modes / 85 min, or whichever the teammate confirms)
- [ ] A1–A6 wording approved
- [ ] All official instrument items obtained verbatim and inserted (not from memory)
- [ ] Scale ranges and endpoints checked; no 0–5 slider for SUS
- [ ] Battery timed in the two pilots; whole session fits in 85–90 min
- [ ] Condition order counterbalanced (6 orders × 3); battery order fixed
- [ ] Condition-gated questions (handoff only after C3)
- [ ] Scoring script written and tested on pilot data
- [ ] Consent, anonymised IDs, storage outside git, ethics approval
- [ ] Pre-registered analysis (Friedman/Wilcoxon/Holm, ART-ANOVA for expertise, Mann–Whitney for RQ4)
- [ ] Interviews: recording consent, coding plan, dual coding + κ ≥ .75
