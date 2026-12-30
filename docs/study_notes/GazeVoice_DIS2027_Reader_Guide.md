# GazeVoice and DIS 2027 — a reader's guide to the slides and papers

Prepared 2026-12-26 from:

- the course slides in `docs/slides/`
- the three reference papers in `docs/reference_papers/`
- the team's own explainer scripts in `docs/report/GazeVoice_DIS2027_Explainer.srt` and `docs/report/GazeVoice_4_Room_Tasks_Explainer.srt`
- the older evaluation documents in `docs/evaluation/`

The companion file `GazeVoice_Study2_Questionnaire_DRAFT.md` turns this reading into a concrete questionnaire draft.

---

## 0. The 60-second version

- **The product** is GazeVoice: in a VR headset you look at an object (or a part of one) and say what to change. In Unity, a spoken "this" or "there" is bound to what you are looking at, edits run through live Roslyn C#, and edits made in VR Play mode survive back into the Unity Editor.
- **The paper** is now a VR-first paper for **ACM DIS 2027** (Stockholm), Artifacts and Systems track: roughly 7,800 words, abstract due 11 January and full paper due 18 January (per the explainers). Working title: *GazeVoice: Hands-Free Head-Gaze and Voice 3D Authoring in VR with Persistent Unity Editor Handoff*.
- **The story is deliberately narrowed.** The entire Blender side, webcam eye tracking, old desktop logs and ML-Agents are out. Hardware eye tracking is not available on the current headset, so this paper evaluates **head gaze** (where the headset is pointing) and reports neck fatigue separately. "No new GazeVoice features" is a locked constraint.
- **Study 1** is the already-completed November prototype probe with 12 students (7 Unity-experienced, 5 novices). It is now to be reported honestly as a pilot/formative study, not as a final evaluation.
- **Study 2** is the new controlled study: **18 fresh participants + 2 practice pilots**, within-subjects, **three modes** (manual baseline, voice-only, full head-gaze + voice), six timed tasks, three isomorphic layouts of one room, about 85 minutes per session.
- **The lecture arc** is: Week 2 understand users → Week 3 design the interaction → Week 9 write it up → Week 10 design an experiment → Week 11 analyse the numbers → Week 12 combine numbers and stories. **Week 2 and Week 12 are the two you said your teammate flagged**, and they are the two that connect the course to this paper.
- **The three reference papers** are all about making 3D editing easier with language/LLMs. **DIS 2026 (Valadez et al.) is the closest to the paper you are aiming at**: same conference, same question of control vs. automation, same kind of small counterbalanced lab study. UIST 2025 (VR Mover) and IEEE VR 2025 (ASSISTVR) are the closest in *what they measured*.

> **One thing to settle immediately.** Four different sample/design numbers are floating around: the old repository plan says **2 pilots + 12 formal participants, one condition**; your first message said **24 people, 12 for 2D and 12 for 3D**; the four-task explainer says **18 participants, 3 modes, 4 tasks, 65 minutes**; the long DIS 2027 explainer says **18 fresh participants + 2 pilots, 3 in-VR modes, 6 timed tasks / 16 goals, 85 minutes**. The long DIS 2027 explainer is the most detailed and calls itself "locked", so it is the version summarised here. Please confirm with your teammate which one is actually current before you recruit anyone.

---

## 1. What the project is about

### 1.1 The product in plain English

You are sitting in a VR headset in a small furnished room. Instead of pointing a controller at a vase and dragging three separate axes, you look at the vase and say "turn this 90 degrees and make it one and a half times taller". You can also change the colour of three sofa cushions that are part of one piece of furniture by looking at each one while you say "this part red, this part yellow, this part blue, and the rest green". The system is meant to use the glance as the sentence's reference: the word "this" is grounded in what you were looking at a fraction of a second around the moment you said it.

Under the hood the system samples the headset's forward direction at 45 Hz in a window from −0.60 s to +0.20 s around each pointing word, matches it to the scene, and passes candidate targets to the editor. It supports selecting objects and sub-parts (for example individual cushions or mesh parts), not just whole objects. It listens continuously enough that spoken "stop" pre-empts an edit and "undo" reverts the last atomic edit. A Unity-side component (GazeVoiceVRKeep) copies edits made in VR Play mode back into the Editor scene, so closing Play mode does not erase the work. The core Unity code is frozen for this paper.

The point is not "talking to an AI is cool". The point is that **natural speech is full of words like "this", "that" and "here" that only make sense if the system knows where you are looking.** The paper's contribution is the binding of head gaze and voice to sub-parts at the word level, plus the VR-to-Editor handoff.

### 1.2 What the paper will argue

The explainer anchors the paper on four research questions:

1. **Does VR head gaze + voice actually help?** Compare it against a manual baseline and a voice-only baseline on accuracy, an "unfinished edit" score called **REES**, and control.
2. **What does it cost the body?** Arm fatigue, neck fatigue, cybersickness, presence and workload.
3. **What happens while waiting, with clutter, or with bulk requests?** Does the person still feel in control when the model takes a few seconds, when many targets are nearby, and when one sentence means many edits?
4. **How does handoff work?** Observationally, what do novices and experts do during the five-minute move from VR to Desktop Unity Edit Mode?

The five design guidelines the paper promises are: hands-free deictic gaze binding without pointer clicks; transparent latency via spoken "stop" and "undo"; persistence from VR into the Editor; scaffolding for novice spatial literacy; and honest head-gaze ergonomics (including reporting neck strain).

### 1.3 Study 1 — the honest pilot you already have

- November 25–28, 2026; **12 students**, 7 with Unity experience and 5 novices.
- It was a product trial, not a controlled comparison. The explainer says it should now be called *Study 1*, a pilot, and explicitly lists its weaknesses: no manual or voice-only baseline, empty grey floor, no VR-naive users, a 0–5 slider instead of standard scales, zero human task times or REES counts, and no dual-coded interviews.
- Its reported results: "walk-up ease" 4.55 out of 5; novices and experts differed sharply on "I need technical support" (p = 0.0013, per the explainer).
- Its four pain points are the reason Study 2 exists: (a) wait-time anxiety in half the users; (b) prompt specificity and object placement drift in half; (c) speech recognition slips between green and grey; (d) the head-gaze reticle and motion sensitivity.

### 1.4 Study 2 — the controlled study

| Item | Plan |
|---|---|
| Design | Within-subjects, three modes, fully counterbalanced: all 6 condition orders × 3 participants = 18 |
| Participants | 18 fresh participants + 2 practice pilots; 9 3D experts, 9 novices; at least 6 VR-naive |
| Conditions | **C1** manual baseline in the same VR headset (XR Interaction Toolkit ray-grab, two-hand scaling, small colour/spawn/undo palette; GazeVoice code still frozen); **C2** GazeVoice voice-only (gaze OFF, selection cleared before each task); **C3** full GazeVoice head gaze + voice, then a 5-minute Desktop Edit-Mode handoff |
| Scene | "Studio Apartment 3D": 25 manipulable objects, 32 selectable parts, a static East-Wall shell; four calibrated zones (Lounge, Dining, Study, East Wall); three isomorphic layouts (X, Y, Z) that rotate zones, target slots and colours to prevent memorisation |
| Tasks | Six timed tasks, 16 elemental goals: rotate + scale the middle of three identical vases; recolour three sofa cushions plus the frame; move and orient two chairs; recolour all four blue objects; build a desk lamp via live Roslyn C# within 120 s; a mid-flight "stop"/"undo" recovery on a sofa armrest; plus 4 minutes of free furnishing |
| Session | About 85 minutes; should fit in 90 with a 5-minute buffer |
| Objective data | Split-screen OBS video, Unity Inspector audits, existing GazeVoice command logs; Total Time, Active User Time, AI Wait Time; success rate; wrong-object edits; REES; undo count; handoff choices |
| Subjective data | 10-item SUS (1–5), Raw NASA-TLX, UEQ-S, Borg CR10 arm fatigue + a separate neck-fatigue item, 12-item Witmer Presence, pre + post 16-item SSQ, condition-gated control/handoff items A1–A6 |
| Analysis | Repeated-measures ANOVA / Friedman; ART-ANOVA for expertise interactions; Holm–Bonferroni pairwise tests; effect sizes; Mann–Whitney U for the observational RQ4; dual-coded interviews with kappa ≥ 0.75 |
| Timeline (per explainer) | Dec 14–19 set-up + pilots; Dec 20–Jan 4 all 18 sessions; Jan 5–11 statistics, coding, video, abstract; Jan 12–18 write and submit |

### 1.5 What is deliberately excluded

The explainer is unusually blunt: **Blender, webcam eye gaze, legacy desktop logs and ML-Agents are cut from this paper.** Desktop Unity Edit Mode is not a competing platform; it is the production half of the same workflow (inspect values, fine-tune with gizmos, Ctrl+Z, save). This is why the old repository documents (30-minute single-condition study, webcam gaze evaluation) should not be quoted as the DIS 2027 plan.

### 1.6 Numbers to keep straight

| Number | What it belongs to |
|---|---|
| 12 | Study 1, the old November pilot (also the sample size in the DIS 2026 and IEEE VR 2025 papers) |
| 18 | Study 2, fresh participants (9 experts + 9 novices) |
| 2 | Practice pilots in Study 2, not counted in the 18 |
| 24 | The UIST 2025 VR Mover sample size — and what your first message said. **Not in the current GazeVoice plan.** |
| 3 modes × 6 orders × 3 = 18 | The counterbalancing plan |
| 6 tasks / 16 goals / 85 min | The long DIS 2027 explainer's Study 2 |
| 4 tasks / 65 min | The separate "4 Room Tasks" explainer — conflicts with the above; confirm which is current |

---

## 2. The slides: one story, six lectures

The decks are by Yuyang Wang (CMA Thrust, INFH, HKUST(GZ)) for the Interactive AI Systems course. They are not six unrelated topics. They teach one pipeline that a good systems paper needs:

> **understand the user (Week 2) → design the interaction loop (Week 3) → write the paper (Week 9) → design the experiment (Week 10) → analyse the numbers (Week 11) → mix numbers with stories (Week 12).**

`week 10 slides.pdf` and `week 10 DesigningHCIExperiments.pdf` are byte-identical duplicates. So there are six distinct decks, not seven.

| Deck | Pages | Its job | How much it matters for GazeVoice |
|---|---:|---|---|
| Week 2 — Formative study | 82 | Why and how to understand users before designing | **High** — this is where questionnaires, interviews, user needs and the Double Diamond live |
| Week 3 — System Protocol Design | 61 | Game/interactive-system design language: magic circle, loops, MDA, engines, VR/AR | Low–medium — useful vocabulary, not an evaluation method |
| Week 9 — Scientific reporting | 42 | How a scientific paper is structured and written | Medium — useful when you write the DIS paper |
| Week 10 — Designing HCI experiments | 55 | Variables, participants, procedures, questionnaire design, within/between subjects, counterbalancing | **High** — this is Study 2's blueprint |
| Week 11 — Summative study (statistics) | 91 | Which statistical test to use, and how to read it honestly | High — directly relevant to Study 2's analysis plan |
| Week 12 — Qualitative, quantitative and mixed methods | 54 | How to fit method to research question and combine numbers with meaning | **High** — the paper's own framing |

### 2.1 Week 2 — Formative study

This is the "before you build the thing" lecture. The overall message: design is not guessing; you first discover what the problem really is, then converge on a solution.

**The Double Diamond.** Four phases — Discover, Define, Develop, Deliver — drawn as two diamonds: open wide (diverge) to understand the problem, narrow (converge) to define it; then diverge on solutions and converge on a design. The first diamond says "don't rush to a solution; try to understand the world". The second says "don't be afraid to think freely — but then choose". This is why a paper needs a *problem* section before it lists features.

**A small vocabulary for asking "why did the user get stuck?"** The slide's "HCI foundation map" gives six diagnostic lenses:

1. **Affordance / signifier** — did the user even see that this could be done?
2. **Mental model** — did the user think the system worked some other way?
3. **Jakob's law** — did habits from other systems trip them up?
4. **Fitts's law** — is the target too small or too far?
5. **Hick's law** — are there too many choices?
6. **Miller's law** — is there more to remember than working memory can hold?

Ask these in this order when you watch a test session. It gives you language for the "why" behind a failed task.

**The eight-step user-research process** (slide): define user needs and objectives → plan the research → collect data → sort data → analyse → form insights → task description/analysis → write the report. The point is that research is a process, not one interview.

**Methods.** Observation (watch what people actually do — "actions speak louder than words"); questionnaires (structured or unstructured; quantitative in spirit); interviews (focus groups vs one-to-one; structured, semi-structured, unstructured); data analysis (frequency, mean, median, cross-tabs, visualisation).

The **questionnaire slide's three design rules** (they are worth copying into your own checklist):

- **Problem setting** — every question should point clearly at the user's need or experience, not a vague statement.
- **Avoid user bias** — do not write leading questions; let people say what they really think.
- **Choose the appropriate question type** — yes/no, multiple-choice and open-ended, used in combination.

It also flags two practical risks: online anonymity can reduce data accuracy/representativeness; and questionnaires must be **concise and clear**, or people get tired and abandon them.

**Interviews.** Types and when to use them: structured = same questions, same order, easy to compare; semi-structured = a few core questions plus follow-up (the most common in HCI); unstructured = a guided conversation for exploring a new field. Tips: one good question beats ten generic ones; listen and watch non-verbal signals; use everyday language, not design jargon. The slide ends with a short reflection checklist (which question produced the best information? did the interviewer lead? what pain point can you extract? how would you change the question?).

**Personas and journey maps** are the output formats. A persona is a *representative fiction* built from real data (name, background, goals, pain points, behaviours); primary / secondary / anti-persona. A journey map lays the stages, behaviours, emotions, pain points and moments of delight on a timeline and draws an "emotional experience line". These are not for the paper's results; they are for deciding what matters.

The last ~20 slides are worked paper examples (scaffolding cards for LLM-based Socratic teaching, AI-generated email questions, PaperTok, Thing2Reality, VRCopilot, KinemaFX). They are there to show what a formative study looks like in a real paper.

**How this connects to GazeVoice.** Study 1 is exactly a formative study: it produced user pain points (waiting, prompt specificity, speech colour slips, reticle/motion discomfort) that justify Study 2's design. When you report it, call it a formative/pilot study and use its themes, not a p-value, as the takeaway.

### 2.2 Week 3 — System Protocol Design

This lecture uses games to teach what an interactive system is. A game is a "magic circle": a special space and time with rules and goals. The important idea is the **closed loop**: player input → system processing → feedback → player response. Good interaction design makes that loop feel natural ("invisible"). The **MDA framework** separates Mechanics (rules), Dynamics (what actually happens in play) and Aesthetics (the feeling produced). It also covers game genres, roles in a production team (producer, designer, programmer, artist, QA), a development pipeline, graphics, game engines (Unity and Unreal), client-server vs peer-to-peer networking, and VR/AR as a trend.

For the paper, the reusable idea is "design is a feedback loop, not a feature list". GazeVoice's "stop" and "undo", state feedback (listening / working / done), and the 45 Hz gaze sampling are all attempts to close that loop well. The rest of the lecture is background, not something the DIS paper needs to cite.

### 2.3 Week 9 — Scientific writing (Long writing)

A conventional scientific paper has a fixed shape: Title → Authors and keywords → Abstract → Introduction → Methodology → Results → Discussion → Conclusions → Acknowledgements → References → Appendices. The lecture walks through each:

- **Title** — descriptive, short, unambiguous, contains the key message; revise it at the end.
- **Introduction** — an inverted pyramid: broad context, then the unresolved problem, then your purpose, then a brief statement of your approach. Citations are essential; they show what is already known and what your novelty is.
- **Methodology** — explain how you did it, but "don't tell everything": concentrate on your contribution and keep the story readable.
- **Results** — be objective, present quantitative results, use self-explanatory figures, and discuss rather than just dump numbers. Distinguish verification/validation.
- **Conclusions** — answer the research question, compare with earlier work, state what is new and what is next.
- **Abstract** — 200–300 words, one paragraph; question → methods → key quantitative findings → conclusion; mostly past tense; no figures, tables, references or abbreviations.
- **Style** — a serif font is easier to read in continuous text; use images (readers look at them), write good captions, and make figures readable even in black and white.

The main practical lesson for you: write the paper around one key message, and make every section answer one question. For GazeVoice the locked headline is the VR-first paper plus the persistent VR→Editor handoff.

### 2.4 Week 10 — Designing HCI experiments

This is the most directly useful lecture for Study 2.

- **Ethics approval comes first.** Every study involving people needs it before data collection.
- **Variables.** An independent variable (IV) is what you manipulate; a dependent variable (DV) is what you measure; a control variable is kept constant; random variables are left to vary. A factorial design with k factors has 2^k − 1 non-empty main effects and interactions. You can "roll your own" DV if it is observable, measurable and sensitive to your conditions.
- **Task and procedure.** Everything that happens to a participant is part of the procedure: arrival, consent, instructions, demo/practice, breaks, questionnaire/interview. **Give the same instructions to everyone**; do not change them when someone asks for clarification. A pilot is not optional.
- **Participants.** Results should generalise to a population; real random sampling is rare, convenience sampling is typical. How many? Too few misses effects; too many wastes time. Use a similar number to similar research, and do a power analysis when you can.
- **Questionnaires** have two jobs: (a) collect information about the participant (demographics, prior experience) and (b) collect feedback/opinions after using the system. In an experiment they are usually **brief**.
- **Questionnaire design rules** (the slide's three boxes, verbatim):
  - **One idea per question.** Don't write "the interface was fast and easy"; use separate items for perceived speed and ease of use.
  - **Clear wording and response options.** Specify the task and the time period; use neutral wording; label scale endpoints clearly.
  - **Pilot and document.** Check how participants understand each item. Keep validated wording and scoring, or document any adaptation.
- **Question types** — ratio, ordinal, open-ended, closed — chosen according to how the data will be used. It shows NASA-TLX (frustration, 7-point agree) and ISO 9241-9 (eye fatigue, 7-point) as examples of standard participant-feedback questionnaires.
- **Interviews and qualitative analysis** — ask for examples without suggesting the answer ("Tell me about a moment when you were unsure what to do next."), code transcripts, build candidate themes, report anonymised quotes and counter-examples.
- **Within- vs between-subjects.** Within = every participant tries every condition (fewer people, less between-person variation, but order effects); between = each participant sees one condition (no order effect, but more people and more variation). With two factors you can mix them.
- **Counterbalancing.** For within-subject factors, rotate the order of conditions. A Latin square makes each condition appear once in each row and column; a balanced Latin square makes each condition precede and follow every other condition equally often. Random order is also possible, especially for short repeated tasks. The slide's worked example uses a 3×3 Latin square: 12 participants, 3 groups of 4.

**How this connects.** Study 2 is a within-subjects 3-condition experiment. The counterbalanced condition orders, the same instructions for everyone, the standard scales, and the per-condition questionnaire are exactly what Week 10 teaches. Your questionnaire must be *brief* because each participant answers it three times.

### 2.5 Week 11 — Summative study: statistics

The message is "pick the test that fits your design and data; then report it honestly". Key vocabulary and content:

- **Descriptive statistics**: mean, median, mode (median survives skewed data); range, variance, standard deviation (spread/consistency); skewness and kurtosis (shape).
- **Inferential statistics**: is an observed difference real or just chance variation in this sample?
- **Hypothesis testing** and **p-values**, **effect size**, **power analysis** (sample size needed for a given effect).
- **Parametric tests**: one-sample, paired and independent t-tests; one-way, two-way and repeated-measures ANOVA; Pearson correlation. They assume things like normality and independence; check them.
- **Non-parametric tests**: Spearman rank correlation; chi-square; Mann–Whitney U (two independent groups); Wilcoxon signed-rank (paired); Kruskal–Wallis (3+ independent groups); Friedman (3+ repeated measures). These are the tools for ordinal/non-normal data such as Likert scales and completion times.
- **Common pitfalls**: sampling bias; publication bias; **p-hacking** (trying many analyses until something is significant) and misinterpretation of p-values (a non-significant result is not proof of no effect). Solution: pre-register, report everything.
- **Visualisation**: bar, line, scatter, histogram, box plot, heatmap.

**How this connects.** Study 2's plan says: repeated-measures ANOVA or Friedman for the main effect of mode; ART-ANOVA for the expertise interaction; Holm–Bonferroni pairwise tests; effect sizes; Mann–Whitney U for the observational RQ4. That is exactly this lecture applied. The sample is small (18), so report the size of effects and the distributions, not only p-values.

### 2.6 Week 12 — Qualitative, quantitative and mixed methods (the other "most important" one)

This is the lecture that explains *why a good systems paper needs both numbers and stories*, and why GazeVoice's questionnaire is a mixed-method instrument.

- **The research question comes first.** The common mistake is to say "I want to do a survey" and then look for a question. The order is: research question → methodology (the logic/strategy) → methods (the tools: interview, survey, experiment).
- **Methodology ≠ methods.** Methodology is the overall logic that connects the question to the data; methods are the concrete tools.
- **Qualitative vs quantitative** (the slide's comparison table):

| | Qualitative | Quantitative |
|---|---|---|
| Goal | explore, understand, interpret | measure, test, predict |
| Sample | small, purposive | large, usually random |
| Data | text, images, audio | numbers, metrics |
| Logic | inductive | deductive |
| Outcome | themes, patterns, insights | statistics, causal relationships |

Qualitative is the right choice for exploratory questions ("what are the main challenges?"), understanding behaviour/experience, meaning-making and the early stage with no fixed hypothesis. Quantitative fits correlations, comparisons, prediction and pre-defined hypothesis tests.

- **Qualitative methods in HCI**: interviews (structured / semi-structured / unstructured), focus groups, observation/field notes, think-aloud, open-ended questionnaires, diary/reflective logs, case studies.
- **Good interview questions**: open, not leading, probe for depth ("what makes you say that?", "can you give an example?"), and move from broad to specific. The interview process: prepare guide + consent → icebreaker/purpose → ask/listen/probe → check understanding → thank/debrief → transcribe and code. An interview is not a casual chat: it is purposeful, guided, ethical and analytically useful.
- **Thematic analysis** (the simple version on the slide): familiarise with data → generate initial codes → search for themes → review themes → define and name themes. A theme is not just a repeated word or a summary of quotes; it organises evidence into an interpretive argument that answers "so what?". Common mistakes: small sample but claiming generalisability, no clear question, over-interpreting, not reporting the method.
- **Limits of quantitative work**: it tells you *what* changed, not *why*; numbers can miss context, meaning and unexpected user logic.
- **Mixed methods**: combine qualitative and quantitative in one study or a series of studies. Three patterns: **qualitative first** (explore → define variables → experiment), **quantitative first** (survey/experiment → explain with interviews), **concurrent** (both at the same time). Strengths: richer evidence, better explanation, stronger design implications, cross-validation/triangulation.

**How this connects.** Study 2 is a mixed-methods study: task logs give you success, time and REES; SUS, NASA-TLX, UEQ-S, Borg, Presence and SSQ give you numbers about experience; the three interview questions explain "why". The old 12-participant survey mixed numbers and open text too, but with non-standard scales. Study 2 is the chance to do it properly: standard measures + open questions that are actually coded.

### 2.7 How to revise these slides quickly

If you only have one hour: read Week 2 pages 17–40 (research methods; questionnaire design on p.27; interviews p.29–38), Week 10 p.31–35 (questionnaire design) and p.36–41 (within/between subjects, Latin squares), Week 11 p.59–83 (non-parametric tests) and p.89–91 (pitfalls), and all of Week 12. The rest is context.

---

## 3. The three reference papers in plain English

### 3.1 DIS 2026 — Valadez, Avina & Signer: *A Hybrid GUI-LLM Interface Paradigm for 3D Scene Customisation*

**The problem.** A city's 3D digital twin is useful, but a normal person who does not know 3D software gets lost. A pure point-and-click GUI is precise but slow to learn; a pure chat interface is easy to start but hard to control precisely. Could you get the best of both?

**What they built.** The Layered Customisation System (LCS). It has two ideas:

- a **selector** says *which* objects (for example "buildings taller than 10 storeys", using object attributes);
- a **layer** says *what to do to them* (colour red, opacity 0.5, reposition, resize).

You build these as editable "composites" that can be reordered and refined. In the **hybrid** mode you can type a prompt ("colour all school buildings blue") and then fix details with the GUI, or the other way round. The GUI gives direct manipulation; the LLM gives a fast first draft.

**How they tested it.** 12 participants (22–33 years old, mean 27.5, SD 3.2), recruited from university and professional networks. They were tech-savvy but not frequent 3D-software users. It was a **within-subjects** design: every participant did all three conditions — GUI-only, LLM-only, hybrid — in three sessions. There were **12 timed tasks in three groups of four**, with similar overall difficulty, plus a 13th untimed "do it however you like" task. Task group, modality and order were counterbalanced across the 12 people (the paper prints the whole assignment table). Procedure: 10 min introduction, 15 min demo, reference sheets, 10–20 min practice, then the three sessions. The moderator only helped with technical failure, not with user errors.

Measured things: completion time, binary success, types of errors (missing layer, wrong order, wrong attribute, typo), whether the LLM's action was correct, whether the participant **noticed** an LLM error; and, subjectively, a **ranking** of the three modalities for preference, perceived efficiency and perceived control, plus prior LLM experience (0–3) and a post-study structured interview. Note the word "ranking": they did **not** use SUS, NASA-TLX or a Likert questionnaire.

**What they found.** The LLM-only mode was fastest on average (≈134 s vs. 165 s hybrid, 202 s GUI-only) but users learned least: completion time improved 41% over sessions with GUI-only, 22% with hybrid, only 7% with LLM-only. LLM prompts needed correction in 69% of interactions, and participants noticed 82% of those errors — but 93% recognition for people who started with GUI/hybrid, 54% for those who started with prompts (p = 0.058, a trend). Hybrid was preferred by 8/12; 10/12 rated GUI-only as giving the most control; only 4/12 correctly identified the fastest modality. The main takeaway is the tension between efficiency, learning, control and mental-model formation. Their seven design recommendations include GUI-first onboarding, designing for high AI error rates, prompt-then-refine workflows, prompts as discovery tools, vocabulary learning, and "design for control, not just speed".

**Why it matters to GazeVoice.** It is the same conference (DIS), the same year's closest neighbour, and the same underlying argument: a natural-language layer is fast but sometimes wrong; the source of trust is that the user can see, check and correct what the system did. GazeVoice's gaze+voice and undo/stop/persistence story is a different way of answering that same "control vs. magic" question. Cite it as the closest DIS system paper, and copy its **study design** (12 participants, within-subjects, counterbalanced task groups, short task sessions, triangulated objective + subjective data) and its **control/efficiency** framing.

### 3.2 UIST 2025 — Wang, Sin, Jia, Archer, Fong, Li & Li: *Can You Move These Over There? … VR Mover*

(The arXiv/preprint title is "…An LLM-based VR Mover for Supporting Object Manipulation"; the ACM UIST version is "Can You Move These Over There? Exploring an LLM-based VR Mover to Support Natural Multi-object Manipulation", DOI 10.1145/3746059.3747673.)

**The problem.** Moving objects in VR by hand is tiring ("gorilla arm"), takes practice, and gets much worse when you have to move several objects at once. People are good at instructing another person: "move this chair over there".

**What they built.** **VR Mover**, an LLM-based helper. You point at an object, point at a destination (or just speak about it, because the system knows what you see), and speak naturally: "Move the chair to here", "Put the cactus on top of the table". The LLM combines what you say, what you see and what you point at, and decides how to move/rotate/scale/create/remove objects. It can handle several objects with different targets in one request. Because it is coarse, the interface also keeps gizmos and a virtual hand for fine adjustment.

**How they tested it.** 24 participants, within-subjects, randomly assigned order; all in a Meta Quest 3. Three techniques: **Control** (gizmo + virtual hand), **Voice Command** (the same system but the LLM removed, a fixed grammar for commands), and **VR Mover**. Task 1A: move one chair to a mid-air target. Task 1B: move several objects to their targets. Task 2: an empty-room sandbox — a soft goal to match a mini-room, but free to use the technique as you like for 7 minutes.

**How they measured.** Objectively: coarse manipulation time, fine manipulation time, hand-movement distance. Subjectively, after each technique: **Borg CR10** for arm fatigue; a **modified two-item SUS** (items 3 and 8 — the two items that Sauro found predict the full SUS well); a **12-item Presence Questionnaire** (7-point; realism, interface quality, self-evaluation of performance); **NASA-TLX** (10-point); and the short **UEQ-S** (7-point). At the end: preference ranking of the three techniques and a structured interview.

**What they found.** VR Mover was clearly better than the other two for coarse placement, especially multi-object: at least about 40% less time than the others, less hand movement, lower Borg arm fatigue, lower workload on most NASA-TLX subscales, and higher UEQ-S. It was better than Control on their 2-item SUS but not significantly different from Voice Command; Presence showed a main effect but no significant pairwise difference. People liked it for rough moves and then switched to gizmos for the last centimetres. This "coarse–fine split" is a key design insight.

**Why it matters to GazeVoice.** It is the closest published system in *interaction concept*: natural speech + pointing + an LLM in VR, comparing against manual and voice-only conditions. Its 24 participants is probably where your "24" number came from. Its battery of measures is also the closest template for a VR study: fatigue (Borg), presence, workload, usability, UX, preference. But it used a **two-item** SUS, and its focus is object *movement*, not sub-part spatial editing, not gaze, and it needs controller button presses for pointing.

### 3.3 IEEE VR 2025 — Chen, Grubert & Kristensson: *Analyzing Multimodal Interaction Strategies for LLM-Assisted Manipulation of 3D Scenes*

(ASSISTVR; DOI 10.1109/VR59515.2025.00045, pp. 206–216; the arXiv version in the folder is 2410.22177v2.)

**The problem.** We have LLM-assisted 3D editing systems, but we do not know much about *how people actually use them*: what strategies they discover, where they get stuck, and whether the system helps them find a better way. This paper is an **exploratory** study, not a system competition.

**What they built.** **ASSISTVR**: a VR living-room scene you edit with speech and pointing. Azure CLU classifies intent and extracts entities (select/deselect/modify/undo), and GPT-4o handles whatever the classifier cannot; a raycast selects, a panel shows help, a JSON scene graph gives the LLM context. You can ask the system questions, get examples, and tell it to modify colours and materials.

**How they tested it.** 12 participants. Two task types (A and B), counterbalanced, delivered as Task 1 then Task 2 for everyone. Each task is a set of colour/material edits; one object (the carpet) can only be matched by looking at a picture, not by a name. Participants think aloud, get a practice/familiarisation period, cannot ask the experimenter for help; task ends when they feel it matches the target. About one hour.

**How they measured.** Objective: **REES** (Remaining Elemental Editing Steps — how many colour/material edits are still wrong at the end; lower is closer to the target) and completion time. After **each task**: open-ended questions plus **SUS**, **NASA-TLX** (unweighted, 1–10) and the short **UEQ-S**; after both tasks, final comments. Demographics at the start.

**What they found.** Participants got better: final REES 4.58 → 1.83, time 11.2 → 5.7 minutes. NASA-TLX fell 3.97 → 3.35; SUS went 72.1 → 75.2 but was not statistically significant (p = .073); UEQ-S 1.50 → 1.70 (p = .083). 10/12 found a bulk-editing strategy. Their qualitative themes include processing delays, unclear feedback, and phrasing workarounds; one participant (P7) explicitly asked the assistant to take their gaze or selection into account. That participant quote is a neat motivation for GazeVoice.

**Why it matters to GazeVoice.** Its four measures are exactly the ones in the DIS 2027 plan: REES as the task-completion quality measure, plus SUS, NASA-TLX and UEQ-S. It is also the best example of *using a questionnaire to explain a learning/strategy result*: because they administered the same battery after Task 1 and Task 2, they can show one task's experience changing into the next. Its limit is what the explainer says: no baseline, only 12 participants, and the questionnaire is a post-experience one rather than a comparison between conditions.

### 3.4 One-page comparison

| | DIS 2026 (LCS) | UIST 2025 (VR Mover) | IEEE VR 2025 (ASSISTVR) |
|---|---|---|---|
| Core question | Which interaction modality is best for 3D scene customisation? | Does an LLM-based pointing+voice helper beat manual and voice-command VR manipulation? | What strategies and barriers appear when using an LLM-assisted VR scene editor? |
| What it is | desktop 3D city digital twin | VR object manipulation | VR living-room colour/material editing |
| N | 12, within-subjects, 3 modalities | 24, within-subjects, 3 techniques | 12, within-subjects, 2 tasks |
| Task | 12 timed tasks + 1 free task | 1A single-object, 1B multi-object, 2 sandbox | 2 colour/material editing tasks |
| Performance measures | time, success, error types, error recognition | coarse/fine time, hand distance | REES, completion time |
| Self-report | rankings for preference/efficiency/control, prior LLM use, interviews | Borg C10, 2-item SUS, 12-item PQ, NASA-TLX, UEQ-S, ranking, interview | SUS, NASA-TLX, UEQ-S, open-ended questions |
| Where it is closest | venue + "control vs automation" framing | pointing + voice + LLM interface and VR measure battery | REES + SUS/TLX/UEQ-S and the learning design |

---

## 4. "There should be a questionnaire" — what the three papers actually did, and why

### 4.1 First, an important correction

I read all three PDFs (and the online appendix of the IEEE VR paper). **None of them prints a complete, copy-paste questionnaire.** What they do is *name and describe* the instruments they used. If a teammate remembers "we can directly copy their questionnaire", what is actually copyable is the **design** — the list of instruments, when each is given, the scale, and the reason — not a ready-made page of items.

- **DIS 2026 has no questionnaire in the SUS/TLX sense at all.** Its subjective evidence is: after the study participants *ranked the three modalities* on preference, perceived efficiency and perceived control; it asked prior LLM usage frequency (0–3); and it ran a post-study structured interview. No Likert scale appears in the paper. So if the "copy their questionnaire" memory is about DIS 2026, it is really "copy their *ranking + interview* design".
- **IEEE VR 2025** gives the best blueprint for a *questionnaire*: after each of the two tasks, it administered open-ended questions + SUS + NASA-TLX + UEQ-S, plus final comments.
- **UIST 2025** gives the fullest *VR measure battery*: Borg arm fatigue, a two-item SUS, a 12-item Presence Questionnaire, NASA-TLX, UEQ-S after every technique; a preference ranking and interview at the end.

### 4.2 Why each paper chose what it chose

**DIS 2026 — "compare the modalities directly".** Their research questions are about *relative* preference, perceived control and perceived efficiency across GUI-only, LLM-only and hybrid. Asking "which of the three gives you the most control?" is a ranking; a Likert item for "how much control?" would not answer "which". Ranking is also short and easy for 12 people who have just used all three conditions. The interview then explains the ranking ("why did you choose GUI?"). Their prior-LLM-experience item (0–3 days per week) was there to check for a confound; it turned out not to predict performance. They kept only subjective measures that map directly onto their RQs; no battery was needed.

**IEEE VR 2025 — "same battery after each task, to see learning".** Their object is change over time: Task 1 is exploration; Task 2 is the same task type again. They need a measure of *task quality* (REES) plus three different lenses on the experience: perceived usability (SUS), workload (NASA-TLX), and user experience (UEQ-S). Because they give the same instrument after both tasks, the difference is interpretable as a change in the same person, not a difference between groups. The open-ended questions are where the themes (delays, feedback clarity, workarounds) come from — the numbers alone would show that it improved, not why.

**UIST 2025 — "one construction, several lenses".** They compare three VR techniques. VR makes three extra things matter: **arm fatigue** (Borg CR10), **presence** (the Presence Questionnaire), and overall **UX** (UEQ-S). Usability (SUS), workload (NASA-TLX), preference (ranking) and qualitative interviews are added. Each instrument measures a different construct; none substitutes for another. They used only two SUS items because they repeat the whole battery three times and a 10-item SUS every time would be long; they cite Sauro's evidence that items 3 and 8 predict the full SUS. They also report the *limits* of that short form in their discussion — an honest adaptation.

### 4.3 The course's own rules for a questionnaire (Week 2 + Week 10)

1. **One idea per question** — "fast and easy" must be two items.
2. **Clear wording and response options** — name the task and the time period ("during this mode, just now"); use neutral wording; label the ends of the scale.
3. **Pilot and document** — check how people understand each item; keep validated wording and scoring, or document your adaptation.
4. **Use the right question type** — closed numeric items for measurement; open questions for explanation.
5. **Keep it brief** — especially when someone answers it three times.
6. **Good question > many generic questions** — one well-chosen item can carry a construct.

Everything below applies these rules to your Study 2.

---

## 5. How to "copy" the design for our Study 2 questionnaire

### 5.1 The target structure (the plan's "verbatim survey suite")

The long DIS 2027 explainer says the survey suite is: **strict 1–5 10-item SUS** (comparable directly to ASSISTVR, while items 3 and 8 overlap the two-item SUS in VR Mover), **Raw NASA-TLX**, **UEQ-S**, **Borg arm fatigue plus a dedicated neck-fatigue item**, **12-item Witmer Presence**, **pre-and-post 16-item SSQ**, and **condition-gated control and handoff items A1–A6**. It replaces the old 0–5 slider.

The right way to "copy" that is to copy the **architecture**:

> **one identical battery after each of the three modes → one comparative block at the end → an interview that explains both.**

| When | What | Scale / length | Why here |
|---|---|---|---|
| Before the session | Screening + demographics: age, first language, VR familiarity (0–5), 3D/Unity experience, prior LLM usage (0–3), comfort | short | Describe the sample; check the 9 expert / 9 novice split; check confounds |
| Before any mode | **SSQ** (16 items) | 0–3 symptom | Cybersickness baseline before VR |
| After **each** mode (C1, C2, C3) | **SUS** (10 items) | 1–5 | Perceived usability; comparable with IEEE VR 2025; items 3 and 8 overlap VR Mover |
| After each mode | **Raw NASA-TLX** (6 subscales) | Original 0–100, or a 1–10 version (the two reference papers used small-range versions) — pick one, unweighted | Perceived workload; separate mental/physical/temporal/performance/effort/frustration |
| After each mode | **UEQ-S** (8 items) | 7-point semantic differential | Overall UX with pragmatic/hedonic subscales |
| After each mode | **Borg CR10 arm fatigue + a neck-only fatigue item** | 0–10 | This is head-gaze VR; test the "gorilla arm" and the neck cost separately |
| After each mode | **Presence Questionnaire** (12 selected items) | 7-point | VR-specific: realism, interface quality, performance |
| After each mode | **SSQ** | 0–3 | Did this mode make you sick? Compare against baseline |
| After all three modes | **Preference ranking** (1st / 2nd / 3rd) | one short block | A relative choice, copied from DIS 2026 (also in UIST 2025) |
| C3 only, after the desktop handoff | **A1–A6 control + handoff questions** | custom, e.g. 7-point | Condition-gated: only the people who did the handoff can answer. Don't ask everyone about handoff |
| End of session | **Semi-structured interview** (3 questions) | 5–8 min | Explain *why* the numbers look like they do |

### 5.2 What "copy" means, practically

- **Copy the *battery*, not a single paper's table.** The DIS 2026 study has no SUS/TLX; UIST's SUS is only 2 items; IEEE VR has the four instruments but no VR-specific fatigue/presence/SSQ. Your suite is a combination from several sources — that is fine, but cite each instrument's own original paper.
- **Copy the repetition.** Ask the same battery after C1, C2 and C3, in the same order, with the same wording. That is what makes the within-subject comparison meaningful. Mention the mode name in the stem: "During the mode you just used…".
- **Copy the *end* block.** A single preference-ranking question after all three modes (preference, and optionally perceived control and efficiency — the DIS 2026 three) is cheap, directly comparable, and often more informative than another mean. Add "why?" as an open follow-up.
- **Copy the *condition gating*.** Ask only relevant questions in each mode: the desktop-handoff questions only after C3; "how did the voice-only mode feel?" only after C2. This is what "condition-gated" means. A question about a feature the participant never saw is noise.
- **Copy the *short* instruments, not the long ones.** UIST used 2 SUS items because it repeated the battery three times. Your plan explicitly wants the full 10-item SUS (for comparison with ASSISTVR). Keep the rest short: Raw TLX (6 items), UEQ-S (8), Borg (2), PQ (12), SSQ (16). Consider dropping the per-condition SSQ to the end only if pilots show the session is too long; keep a pre/post comparison somewhere.
- **Copy the *scales exactly*.** Use each instrument's own scale: SUS 1–5 (not 0–5), UEQ-S 7-point semantic differential from −3 to +3, NASA-TLX 0–100, Borg 0–10, PQ 7-point, SSQ 0–3. Do **not** normalise everything into a 1–5 "agree" slider — that was exactly what was wrong with the old n=12 survey. Label endpoints and the reference period ("during this mode", "right now").
- **Copy the *order convention*.** Follow the original instruments' item order. Don't reshuffle SUS items; don't translate paraphrases. Keep "verbatim" as the explainer says; if you must adapt, document the change and do not compute the validated total.
- **Copy the *counterbalancing*. **Condition order is Latin-square/counterbalanced (all 6 orders × 3 participants); the questionnaire battery order should be fixed for everyone. Do not confuse the two.
- **Copy the *analysis*.** For SUS: odd items (x−1), even items (5−x), sum × 2.5 → 0–100; a missing item → total NA. Raw NASA-TLX: mean of the six subscales, no weights. UEQ-S: report overall + pragmatic/hedonic per the official scoring. For a 3-condition within-subject design, Friedman test for the omnibus and Wilcoxon signed-rank post-hoc with Holm–Bonferroni; report effect sizes. With n=18, report distributions and effect sizes; don't overclaim.

### 5.3 What to build into your custom A1–A6 (suggestions only)

The explainer names "condition-gated control and handoff items A1–A6" but **does not give their wording anywhere in the files**, so this part is your job. Keep them separate from the validated scales, label them "custom", and analyse them separately. A sensible set:

- **A1 (all modes) Control:** "I felt in control of the edits in this mode." (1–7 agree)
- **A2 (all modes) Predictability:** "I could predict what the system was going to do next." (1–7)
- **A3 (all modes) Feedback:** "When I was waiting, I could tell whether the system was still working or had failed." (1–7; judge the "waiting / clutter / bulk" RQ)
- **A4 (all modes) Intent recovery:** "When the result was not what I meant, I could get back to what I wanted." (1–7)
- **A5 (C3 only, after the handoff) Continuity:** "Taking the edit from VR into the Unity Editor was easy." (1–7)
- **A6 (C3 only, after the handoff) Trust in the saved result:** "The result I saw in the Editor matched what I had built in VR." (1–7)

Write them as statements about *this mode*, not as "the system was good". Avoid double-barrelled wording ("fast and easy"). Pilot them with the two pilots; if a pilot stumbles over a word, change it before formal collection. Also collect a small "open comment" per mode: "What was the most confusing moment in this mode, if any? What did you do?"

### 5.4 What *not* to do

- Don't copy the **old n=12 survey**: five reworded SUS-like items on a 0–5 slider is not a SUS, not comparable to anything, and produced the "4.55" that the explainer now calls a non-standard result.
- Don't ask a SUS/TLX/UEQ-S question **after every one of the six tasks**. That is 3×6=18 administrations per participant. Ask the battery **once per mode** (after the six tasks), and a small task-specific comment if needed. IEEE VR could do it per task because there were only two long tasks.
- Don't call the **two-item SUS** a SUS score, don't call Raw TLX a "validated workload total" (it is unweighted), and don't combine a custom item with a validated scale.
- Don't "improve" validated wording without documenting it. The word "verbatim" in the explainer is a promise to the reviewers.
- Don't ask "how much did you like GazeVoice" to the manual-baseline condition. Condition-gate the wording.

### 5.5 A realistic 85-minute flow for the questionnaire

The explainer budgets the whole session; it does not show a per-minute breakdown for surveys. Use this as a starting point for the pilots, and time it:

1. Arrival, consent, **screening/demographics** (≈10 min)
2. **SSQ baseline** (1–2 min), device fit and practice (≈5–10 min)
3. **Mode 1**: six tasks + battery (SUS, TLX, UEQ-S, Borg, PQ, SSQ) (≈22–25 min)
4. **Mode 2**: same (≈22–25 min)
5. **Mode 3**: same tasks + battery, then the 5-minute desktop handoff and A5–A6 (≈25 min)
6. **Final ranking + interview** (≈8–10 min), debrief

If pilots run over, cut the *repetition*, not the validated instrument: e.g. SSQ only before + after all three; PQ only for the full-gaze mode; the rest stays.

### 5.6 Where to get the actual instruments

Use the original publications (cite them in the paper), not a copied page from another paper:

- **SUS** — Brooke, J. (1996). *SUS: A "quick and dirty" usability scale.* In Usability Evaluation in Industry, pp. 189–194. DOI 10.1201/9781498710411-35 (free for use; cite it).
- **NASA-TLX / Raw TLX** — Hart, S. G., & Staveland, L. E. (1988). *Development of NASA-TLX (Task Load Index).* DOI 10.1016/S0166-4115(08)62386-9. "Raw" = unweighted mean of the six subscales.
- **UEQ-S** — Schrepp, Hinderks & Thomaschewski (2017), short UEQ; official form and scoring at ueq-online.org.
- **Borg CR10** — Borg (1982/1998) perceived-exertion scale; use a single arm item and a neck-only item.
- **Presence Questionnaire** — Witmer & Singer (1998); the UIST paper used 12 selected items (realism, interface quality, self-evaluation of performance), 7-point.
- **SSQ** — Kennedy, Lane, Berbaum & Lilienthal (1993), Simulator Sickness Questionnaire, 16 items, 0–3; four scores.

If your team wants the exact 12 Presence items or the 16 SSQ items, get them from the original instrument or the UIST paper's instrument description; don't trust a paraphrase from a slide.

---

## 6. What I would do next (checklist)

1. **Confirm the protocol with your teammate.** Ask: "Is the current plan the long DIS 2027 explainer (18 fresh + 2 pilots, 3 in-VR modes, 6 timed tasks, 85 min), or the 4-task / 65-min explainer, or the old 24-person 2D/3D idea?" Do not recruit until this is settled.
2. **Ask for the A1–A6 wording** (or write them and get sign-off), and confirm whether the plan really includes both SSQ per condition and the full 12-item PQ.
3. **Run the 2 pilots with the complete battery and a stopwatch.** Record how long it takes; simplify only where the pilot shows a problem. Pilots are not counted in the 18.
4. **Pilot the wording** with one novice: does "during this mode" make sense after C1? Do they understand "head gaze"? Does the SSQ wording create confusion?
5. **Get the ethics approval** before any data collection; consent; anonymised IDs; keep the raw data out of git.
6. **Pre-register the analysis**: the tests in the explainer and the scoring rules above.
7. **Recruit for the actual design**: 9 experts + 9 novices, at least 6 of whom are VR-naive. Define "expert" in terms of 3D/Unity use, not "good at games". Log pre-experience so you can report it.
8. **Stop quoting the old five-item "SUS".** From now on the only SUS is the 10-item, 1–5, scored 0–100 version.

---

## Sources (inside the repository)

- `docs/slides/week 2 - formative study(1).pdf` — Week 2
- `docs/slides/Week 3 System Protocol Design .pdf` — Week 3
- `docs/slides/Week 9 Lecture 1.pdf` — Week 9
- `docs/slides/week 10 DesigningHCIExperiments.pdf` (= `week 10 slides.pdf`) — Week 10
- `docs/slides/Week 11_Lecture2.pdf` — Week 11
- `docs/slides/Week 12 lecture.pdf` — Week 12
- `docs/reference_papers/DIS2026_ValadezMora_Hybrid_GUI_LLM_3D_Scene_Customisation.pdf`
- `docs/reference_papers/UIST2025_Wang_VR_Mover_LLM_Object_Manipulation.pdf`
- `docs/reference_papers/IEEEVR2025_Chen_Multimodal_LLM_3D_Scene_Manipulation.pdf`
- `docs/report/GazeVoice_DIS2027_Explainer.srt` — the DIS 2027 plan (most detailed; the source for the Study 2 numbers above)
- `docs/report/GazeVoice_4_Room_Tasks_Explainer.srt` — the shorter 4-task/65-minute plan (differs; see the caveat in §1)
- `docs/evaluation/GazeVoice_Formal_Evaluation_Plan.md`, `GazeVoice_User_Study_Field_Guide.md` — the older v2.0 study plan (different design)
- `docs/evaluation/final_product_user_feedback/` — the old n=12 questionnaire and responses

The reference papers' own sources: DIS 2026 DOI 10.1145/3800645.3812986; UIST 2025 DOI 10.1145/3746059.3747673 (arXiv 2502.02201); IEEE VR 2025 DOI 10.1109/VR59515.2025.00045 (arXiv 2410.22177).
