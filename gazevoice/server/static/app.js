"use strict";

// GazeVoice control center. Talks to the local server (see gazevoice/server/app.py):
// GET /api/state, /api/jobs, /api/events (SSE); POST actions; PUT /api/settings.

const NAMES = {
  microphone: "Microphone",
  speech: "Speech-to-text",
  gaze: "Gaze",
  claude: "Claude Code",
  codex: "Codex",
  gemini: "Gemini (Antigravity)",
  blender: "Blender",
  mcp_addon: "MCP add-on",
  mcp_server: "MCP server",
  bridge: "Bridge",
  unity: "Unity",
  unity_project: "Project",
  unity_mcp: "MCP server",
  unity_bridge: "Bridge",
  unity_vr: "VR headset",
  mlagents: "ML-Agents",
  brain: "no brain logged in",
  workflow: "Workflow check",
};

const GROUPS = [
  { label: "Input", hint: "Hears what you say, classifies intent, and sees where you look", ids: ["microphone", "speech", "gaze", "router"] },
  { label: "Brain", hint: "Cleans up what you said, then edits the scene", ids: ["claude", "codex", "gemini"], providers: true },
  { label: "Blender", hint: "Where the edits land", ids: ["blender", "mcp_addon", "mcp_server", "bridge"] },
  { label: "Unity", hint: "Where the edits land", ids: ["unity", "unity_project", "unity_mcp", "unity_bridge", "mlagents"] },
  { label: "Unity VR", hint: "Unity plays the scene to the headset", ids: ["unity_vr"] },
];

const HEALTH = {
  ready: { word: "Ready", led: "live" },
  installed: { word: "Installed", led: "standby" },
  missing: { word: "Not installed", led: "off" },
  error: { word: "Problem", led: "fault" },
  checking: { word: "Checking…", led: "busy" },
};

// Which signal-path stages a workflow-check step proves.
const STEP_STAGES = {
  microphone: ["listen"],
  speech: ["transcribe"],
  claude: ["refine", "edit"],
  codex: ["refine", "edit"],
  gemini: ["refine", "edit"],
  mcp_server: ["edit"],
  bridge: ["blender"],
  unity_mcp: ["edit"],
  unity_bridge: ["unity"],
  unity_vr: ["unity"],
};

// A brain or provider proves the stages of the steps that use it.
function stepStages(cid) {
  const comp = component(cid);
  const sources = S.state && S.state.sources;
  if (sources && (cid === "claude" || cid === "codex" || cid === "gemini" || (comp && comp.provider))) {
    return [sources.refiner === cid && "refine", sources.editor === cid && "edit"].filter(Boolean);
  }
  return STEP_STAGES[cid] || [];
}

const STEP_WORDS = { refiner: "Cleanup", editor: "Editing" };
const THINKING_WORDS = {
  default: "Default thinking", off: "No thinking", on: "Thinking on", low: "Low thinking", high: "High thinking", max: "Max thinking",
};

const ARM_MS = 8000;
const REFRESH_MS = 45000;
const MAX_LINES = 400;
const HIDDEN_DETAILS = new Set(["Devices", "Cameras"]);  // lists the Routing menus are built from
// `?snapshot` renders once with no live stream or timers (headless screenshots, a static view).
const SNAPSHOT = new URLSearchParams(location.search).has("snapshot");

const S = {
  state: null,
  loading: true,
  offline: false,
  jobs: new Map(),
  open: new Set(),
  armed: null, // {cid, aid, until}
  flash: new Map(), // cid -> {text, tone}
  link: "connecting",
  stageTests: new Map(), // stage id -> testing | passed | failed
  workflowStep: null, // component id "Check everything" is testing right now
  spotlight: null,
  voice: null, // the latest voice snapshot (from /api/state, then live events)
  voiceError: null,
  study: null, // the latest study snapshot (in test_2d / test_3d modes)
  studyError: null,
  studyNotice: null,
  studySceneBusy: false,
  studyDraft: {
    participant_id: "P01",
    experience: "novice",
    order_index: 0,
    modality_plan: "both_voice_first",
    experimenter_id: "",
    observer_id: "",
    device_2d: "",
    device_3d: "",
    record_screen: true,
    record_audio: false,
  },
  studySelectedBlock: "warmup", // "warmup" | "voice_only" | "voice_gaze"
  studySelectedTask: null, // trial_key: "W0" | "voice_only:T1" | "voice_gaze:T1"
  studyTimer: null,
  typed: "", // the unsent "type a command" draft survives re-renders
  talkHeld: false,
  talkListeners: null, // ends the listeners a dashboard hold-to-talk added
  forms: new Map(), // provider id -> unsaved key-form fields (the key is never sent back by the server)
  editing: new Set(), // provider ids whose saved key is being changed
  models: new Map(), // provider id -> {models, error} from GET /api/providers/<id>/models
  thumbs: new Map(), // picture address -> its small picture element, loaded once and moved into each new draw of the list
  oldThumbs: new Map(), // the ones the draw before this one used, while a draw is under way
  gonePictures: new Set(), // addresses the control center no longer has a picture for
  pictureView: null, // the full-size dialog, once it has been made: {dialog, img, caption, item}
  term: {
    runId: null, // the run whose lines are on the page, by name
    serial: null, // and by serial: what tells it from another run that has the same name (resume, overwrite)
    last: 0, // the number of the last line on the page; lines count from 1 in each run
    shown: false, // a line has been shown, so the panel stays up after the run ends
    dismissed: null, // the serial of the run the person closed the panel for
    following: true, // the newest line is kept in view
    filling: false, // a fetch of missed lines is out
    again: false, // and another is wanted when it comes back
    seen: null, // the trainer's run as last read, to announce changes
  },
};

const VOICE_WORDS = {
  off: ["off", "Voice is off"],
  starting: ["busy", "Starting…"],
  ready: ["live", "Ready"],
  listening: ["rec", "Listening…"],
  transcribing: ["busy", "Transcribing…"],
  refining: ["busy", "Understanding…"],
  editing: ["busy", "Working in the scene…"],
  error: ["fault", "Voice stopped"],
};
const STAGE_WORDS = {
  queued: "Waiting its turn…",
  transcribing: "Transcribing…",
  refining: "Understanding…",
  editing: "Working in the scene…",
};
const KIND_WORDS = { undo: "Undo", redo: "Redo", stop: "Stop", ignore: "Ignored (not a command)" };
// Claude Code models by full name, and how much they think (`claude --effort`); the server checks the same lists.
const CLAUDE_MODELS = [
  ["default", "Default (Claude Code picks)"],
  ["claude-fable-5-1", "Fable 5.1"],
  ["claude-opus-5-5", "Opus 5.5"],
  ["claude-sonnet-5-5", "Sonnet 5.5"],
  ["claude-haiku-5-5", "Haiku 5.5"],
];
const GEMINI_MODELS = [
  ["default", "Default (Antigravity picks)"],
  ["gemini-helium-low", "Gemini Helium (Low · fast)"],
  ["gemini-helium-medium", "Gemini Helium (Medium)"],
  ["gemini-helium-high", "Gemini Helium (High)"],
  ["gemini-4-neon-low", "Gemini Neon (Low)"],
  ["gemini-4-neon-medium", "Gemini Neon (Medium)"],
  ["gemini-4-neon-high", "Gemini Neon (High)"],
  ["gemini-4-carbon-high", "Gemini Carbon (High)"],
  ["gemini-4-hydrogen-high", "Gemini Hydrogen (High)"],
];
const EFFORTS = [
  ["default", "Default thinking"],
  ["low", "Low thinking"],
  ["medium", "Medium thinking"],
  ["high", "High thinking"],
  ["xhigh", "Extra high thinking"],
  ["max", "Max thinking"],
];

function modelLabel(id) {
  const known = [...CLAUDE_MODELS, ...GEMINI_MODELS].find(([value]) => value !== "default" && id.startsWith(value));
  return known ? known[1] : id;
}

function effortLabel(effort) {
  if (!effort || effort === "default") return "";
  const known = EFFORTS.find(([value]) => value === effort);
  return (known ? known[1] : THINKING_WORDS[effort] || "").toLowerCase();
}

// ---------- small helpers ----------

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

const $ = (id) => document.getElementById(id);
const nameOf = (cid) => {
  const comp = S.state && S.state.components.find((c) => c.id === cid);
  return (comp && comp.name) || NAMES[cid] || cid;
};
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function ago(seconds) {
  const delta = Math.max(0, Date.now() / 1000 - seconds);
  if (delta < 10) return "just now";
  if (delta < 60) return `${Math.round(delta)} s ago`;
  if (delta < 3600) return `${Math.round(delta / 60)} min ago`;
  return `${Math.round(delta / 3600)} h ago`;
}

function clock(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function duration(job) {
  if (!job.finished_at) return "";
  const s = job.finished_at - job.started_at;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.round(s / 60)} min`;
}

function announce(text) {
  $("announcer").textContent = text;
}

async function getJSON(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function send(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: { "X-GazeVoice": "1", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  return { ok: response.ok, status: response.status, data };
}

// Keep keyboard focus across re-renders.
function preservingFocus(render) {
  const key = document.activeElement && document.activeElement.dataset
    ? document.activeElement.dataset.focusKey
    : null;
  render();
  if (key) {
    const again = document.querySelector(`[data-focus-key="${CSS.escape(key)}"]`);
    if (again && again !== document.activeElement) again.focus({ preventScroll: true });
  }
}

// ---------- derived state ----------

function components() {
  return S.state ? S.state.components : [];
}

function component(cid) {
  return components().find((c) => c.id === cid) || null;
}

function runningJob(cid) {
  for (const job of S.jobs.values()) {
    if (job.component_id === cid && job.state === "running") return job;
  }
  return null;
}

function lastFinishedJob(cid) {
  let best = null;
  for (const job of S.jobs.values()) {
    if (job.component_id !== cid || job.state === "running") continue;
    if (!best || job.started_at > best.started_at) best = job;
  }
  return best;
}

function jobRunning(cid) {
  return Boolean(runningJob(cid) || (S.state && S.state.running && S.state.running[cid]));
}

function anyUnitRunning() {
  const fromJobs = [...S.jobs.values()].some((j) => j.state === "running" && j.component_id !== "workflow");
  const fromState = Object.keys((S.state && S.state.running) || {}).some((cid) => cid !== "workflow");
  return fromJobs || fromState;
}

// "Check everything" and unit jobs exclude each other (the server enforces it too).
function isBusy(cid) {
  if (cid === "workflow") return jobRunning("workflow") || anyUnitRunning();
  return jobRunning(cid) || jobRunning("workflow");
}

// The one unit to blink: its own job, or the step "Check everything" is on right now.
function isWorking(cid) {
  return jobRunning(cid) || S.workflowStep === cid;
}

function micLevel() {
  for (const job of [...S.jobs.values()].sort((a, b) => b.started_at - a.started_at)) {
    if (job.component_id === "microphone" && job.state === "succeeded" && job.result
        && typeof job.result.level_dbfs === "number") {
      return job.result.level_dbfs;
    }
  }
  return null;
}

function resultLine(job) {
  const r = job.result || {};
  if (typeof r.reply === "string") return `Replied “${r.reply}” in ${r.seconds} s`;
  if (typeof r.text === "string") return `Heard “${r.text}” in ${r.seconds} s`;
  if (typeof r.level_dbfs === "number") return `Input level ${r.level_dbfs.toFixed(1)} dBFS`;
  if (typeof r.tools === "number") return `${plural(r.tools, "tool")} · ${r.unity ? `Unity ${r.unity}` : `Blender ${r.blender}`}`;
  if (r.selection && typeof r.selection === "object") {
    const selected = r.selection.selected || [];
    return selected.length ? `Connected · selected: ${selected.join(", ")}` : "Connected · nothing selected";
  }
  if (typeof r.state === "string" && typeof r.message === "string") return r.message; // a training run's status
  if (r.project) return `Project: ${r.project.split("/").pop()}`;
  if (r.launched) return "Launched";
  if (r.calibrated) return typeof r.median === "number" ? `Typically off by ${Math.round(r.median * 100)}% of the screen` : "Calibrated";
  if (r.tested) return typeof r.followed === "number" ? `The ring found you ${Math.round(r.followed * 100)}% of the time` : "Tested";
  if (r.installed) return "Installed";
  if (r.passed === true && r.claude) return `Pictures are cleaned up with Claude Code ${r.claude}`;
  return "Done";
}

function actionLabel(cid, aid) {
  const comp = component(cid);
  const spec = comp && comp.actions.find((a) => a.id === aid);
  return spec ? spec.label : aid;
}

// ---------- testing modes & study bench ----------

function appMode() {
  return (S.state && S.state.app_mode) || "product";
}

function modeInfo() {
  return (S.state && S.state.mode_info) || { id: "product", label: "Control center", badge: "", testing: false };
}

function isTesting() {
  return appMode() !== "product";
}

function studyState() {
  return S.study || (S.state && S.state.study) || null;
}

function fmtElapsed(seconds) {
  const s = Math.max(0, Number(seconds) || 0);
  const mins = Math.floor(s / 60);
  const rem = s - mins * 60;
  return `${String(mins).padStart(2, "0")}:${rem.toFixed(1).padStart(4, "0")}`;
}

function taskLed(status) {
  if (status === "running") return "rec";
  if (status === "passed") return "live";
  if (status === "partial") return "wait";
  if (status === "failed") return "fault";
  return "off";
}

function liveTaskElapsed(trial) {
  if (!trial) return 0;
  if (trial.status === "running" && trial.started_at) {
    return Math.max(0, Date.now() / 1000 - trial.started_at);
  }
  return Number(trial.completion_time_s ?? trial.elapsed_s) || 0;
}

function studyStepper(label, field, value, taskId) {
  return h("span", { class: "study-stepper" },
    `${label}:`,
    h("button", {
      class: "key",
      type: "button",
      "aria-label": `Decrease ${label}`,
      disabled: value <= 0 || null,
      onclick: () => studyPost("/api/study/task", {
        action: "adjust",
        task_id: taskId,
        [field]: Math.max(0, value - 1),
      }),
    }, "−"),
    h("strong", { text: String(value) }),
    h("button", {
      class: "key",
      type: "button",
      "aria-label": `Increase ${label}`,
      onclick: () => studyPost("/api/study/task", {
        action: "adjust",
        task_id: taskId,
        [field]: value + 1,
      }),
    }, "+"));
}

function recStatusLabel(rec) {
  if (!rec || rec.status === "idle") return "Idle";
  if (rec.status === "recording") return "REC";
  if (rec.status === "compressing") return "Compressing…";
  if (rec.status === "compressed") return "H.264 ready";
  if (rec.status === "recorded") return "Raw saved";
  if (rec.status === "error") return "Rec error";
  return rec.status;
}

function syncStudyTimer() {
  const st = studyState();
  const running = Boolean(isTesting() && st && st.session && st.session.active_task_id);
  if (running && !S.studyTimer && !SNAPSHOT) {
    S.studyTimer = setInterval(() => {
      const s = studyState();
      if (!s || !s.session || !s.session.active_task_id) {
        clearInterval(S.studyTimer);
        S.studyTimer = null;
        return;
      }
      const tid = s.session.active_task_id;
      const trial = s.session.trials[tid];
      const elapsed = liveTaskElapsed(trial);
      const clockEl = $("study-timer");
      if (clockEl && S.studySelectedTask === tid) clockEl.textContent = fmtElapsed(elapsed);
      const activeUserEl = $("study-active-user");
      if (activeUserEl && S.studySelectedTask === tid && trial) {
        const aiWait = Number(trial.ai_wait_time_s) || 0;
        activeUserEl.textContent = `${Math.max(0, elapsed - aiWait).toFixed(1)} s`;
      }
      const chipEl = document.querySelector(`[data-task-time="${CSS.escape(tid)}"]`);
      if (chipEl) chipEl.textContent = fmtElapsed(elapsed);
    }, 250);
  } else if (!running && S.studyTimer) {
    clearInterval(S.studyTimer);
    S.studyTimer = null;
  }
}

async function studyPost(path, body) {
  if (S.studySceneBusy) return null;
  const begin = path === "/api/study/session" && !body.action;
  const preparing = begin || body.action === "start" || body.action === "reset";
  S.studyError = null;
  S.studyNotice = preparing
    ? (appMode() === "test_3d" ? "Preparing Unity and VR. Put on the connected headset…" : "Preparing Unity and voice…")
    : null;
  if (preparing) {
    S.studySceneBusy = true;
    renderStudy();
    renderVoice();
  }
  let response;
  try {
    response = await send("POST", path, body);
  } catch {
    S.studyError = "Couldn't reach the control center.";
  } finally {
    if (preparing) {
      S.studySceneBusy = false;
      S.studyNotice = null;
      renderVoice();
    }
  }
  if (!response?.ok) {
    if (response) S.studyError = response.data?.error || `Request failed (HTTP ${response.status}).`;
    renderStudy();
    return null;
  }
  S.study = response.data;
  if (S.state) S.state.study = response.data;
  if (response.data.scene_auto) showStudyRoom(response.data.scene_auto);
  const voiceAuto = response.data && response.data.voice_auto;
  if (voiceAuto) {
    if (voiceAuto.error) S.voiceError = voiceAuto.error;
    else if (voiceAuto.status === "starting" || voiceAuto.status === "already_on") S.voiceError = null;
  }
  renderStudy();
  renderVoice();
  return response.data;
}

function showStudyRoom(data) {
  if (data.error) {
    S.studyError = data.error;
  } else if (appMode() === "test_3d" && !data.active) {
    S.studyNotice = "Unity is in Play mode. Connect Quest Link and put on the headset before starting the trial.";
  } else {
    const file = (data.scene || data.scene_path || "").split("/").pop();
    S.studyNotice = `${file} loaded${data.active ? " in VR" : ""}.`;
  }
}

async function selectStudyTask(block, key) {
  const session = studyState()?.session;
  if (S.studySceneBusy || session?.active_task_id || session?.recording_task_id) return;
  const taskId = key.split(":").pop();
  S.studySceneBusy = true;
  S.studyError = null;
  S.studyNotice = `Loading ${taskId}${appMode() === "test_3d" ? " in VR" : ""}…`;
  renderStudy();
  renderVoice();
  try {
    const response = await send("POST", "/api/study/scene", {
      task_id: taskId, trial_key: key, only_if_different: true,
    });
    S.studyNotice = null;
    if (!response.ok) {
      S.studyError = response.data?.error || `Couldn't open ${taskId}.`;
      return;
    }
    S.studySelectedBlock = block;
    S.studySelectedTask = key;
    showStudyRoom(response.data);
    if (response.data.voice_auto) {
      S.voiceError = response.data.voice_auto.error || null;
      if (S.voiceError) S.studyError = S.voiceError;
    }
  } catch {
    S.studyNotice = null;
    S.studyError = "Couldn't reach the control center.";
  } finally {
    S.studySceneBusy = false;
    renderStudy();
    renderVoice();
  }
}

async function resetStudyScene(taskId, label) {
  if (S.studySceneBusy) return;
  S.studyError = null;
  S.studyNotice = null;
  S.studySceneBusy = true;
  renderStudy();
  try {
    const response = await send("POST", "/api/study/scene", { task_id: taskId, reset: true, reset_voice: false });
    const data = response.data || {};
    if (!response.ok) {
      S.studyError = data.error || "Couldn't reset scene in Unity.";
    } else {
      const file = ((data.scene_path || data.scene || "") + "").split("/").pop();
      const name = label || taskId;
      if (taskId === "W0") S.studySelectedBlock = "warmup";
      else if (S.studySelectedBlock === "warmup") S.studySelectedBlock = studyState()?.session?.modality_blocks?.[0] || "voice_only";
      S.studySelectedTask = taskId === "W0" ? "W0" : `${S.studySelectedBlock}:${taskId}`;
      S.studyNotice = data.queued
        ? `✓ Exiting Play mode to reset ${name}${file ? ` (${file})` : ""} to pristine…`
        : `✓ Reset ${name}${file ? ` (${file})` : ""} to pristine.`;
    }
  } catch (err) {
    S.studyError = (err && err.message) || "Couldn't reach the control center.";
  } finally {
    S.studySceneBusy = false;
    renderStudy();
  }
}

async function resetAllStudyScenes(openTaskId = "W0") {
  if (S.studySceneBusy) return;
  S.studyError = null;
  S.studyNotice = null;
  S.studySceneBusy = true;
  renderStudy();
  try {
    const response = await send("POST", "/api/study/reset_scenes", { open_task_id: openTaskId, reset_voice: true });
    const data = response.data || {};
    if (!response.ok) {
      S.studyError = data.error || "Couldn't reset all scenes in Unity.";
    } else {
      const file = ((data.scene || "") + "").split("/").pop();
      const count = data.reset_count || 0;
      S.studySelectedTask = openTaskId;
      if (openTaskId === "W0") S.studySelectedBlock = "warmup";
      S.studyNotice = data.queued
        ? `✓ Exiting Play mode to reset all scenes to pristine for the next participant…`
        : `✓ Reset all ${count} scenes to pristine for the next participant${file ? ` (opened ${file})` : ""}.`;
    }
  } catch (err) {
    S.studyError = (err && err.message) || "Couldn't reach the control center.";
  } finally {
    S.studySceneBusy = false;
    renderStudy();
  }
}

function studySessionActive() {
  const sess = studyState()?.session;
  return Boolean(sess && !sess.ended_at);
}

function renderWarmup(panel, task, nextBlock, nextKey, session) {
  const busy = S.studySceneBusy;
  const v = voice();
  const inPractice = v.practice && voiceOn(v);
  const leave = async () => {
    if (busy) return;
    if (session) return selectStudyTask(nextBlock, nextKey);
    // Show setup without putting the participant in a scored room before registration.
    S.studySceneBusy = true;
    renderStudy();
    try {
      if (inPractice || jobRunning("voice")) {
        const response = await send("POST", "/api/voice/stop", {});
        if (!response.ok) throw new Error(response.data?.error || "Couldn't stop practice.");
      }
      S.studySelectedBlock = nextBlock;
      S.studySelectedTask = nextKey;
      S.studyError = S.studyNotice = S.voiceError = null;
    } catch (err) {
      S.studyError = err.message;
    } finally {
      S.studySceneBusy = false;
      renderStudy();
      renderVoice();
    }
  };
  panel.setAttribute("aria-busy", String(busy));
  panel.append(h("div", { class: "study-active" },
    h("div", { class: "study-active-copy" },
      h("p", { class: "study-active-title", text: task.title }),
      h("p", { class: "study-active-goal", text: task.goal }),
      h("p", { class: "study-active-check", text: "No participant ID, timer or recording. Take your time." }))),
    h("div", { class: "study-btn-row" },
      h("button", {
        class: "key key-primary", type: "button", disabled: busy || inPractice,
        "data-focus-key": "study-practice", onclick: () => selectStudyTask("warmup", "W0"),
      }, busy ? "Preparing…" : inPractice ? "Warm-up active" : "Start warm-up"),
      h("button", { class: "key", type: "button", disabled: busy, "data-focus-key": "study-continue", onclick: leave },
        session ? "Return to study" : "Continue to study setup"),
      session ? h("button", {
        class: "key", type: "button", disabled: busy,
        onclick: () => studyPost("/api/study/session", { action: "end" }),
      }, "End & save") : null));
  if (S.studyError) panel.append(h("p", { class: "study-error", text: S.studyError }));
  else if (S.studyNotice) panel.append(h("p", { class: "study-notice", text: S.studyNotice }));
}

function renderStudy() {
  const section = $("study");
  const panel = $("study-panel");
  if (!section || !panel) return;
  const testing = isTesting();
  section.hidden = !testing;
  if (!testing) {
    syncStudyTimer();
    return;
  }
  const info = modeInfo();
  const st = studyState();
  $("study-note").textContent = info.subtitle || "Between-subjects trial tracker and CSV logger.";
  preservingFocus(() => {
    panel.replaceChildren();
    if (!st) {
      panel.append(h("p", { class: "route-note", text: "Loading study bench…" }));
      return;
    }
    const session = st.session;
    const roomLocked = Boolean(S.studySceneBusy || session?.active_task_id || session?.recording_task_id);
    const tasks = st.tasks || [];
    const byId = Object.fromEntries(tasks.map((t) => [t.id, t]));
    const orders = st.orders || [["T1", "T2", "T3", "T4"]];
    const modalityPlans = st.modality_plans || [
      { id: "both_voice_first", label: "Both: Voice Only → Voice + Gaze (8 trials)", blocks: ["voice_only", "voice_gaze"] },
      { id: "both_gaze_first", label: "Both: Voice + Gaze → Voice Only (8 trials)", blocks: ["voice_gaze", "voice_only"] },
      { id: "voice_only", label: "Voice Only (4 trials)", blocks: ["voice_only"] },
      { id: "voice_gaze", label: "Voice + Gaze (4 trials)", blocks: ["voice_gaze"] },
    ];
    const modalityMeta = st.modality_meta || {
      warmup: { label: "Warm-Up", short: "Warm-Up", gaze_mode: "on" },
      voice_only: { label: "Voice Only (Gaze OFF)", short: "Voice Only", gaze_mode: "off" },
      voice_gaze: { label: "Voice + Gaze (Gaze ON)", short: "Voice + Gaze", gaze_mode: "on" },
    };
    const defaults = st.defaults || {};
    const is3d = appMode() === "test_3d";
    const liveSession = session && !session.ended_at ? session : null;
    const activePlan = modalityPlans.find((p) => p.id === (liveSession?.modality_plan || S.studyDraft.modality_plan)) || modalityPlans[0];
    const blocks = liveSession?.modality_blocks || activePlan.blocks || ["voice_only", "voice_gaze"];
    const scoredOrder = liveSession?.task_order || orders[S.studyDraft.order_index || 0];

    const availableBlocks = ["warmup", ...blocks];
    if (liveSession && !S.studySelectedTask && !voice().practice) {
      S.studySelectedBlock = blocks[0];
    }
    if (!availableBlocks.includes(S.studySelectedBlock)) {
      S.studySelectedBlock = blocks[0] || "warmup";
    }
    const lockedKey = session?.active_task_id || session?.recording_task_id;
    if (lockedKey && session.trials[lockedKey]) {
      S.studySelectedTask = lockedKey;
      S.studySelectedBlock = session.trials[lockedKey].modality || "warmup";
    }
    const keysForBlock = (blk) => (blk === "warmup" ? ["W0"] : scoredOrder.map((tid) => `${blk}:${tid}`));
    const currentBlockKeys = keysForBlock(S.studySelectedBlock);
    if (!S.studySelectedTask || !currentBlockKeys.includes(S.studySelectedTask)) {
      S.studySelectedTask = currentBlockKeys[0] || "W0";
    }
    const baseTaskIdOf = (tkey) => (tkey && tkey.includes(":") ? tkey.split(":")[1] : tkey);
    const practice = S.studySelectedTask === "W0";
    if (S.state?.settings && S.routingPractice !== practice) renderRouting();
    if (practice) {
      $("study-note").textContent = "W0 · Free practice · Gaze always on";
      renderWarmup(panel, byId.W0, blocks[0], keysForBlock(blocks[0])[0], liveSession);
      return;
    }

    // Top bar: participant setup or active session summary + exports
    if (!session || session.ended_at) {
      const pidInput = h("input", {
        class: "study-input",
        type: "text",
        value: S.studyDraft.participant_id,
        placeholder: "P01",
        maxlength: "32",
        "aria-label": "Participant ID",
        "data-focus-key": "study-pid",
        oninput: (e) => { S.studyDraft.participant_id = e.target.value; },
      });
      const expSelect = h("select", {
        class: "select",
        "aria-label": "3D experience group",
        "data-focus-key": "study-exp",
        onchange: (e) => { S.studyDraft.experience = e.target.value; },
      },
      h("option", { value: "novice", selected: S.studyDraft.experience === "novice" || null, text: "Novice (≤2 h)" }),
      h("option", { value: "experienced", selected: S.studyDraft.experience === "experienced" || null, text: "Experienced (≥20 h)" }));
      const orderSelect = h("select", {
        class: "select",
        "aria-label": "Latin-Square task order",
        "data-focus-key": "study-order",
        onchange: (e) => { S.studyDraft.order_index = Number(e.target.value); renderStudy(); },
      }, orders.map((ord, idx) => h("option", {
        value: String(idx),
        selected: idx === Number(S.studyDraft.order_index) || null,
        text: `Order ${idx + 1} · ${ord.join("-")}`,
      })));
      const experimenterInput = h("input", {
        class: "study-input study-input-sm",
        type: "text",
        value: S.studyDraft.experimenter_id,
        placeholder: "Exp ID",
        maxlength: "64",
        "aria-label": "Experimenter ID",
        "data-focus-key": "study-experimenter",
        oninput: (e) => { S.studyDraft.experimenter_id = e.target.value; },
      });
      const observerInput = h("input", {
        class: "study-input study-input-sm",
        type: "text",
        value: S.studyDraft.observer_id,
        placeholder: "Optional",
        maxlength: "64",
        "aria-label": "Observer ID",
        "data-focus-key": "study-observer",
        oninput: (e) => { S.studyDraft.observer_id = e.target.value; },
      });
      const devKey = is3d ? "device_3d" : "device_2d";
      const devPlaceholder = is3d ? (defaults.device_3d || "Meta Quest VR") : (defaults.device_2d || "Desktop · Mouse");
      const deviceInput = h("input", {
        class: "study-input study-input-wide",
        type: "text",
        value: S.studyDraft[devKey],
        placeholder: devPlaceholder,
        maxlength: "120",
        "aria-label": is3d ? "3D VR device" : "2D Desktop device",
        "data-focus-key": "study-device",
        oninput: (e) => { S.studyDraft[devKey] = e.target.value; },
      });
      const recCheck = h("input", {
        type: "checkbox",
        checked: Boolean(S.studyDraft.record_screen) || null,
        "data-focus-key": "study-rec-screen",
        onchange: (e) => { S.studyDraft.record_screen = Boolean(e.target.checked); },
      });
      const recAudioCheck = h("input", {
        type: "checkbox",
        checked: Boolean(S.studyDraft.record_audio) || null,
        "data-focus-key": "study-rec-audio",
        onchange: (e) => { S.studyDraft.record_audio = Boolean(e.target.checked); },
      });

      const currentGazeSource = (S.state && S.state.settings && S.state.settings.gaze_source) || "head";
      const planSelect = h("select", {
        class: "select",
        "aria-label": "Modality plan (Voice Only and Voice + Gaze blocks)",
        "data-focus-key": "study-modality-plan",
        onchange: (e) => { S.studyDraft.modality_plan = e.target.value; renderStudy(); },
      }, modalityPlans.map((p) => h("option", {
        value: p.id,
        selected: (S.studyDraft.modality_plan || "both_voice_first") === p.id || null,
        text: p.label,
      })));
      const sourceSelect = !is3d ? h("select", {
        class: "select",
        "aria-label": "2D Gaze source",
        "data-focus-key": "study-gaze-source",
        onchange: (e) => saveSetting("gaze_source", e.target.value),
      },
      h("option", { value: "head", selected: currentGazeSource === "head" || null, text: "Center Z-axis (Head gaze)" }),
      h("option", { value: "mouse", selected: currentGazeSource === "mouse" || null, text: "Mouse focus" }),
      h("option", { value: "camera", selected: currentGazeSource === "camera" || null, text: "Camera webcam" })) : null;

      const form = h("form", {
        class: "study-form-grid",
        onsubmit: async (e) => {
          e.preventDefault();
          if (S.studySceneBusy) return;
          const payload = {
            initial_trial_key: S.studySelectedTask,
            participant_id: S.studyDraft.participant_id.trim(),
            experience: S.studyDraft.experience,
            order_index: Number(S.studyDraft.order_index),
            modality_plan: S.studyDraft.modality_plan || "both_voice_first",
            experimenter_id: S.studyDraft.experimenter_id.trim(),
            observer_id: S.studyDraft.observer_id.trim(),
            record_screen: Boolean(S.studyDraft.record_screen),
            record_audio: Boolean(S.studyDraft.record_audio),
          };
          if (S.studyDraft.device_2d.trim()) payload.device_2d = S.studyDraft.device_2d.trim();
          if (S.studyDraft.device_3d.trim()) payload.device_3d = S.studyDraft.device_3d.trim();
          await studyPost("/api/study/session", payload);
        },
      },
      h("div", { class: "study-form-row" },
        h("label", { class: "study-field" }, h("span", { text: "Participant ID" }), pidInput),
        h("label", { class: "study-field" }, h("span", { text: "3D Experience" }), expSelect),
        h("label", { class: "study-field" }, h("span", { text: "Task Order" }), orderSelect),
        h("label", { class: "study-field" }, h("span", { text: "Modality Blocks" }), planSelect),
        sourceSelect ? h("label", { class: "study-field" }, h("span", { text: "2D Source" }), sourceSelect) : null,
        h("button", {
          class: "key key-primary",
          type: "submit",
          disabled: S.studySceneBusy,
          "data-focus-key": "study-start",
          title: is3d ? "Open the selected room, enter VR and turn voice on" : "Open the selected room and turn voice on",
        }, "Start session & voice")),
      h("div", { class: "study-form-row" },
        h("label", { class: "study-field" }, h("span", { text: "Experimenter" }), experimenterInput),
        h("label", { class: "study-field" }, h("span", { text: "Observer" }), observerInput),
        h("label", { class: "study-field" }, h("span", { text: is3d ? "Device (3D)" : "Device (2D)" }), deviceInput),
        h("label", { class: "study-check" }, recCheck, h("span", { text: "Record screen (720p H.264)" })),
        h("label", { class: "study-check" }, recAudioCheck, h("span", { text: "Audio (AAC 64k)" }))));

      const unityComp = component("unity");
      const vrComp = component("unity_vr");
      const canLaunchUnity = Boolean(unityComp && (unityComp.actions || []).some((a) => a.id === "launch"));
      const canEnterVr = Boolean(is3d && vrComp && (vrComp.actions || []).some((a) => a.id === "enter_vr"));
      const actions = h("div", { class: "study-actions" });
      if (canLaunchUnity) {
        actions.append(h("button", {
          class: "key",
          type: "button",
          disabled: isBusy("unity") || null,
          "data-focus-key": "study-open-unity",
          onclick: () => runAction("unity", "launch"),
        }, "Open Unity"));
      }
      if (canEnterVr) {
        actions.append(h("button", {
          class: "key",
          type: "button",
          disabled: isBusy("unity_vr") || null,
          "data-focus-key": "study-enter-vr",
          onclick: () => runAction("unity_vr", "enter_vr"),
        }, "Enter VR"));
      }
      actions.append(h("button", {
        class: "key",
        type: "button",
        disabled: S.studySceneBusy || null,
        "data-focus-key": "study-reset-all-scenes",
        title: "Restore W0 and T1–T4 from pristine backups for the next participant",
        onclick: () => resetAllStudyScenes("W0"),
      }, "Reset all scenes"));
      if (session && session.ended_at) {
        actions.append(
          h("a", { class: "key", href: "/api/study/export.csv", download: "gazevoice_study_trials.csv" }, "Export Trials CSV"),
          h("a", { class: "key", href: "/api/study/export_goals.csv", download: "gazevoice_study_goals.csv" }, "Export Goals CSV"),
        );
      }
      panel.append(h("div", { class: "study-bar" }, form, actions));
      if (st.studies_dir) {
        panel.append(h("p", {
          class: "route-note",
          text: session && session.ended_at
            ? `Saved ${session.participant_id} (${session.condition}) → ${session.csv_path} · ${session.goals_csv_path}`
            : `Study data folder: ${st.studies_dir}`,
        }));
      } else if (session && session.ended_at) {
        panel.append(h("p", {
          class: "route-note",
          text: `Saved ${session.participant_id} (${session.condition}) → ${session.csv_path} · ${session.goals_csv_path}`,
        }));
      }
    } else {
      const unityComp = component("unity");
      const vrComp = component("unity_vr");
      const canLaunchUnity = Boolean(unityComp && (unityComp.actions || []).some((a) => a.id === "launch"));
      const canEnterVr = Boolean(is3d && vrComp && (vrComp.actions || []).some((a) => a.id === "enter_vr"));
      const liveGazeMode = (S.state && S.state.settings && S.state.settings.gaze_mode) || session.gaze_mode || "on";
      const liveGazeOn = liveGazeMode !== "off";
      panel.append(h("div", { class: "study-bar" },
        h("div", { class: "study-session-id" },
          h("span", {}, h("b", { text: "Cond " }), (session.condition || session.group).toUpperCase()),
          h("span", {}, h("b", { text: "Gaze " }), liveGazeOn ? (liveGazeMode === "shadow" ? "WATCH" : "ON") : "OFF"),
          h("span", {}, h("b", { text: "Participant " }), session.participant_id),
          h("span", {}, h("b", { text: "Skill " }), session.experience),
          session.experimenter_id ? h("span", {}, h("b", { text: "Exp " }), session.experimenter_id) : null,
          h("span", {}, h("b", { text: "Order " }), session.task_order.join(" → "))),
        h("div", { class: "study-actions" },
          h("button", {
            class: "key",
            type: "button",
            "data-focus-key": "study-gaze-toggle",
            disabled: S.studySceneBusy,
            title: liveGazeOn ? "Switch to Without Gaze (voice only)" : "Switch to With Gaze (liquid focus reticle on)",
            onclick: () => saveSetting("gaze_mode", liveGazeOn ? "off" : "on"),
          }, liveGazeOn ? "Gaze: ON" : "Gaze: OFF"),
          canLaunchUnity ? h("button", {
            class: "key",
            type: "button",
            disabled: isBusy("unity") || null,
            "data-focus-key": "study-open-unity",
            onclick: () => runAction("unity", "launch"),
          }, "Open Unity") : null,
          canEnterVr ? h("button", {
            class: "key",
            type: "button",
            disabled: isBusy("unity_vr") || null,
            "data-focus-key": "study-enter-vr",
            onclick: () => runAction("unity_vr", "enter_vr"),
          }, "Enter VR") : null,
          h("button", {
            class: "key",
            type: "button",
            disabled: roomLocked,
            "data-focus-key": "study-reset-all-scenes",
            title: "Restore W0 and T1–T4 from pristine backups for the next participant",
            onclick: () => resetAllStudyScenes("W0"),
          }, "Reset all scenes"),
          h("a", { class: "key", href: "/api/study/export.csv", download: "gazevoice_study_trials.csv" }, "Trials CSV"),
          h("a", { class: "key", href: "/api/study/export_goals.csv", download: "gazevoice_study_goals.csv" }, "Goals CSV"),
          h("button", {
            class: "key",
            type: "button",
            "data-focus-key": "study-end",
            disabled: S.studySceneBusy,
            onclick: async () => {
              if (await studyPost("/api/study/session", { action: "end" })) {
                S.studySelectedBlock = "warmup";
                S.studySelectedTask = "W0";
                renderStudy();
              }
            },
          }, "End & save"))));
      if (session.csv_path || st.studies_dir) {
        panel.append(h("p", {
          class: "route-note",
          text: session.csv_path
            ? `Saving live to: ${session.csv_path}`
            : `Study data folder: ${st.studies_dir}`,
        }));
      }
    }

    if (S.studyError) panel.append(h("p", { class: "study-error", text: S.studyError }));
    if (S.studyNotice) panel.append(h("p", { class: "study-notice", text: S.studyNotice }));

    // Modality Block Switcher: Warm-Up (W0) | Block 1 (Voice Only) | Block 2 (Voice + Gaze)
    const blockTabs = h("div", { class: "study-blocks", role: "tablist", "aria-label": "Study modality blocks" },
      availableBlocks.map((blk, idx) => {
        const meta = modalityMeta[blk] || { label: blk, short: blk, gaze_mode: "on" };
        const selected = S.studySelectedBlock === blk;
        const blkKeys = keysForBlock(blk);
        const doneCount = liveSession
          ? blkKeys.filter((k) => session.trials[k] && ["passed", "partial", "failed"].includes(session.trials[k].status)).length
          : 0;
        const anyRunning = session && blkKeys.includes(session.active_task_id);
        const badge = blk === "warmup" ? "W0 · Free practice" : `Block ${idx} · ${meta.label}`;
        return h("button", {
          class: "study-block-btn",
          type: "button",
          role: "tab",
          "aria-selected": String(selected),
          "data-selected": String(selected),
          "data-modality": blk,
          "data-focus-key": `study-block-${blk}`,
          disabled: roomLocked,
          onclick: () => selectStudyTask(blk, blkKeys[0]),
        },
        h("span", { class: "led", "data-led": anyRunning ? "rec" : (doneCount === blkKeys.length && blkKeys.length > 0 ? "live" : "off"), "aria-hidden": "true" }),
        h("span", { class: "study-block-label", text: badge }),
        blk === "warmup" ? null : h("span", { class: "study-block-count", text: `${doneCount}/${blkKeys.length}` }));
      }));
    panel.append(blockTabs);

    // Channel buttons for the active block (W0, or T1–T4 for Voice Only / Voice + Gaze)
    const taskRow = h("div", { class: "study-tasks", role: "tablist", "aria-label": "Room tasks" },
      currentBlockKeys.map((tkey) => {
        const tid = baseTaskIdOf(tkey);
        const task = byId[tid];
        if (!task) return null;
        const trial = liveSession ? liveSession.trials[tkey] : null;
        const status = trial ? trial.status : "pending";
        const selected = S.studySelectedTask === tkey;
        const goalText = trial ? `${trial.goal_success_count}/${trial.goal_total} goals` : `${(task.goals || []).length} goals`;
        const modTag = S.studySelectedBlock === "voice_only" ? "Voice" : S.studySelectedBlock === "voice_gaze" ? "Voice+Gaze" : "Practice";
        return h("button", {
          class: "study-task-btn",
          type: "button",
          role: "tab",
          "aria-selected": String(selected),
          "data-selected": String(selected),
          "data-focus-key": `study-task-${tkey}`,
          disabled: roomLocked,
          onclick: () => selectStudyTask(S.studySelectedBlock, tkey),
        },
        h("div", { class: "study-task-top" },
          h("span", { class: "study-task-code", text: `${task.id} · ${modTag}` }),
          h("span", { class: "led", "data-led": taskLed(status), "aria-hidden": "true" })),
        h("span", { class: "study-task-name", text: task.short }),
        h("div", { class: "study-task-meta" },
          h("span", { class: "study-task-time", "data-task-time": tkey, text: trial ? fmtElapsed(liveTaskElapsed(trial)) : "00:00.0" }),
          h("span", { class: "study-task-goals", text: goalText })));
      }));
    panel.append(taskRow);

    // Quick per-scene & full reset bar for clean transitions between blocks / participants
    const resetIds = ["W0", "T1", "T2", "T3", "T4"].filter((tid) => byId[tid]);
    panel.append(h("div", { class: "study-reset-bar", role: "group", "aria-label": "Reset study scenes" },
      h("span", { class: "study-reset-label", text: "Reset scene:" }),
      resetIds.map((tid) => h("button", {
        class: "key key-quiet",
        type: "button",
        disabled: roomLocked,
        "data-focus-key": `study-reset-scene-${tid}`,
        title: `Restore ${tid} (${(byId[tid].scene_path || "").split("/").pop()}) from pristine backup and open it`,
        onclick: () => resetStudyScene(tid, tid),
      }, `Reset ${tid}`)),
      h("button", {
        class: "key",
        type: "button",
        disabled: roomLocked,
        "data-focus-key": "study-reset-all-bar",
        title: "Restore all scenes (W0, T1–T4) from pristine backups before starting the next block or participant",
        onclick: () => resetAllStudyScenes("W0"),
      }, "Reset all (next block / person)")));

    // Selected task readout + live timing breakdown
    const activeBaseId = baseTaskIdOf(S.studySelectedTask);
    const activeTask = byId[activeBaseId] || tasks[0];
    const activeTrial = liveSession && S.studySelectedTask ? liveSession.trials[S.studySelectedTask] : null;
    const activeTrialKey = activeTrial ? (activeTrial.trial_key || S.studySelectedTask) : S.studySelectedTask;
    const activeModMeta = modalityMeta[S.studySelectedBlock] || modalityMeta.warmup;
    if (activeTask) {
      const elapsedNow = activeTrial ? liveTaskElapsed(activeTrial) : 0;
      const aiWaitNow = activeTrial ? Number(activeTrial.ai_wait_time_s) || 0 : 0;
      const activeUserNow = Math.max(0, elapsedNow - aiWaitNow);
      const sceneFile = (activeTask.scene_path || "").split("/").pop();
      panel.append(h("div", { class: "study-active" },
        h("div", { class: "study-active-copy" },
          h("div", { class: "study-active-head" },
            h("p", { class: "study-active-title", text: `${activeTask.id} [${activeModMeta.short}]: ${activeTask.title}` })),
          h("p", { class: "study-active-goal", text: activeTask.goal }),
          h("p", { class: "study-active-check", text: `Pass check: ${activeTask.acceptance}` }),
          h("div", { class: "study-timing-strip" },
            h("span", {}, "Modality: ", h("strong", { text: activeModMeta.label })),
            activeTrial ? h("span", {}, "Active user: ", h("strong", { id: "study-active-user", text: `${activeUserNow.toFixed(1)} s` })) : null,
            activeTrial ? h("span", {}, "AI wait: ", h("strong", { text: `${aiWaitNow.toFixed(1)} s` })) : null,
            activeTrial ? h("span", {}, "Mean latency: ", h("strong", { text: activeTrial.latency_ms !== null ? `${activeTrial.latency_ms.toFixed(0)} ms` : "—" })) : null,
            h("span", {}, "Room: ", h("strong", { text: activeTask.room_id || (activeTrial ? activeTrial.room_id : activeTask.id) })),
            sceneFile ? h("span", {}, "Scene: ", h("strong", { text: sceneFile })) : null,
            h("button", {
              class: "key key-quiet",
              type: "button",
              disabled: roomLocked,
              "data-focus-key": "study-load-scene",
              title: "Restore this task's pristine Unity scene and open it",
              onclick: () => resetStudyScene(activeTask.id, activeTask.id),
            }, "Reset & load scene"))),
        h("div", { class: "study-timer", id: "study-timer", text: activeTrial ? fmtElapsed(elapsedNow) : "00:00.0" })));
    }

    if (session && activeTrial) {
      const running = activeTrial.status === "running";
      const otherRunning = session.active_task_id && session.active_task_id !== activeTrialKey;
      const rec = activeTrial.recording || {};
      const recActive = session.recording_task_id === activeTrialKey;
      const goalPct = activeTrial.goal_total ? Math.round(activeTrial.goal_accuracy * 100) : 0;

      // Primary actions + manual screen recording toggle
      if (!session.ended_at) {
        panel.append(h("div", { class: "study-btn-row" },
          h("button", {
            class: "key key-primary",
            type: "button",
            disabled: roomLocked,
            title: otherRunning ? `Finish or reset ${session.active_task_id} first` : `Starts timer and sets Gaze ${activeModMeta.gaze_mode.toUpperCase()}`,
            "data-focus-key": "study-task-start",
            onclick: () => studyPost("/api/study/task", { action: "start", trial_key: activeTrialKey, task_id: activeTrial.task_id }),
          }, running ? "Running…" : S.studySceneBusy ? "Preparing…" : `Start (${activeModMeta.short})`),
          h("button", {
            class: "key",
            type: "button",
            "data-focus-key": "study-task-pass",
            disabled: S.studySceneBusy,
            onclick: () => studyPost("/api/study/task", { action: "complete", trial_key: activeTrialKey, task_id: activeTrial.task_id }),
          }, "Mark pass"),
          h("button", {
            class: "key",
            type: "button",
            "data-focus-key": "study-task-partial",
            disabled: S.studySceneBusy,
            onclick: () => studyPost("/api/study/task", { action: "partial", trial_key: activeTrialKey, task_id: activeTrial.task_id }),
          }, "Partial"),
          h("button", {
            class: "key",
            type: "button",
            "data-focus-key": "study-task-fail",
            disabled: S.studySceneBusy,
            onclick: () => studyPost("/api/study/task", { action: "fail", trial_key: activeTrialKey, task_id: activeTrial.task_id }),
          }, "Mark fail"),
          h("button", {
            class: "key key-quiet",
            type: "button",
            "data-focus-key": "study-task-reset",
            disabled: S.studySceneBusy,
            onclick: () => studyPost("/api/study/task", { action: "reset", trial_key: activeTrialKey, task_id: activeTrial.task_id }),
          }, "Reset trial + scene"),
          st.recording_available ? h("button", {
            class: recActive ? "key study-rec-btn" : "key",
            type: "button",
            "data-focus-key": "study-rec-toggle",
            disabled: S.studySceneBusy,
            onclick: () => studyPost("/api/study/recording", {
              action: recActive ? "stop" : "start",
              trial_key: activeTrialKey,
              task_id: activeTrial.task_id,
            }),
          }, recActive ? "■ Stop rec" : "● Start rec") : null,
          h("span", {
            class: rec.status === "recording" ? "study-badge-rec" : rec.status === "error" ? "study-badge-warn" : "study-badge-info",
            title: rec.error || "",
            text: recStatusLabel(rec),
          })));
      }

      // Per-goal ground-truth checklist
      const goals = activeTrial.goals || [];
      if (goals.length) {
        panel.append(h("div", { class: "study-goals" },
          h("div", { class: "study-goals-head" },
            h("span", { class: "study-section-label", text: `Sub-goals (${activeTrial.goal_success_count}/${activeTrial.goal_total} · ${goalPct}%)` }),
            h("span", { class: "study-goal-meta", text: `First attempt: ${activeTrial.first_attempt_success ? "Yes" : "No"} · Partial: ${activeTrial.partial_success ? "Yes" : "No"}` })),
          h("div", { class: "study-goals-list" }, goals.map((g) => {
            const target = g.target_part_id ? `${g.target_object_id}.${g.target_part_id}` : g.target_object_id;
            return h("label", { class: "study-goal-item" },
              h("input", {
                type: "checkbox",
                checked: Boolean(g.goal_success) || null,
                "data-focus-key": `study-goal-${activeTrialKey}-${g.goal_id}`,
                onchange: (e) => studyPost("/api/study/task", {
                  action: "adjust",
                  trial_key: activeTrialKey,
                  task_id: activeTrial.task_id,
                  goals: { [g.goal_id]: Boolean(e.target.checked) },
                }),
              }),
              h("span", { class: "study-goal-id", text: g.goal_id }),
              h("span", { class: "study-goal-desc", text: `${target} · ${g.target_property} → ${g.target_value} (${g.tolerance})` }));
          }))));
      }

      // Error & recovery steppers + auto system metrics
      panel.append(h("div", { class: "study-controls" },
        h("div", { class: "study-btn-row" },
          studyStepper("Wrong-obj", "wrong_object_edit_count", activeTrial.wrong_object_edit_count, activeTrialKey),
          studyStepper("Unintended", "unintended_change_count", activeTrial.unintended_change_count, activeTrialKey),
          studyStepper("Wrong-attr", "wrong_attribute_or_value", activeTrial.wrong_attribute_or_value, activeTrialKey),
          studyStepper("Retry", "retry_count", activeTrial.retry_count, activeTrialKey),
          studyStepper("Repair", "repair_count", activeTrial.repair_count, activeTrialKey)),
        h("div", { class: "study-auto-strip" },
          h("span", {}, "Cmds: ", h("strong", { text: String(activeTrial.message_count) })),
          h("span", {}, "Undo: ", h("strong", { text: String(activeTrial.undo_count) })),
          h("span", {}, "Stop: ", h("strong", { text: String(activeTrial.spoken_stop_count) })),
          h("span", {}, "Errors: ", h("strong", { text: String(activeTrial.error_events_total) })),
          h("span", {}, "Model retry: ", h("strong", { text: String(activeTrial.model_retry_count) })),
          h("span", {}, "Gaze fallback: ", h("strong", { text: String(activeTrial.gaze_fallback_count) })))));

      // Trial quality row
      const noteInput = h("input", {
        class: "study-note-input",
        type: "text",
        value: activeTrial.notes || "",
        placeholder: "Optional moderator note for this task…",
        "aria-label": "Task note",
        "data-focus-key": `study-note-${activeTrialKey}`,
        onchange: (e) => studyPost("/api/study/task", { action: "adjust", trial_key: activeTrialKey, task_id: activeTrial.task_id, notes: e.target.value }),
      });
      const scoredByInput = h("input", {
        class: "study-input study-input-sm",
        type: "text",
        value: activeTrial.scored_by || "",
        placeholder: "Scored by",
        maxlength: "64",
        "aria-label": "Scored by",
        "data-focus-key": `study-scored-by-${activeTrialKey}`,
        onchange: (e) => studyPost("/api/study/task", { action: "adjust", trial_key: activeTrialKey, task_id: activeTrial.task_id, scored_by: e.target.value }),
      });
      panel.append(h("div", { class: "study-controls" },
        h("div", { class: "study-btn-row" },
          h("label", { class: "study-check" },
            h("input", {
              type: "checkbox",
              checked: Boolean(activeTrial.rescue) || null,
              "data-focus-key": `study-rescue-${activeTrialKey}`,
              onchange: (e) => studyPost("/api/study/task", { action: "adjust", trial_key: activeTrialKey, task_id: activeTrial.task_id, rescue: Boolean(e.target.checked) }),
            }),
            h("span", { text: "Rescue" })),
          h("label", { class: "study-check" },
            h("input", {
              type: "checkbox",
              checked: Boolean(activeTrial.technical_failure) || null,
              "data-focus-key": `study-techfail-${activeTrialKey}`,
              onchange: (e) => studyPost("/api/study/task", { action: "adjust", trial_key: activeTrialKey, task_id: activeTrial.task_id, technical_failure: Boolean(e.target.checked) }),
            }),
            h("span", { text: "Tech failure" })),
          scoredByInput),
        noteInput));

      // Recording metadata strip
      const comp = rec.compression || session.recording_compression || {};
      const recDetails = [
        `${(comp.video_codec || "h264").toUpperCase()}`,
        `CRF ${comp.crf ?? 28}`,
        comp.preset || "medium",
        comp.resolution || "1280x720",
        `${comp.fps ?? 30}fps`,
        comp.pixel_format || "yuv420p",
        `audio: ${comp.audio || "none"}`,
        comp.movflags || "+faststart",
      ].join(" · ");
      const recPath = rec.unity_screen_recording_compressed_path || rec.unity_screen_recording_path || "";
      const recStat = [
        rec.unity_screen_recording_duration_s !== null && rec.unity_screen_recording_duration_s !== undefined
          ? `${rec.unity_screen_recording_duration_s.toFixed(1)} s` : null,
        rec.unity_screen_recording_size_mb !== null && rec.unity_screen_recording_size_mb !== undefined
          ? `${rec.unity_screen_recording_size_mb.toFixed(2)} MB` : null,
        recPath || null,
      ].filter(Boolean).join(" · ");
      panel.append(h("div", { class: "study-rec-bar" },
        h("span", { text: `Recording (${recDetails})` }),
        recStat ? h("span", { class: "study-rec-path", text: recStat }) : null,
        rec.error ? h("span", { class: "study-error", text: rec.error }) : null));
    }

    // Collapsible Session Control & Withdrawal drawer
    if (session) {
      const ctrl = session.session_control || {};
      const stages = st.withdraw_stages || ["", "consent", "warmup", "T1", "T2", "T3", "T4", "questionnaire", "other"];
      panel.append(h("details", { class: "study-drawer" },
        h("summary", { text: `Session control & withdrawal${ctrl.withdrawn ? " · WITHDRAWN" : ctrl.protocol_deviation || ctrl.quality_issue ? " · FLAGGED" : ""}` }),
        h("div", { class: "study-drawer-body" },
          h("div", { class: "study-btn-row" },
            h("label", { class: "study-check" },
              h("input", {
                type: "checkbox",
                checked: Boolean(ctrl.protocol_deviation) || null,
                onchange: (e) => studyPost("/api/study/session", { action: "update", protocol_deviation: Boolean(e.target.checked) }),
              }),
              h("span", { text: "Protocol deviation" })),
            h("label", { class: "study-check" },
              h("input", {
                type: "checkbox",
                checked: Boolean(ctrl.quality_issue) || null,
                onchange: (e) => studyPost("/api/study/session", { action: "update", quality_issue: Boolean(e.target.checked) }),
              }),
              h("span", { text: "Quality issue" })),
            h("label", { class: "study-check" },
              h("input", {
                type: "checkbox",
                checked: Boolean(ctrl.data_missing_flag) || null,
                onchange: (e) => studyPost("/api/study/session", { action: "update", data_missing_flag: Boolean(e.target.checked) }),
              }),
              h("span", { text: "Data missing" })),
            h("label", { class: "study-check" },
              h("input", {
                type: "checkbox",
                checked: Boolean(ctrl.withdrawn) || null,
                onchange: (e) => studyPost("/api/study/session", { action: "update", withdrawn: Boolean(e.target.checked) }),
              }),
              h("span", { text: "Withdrawn" })),
            h("select", {
              class: "select",
              "aria-label": "Withdraw stage",
              onchange: (e) => studyPost("/api/study/session", { action: "update", withdraw_stage: e.target.value }),
            }, stages.map((stg) => h("option", {
              value: stg,
              selected: (ctrl.withdraw_stage || "") === stg || null,
              text: stg ? `Stage: ${stg}` : "Withdraw stage…",
            })))),
          h("div", { class: "study-form-row" },
            h("input", {
              class: "study-note-input",
              type: "text",
              value: ctrl.interruption_text || "",
              placeholder: "Interruption description…",
              "aria-label": "Interruption description",
              "data-focus-key": "study-interruption",
              onchange: (e) => studyPost("/api/study/session", { action: "update", interruption_text: e.target.value }),
            }),
            h("input", {
              class: "study-note-input",
              type: "text",
              value: ctrl.withdraw_reason || "",
              placeholder: "Withdraw reason (if withdrawn)…",
              "aria-label": "Withdraw reason",
              "data-focus-key": "study-withdraw-reason",
              onchange: (e) => studyPost("/api/study/session", { action: "update", withdraw_reason: e.target.value }),
            })))));
    }

    if (session && session.summary) {
      const sm = session.summary;
      const bsm = session.block_summaries || {};
      const blockRows = Object.entries(bsm).map(([mod, s2]) => {
        const label = (modalityMeta[mod] && modalityMeta[mod].short) || mod;
        return h("div", { class: "study-summary study-summary-block" },
          h("span", {}, h("strong", { text: `${label}:` })),
          h("span", {}, "Done: ", h("strong", { text: `${s2.completed}/${s2.scored_total}` })),
          h("span", {}, "Pass: ", h("strong", { text: String(s2.passed) })),
          h("span", {}, "Acc: ", h("strong", { text: s2.mean_goal_accuracy != null ? `${Math.round(s2.mean_goal_accuracy * 100)}%` : "—" })),
          h("span", {}, "Time: ", h("strong", { text: s2.mean_time_s != null ? `${s2.mean_time_s.toFixed(1)} s` : "—" })),
          h("span", {}, "Cmds: ", h("strong", { text: String(s2.total_commands) })),
          h("span", {}, "Errors: ", h("strong", { text: String(s2.total_errors ?? s2.total_wrong_edits) })));
      });
      panel.append(...blockRows, h("div", { class: "study-summary" },
        h("span", {}, "Total scored: ", h("strong", { text: `${sm.completed}/${sm.scored_total}` })),
        h("span", {}, "Passed: ", h("strong", { text: String(sm.passed) })),
        h("span", {}, "Partial: ", h("strong", { text: String(sm.partial || 0) })),
        h("span", {}, "Goal acc: ", h("strong", { text: sm.mean_goal_accuracy !== null && sm.mean_goal_accuracy !== undefined ? `${Math.round(sm.mean_goal_accuracy * 100)}%` : "—" })),
        h("span", {}, "Mean time: ", h("strong", { text: sm.mean_time_s !== null ? `${sm.mean_time_s.toFixed(1)} s` : "—" })),
        h("span", {}, "Latency: ", h("strong", { text: sm.mean_latency_ms !== null && sm.mean_latency_ms !== undefined ? `${sm.mean_latency_ms.toFixed(0)} ms` : "—" })),
        h("span", {}, "Cmds: ", h("strong", { text: String(sm.total_commands) })),
        h("span", {}, "Undos: ", h("strong", { text: String(sm.total_undos) })),
        h("span", {}, "Stops: ", h("strong", { text: String(sm.total_stops) })),
        h("span", {}, "Errors: ", h("strong", { text: String(sm.total_errors ?? sm.total_wrong_edits) })),
        h("span", {}, "Gaze fb: ", h("strong", { text: String(sm.total_gaze_fallbacks || 0) }))));
    }
    panel.setAttribute("aria-busy", String(S.studySceneBusy));
    if (S.studySceneBusy) {
      for (const control of panel.querySelectorAll("input, select, textarea, button")) control.disabled = true;
    }
  });
  syncStudyTimer();
}

// ---------- header ----------

function renderHeader() {
  const mode = modeInfo();
  const testing = isTesting();
  document.body.dataset.mode = appMode();
  const badge = $("mode-badge");
  if (badge) {
    badge.hidden = !testing || !mode.badge;
    badge.textContent = mode.badge || "";
  }
  const brandSub = $("brand-sub");
  if (brandSub) brandSub.textContent = testing ? mode.label : "Control center";
  document.title = testing ? `GazeVoice · ${mode.label}` : "GazeVoice · Control center";

  const led = $("chain-led");
  const title = $("chain-title");
  const sub = $("chain-sub");
  if (S.offline) {
    led.dataset.led = "fault";
    title.textContent = "Can't reach the control center";
    sub.textContent = "Start it again with python3 -m gazevoice, then refresh";
  } else if (!S.state) {
    led.dataset.led = "off";
    title.textContent = "Checking your setup…";
    sub.textContent = "Reading each component on this computer";
  } else {
    const stages = S.state.workflow;
    const ready = stages.filter((s) => s.health === "ready").length;
    const fault = stages.some((s) => s.health === "error");
    const checking = stages.some((s) => s.health === "checking");
    const brain = S.state.brain
      ? `Brain: ${nameOf(S.state.brain)}`
      : S.state.brain_pending ? "Brain: checking…" : "No brain logged in yet";
    if (checking) {
      led.dataset.led = "busy";
      title.textContent = "Still checking your setup…";
      sub.textContent = `${brain} · ${ready} of ${stages.length} stages ready so far`;
    } else {
      led.dataset.led = ready === stages.length ? "live" : fault ? "fault" : "standby";
      title.textContent = ready === stages.length
        ? "Workflow ready"
        : `${plural(stages.length - ready, "stage")} need${stages.length - ready === 1 ? "s" : ""} attention`;
      sub.textContent = `${brain} · ${ready} of ${stages.length} stages ready`;
    }
  }

  const check = $("check-all");
  const workflow = component("workflow");
  const offered = workflow && workflow.actions.find((a) => a.id === "check");
  check.hidden = !offered;
  if (offered) {
    const running = jobRunning("workflow");
    const armed = S.armed && S.armed.cid === "workflow" && S.armed.until > Date.now();
    check.disabled = isBusy("workflow");
    check.title = anyUnitRunning() ? "Wait for the running unit to finish" : "";
    check.toggleAttribute("data-armed", Boolean(armed));
    check.firstChild.textContent = running ? "Checking… " : armed ? "Confirm check " : "Check everything ";
    if (armed && offered.confirm) sub.textContent = offered.confirm;
  }
  renderLink();
}

function renderLink() {
  const map = { live: ["live", "Live"], connecting: ["standby", "Connecting"], reconnecting: ["standby", "Reconnecting"] };
  const [led, word] = map[S.link] || map.connecting;
  $("link-led").dataset.led = led;
  $("link-word").textContent = word;
}

// ---------- signal path ----------

function renderChain() {
  const chain = $("chain");
  chain.replaceChildren();
  if (!S.state) {
    for (const label of ["Microphone", "Speech-to-text", "Refiner", "Editor", "Blender"]) {
      chain.append(h("li", { class: "stage skeleton", "aria-busy": "true" },
        h("div", { class: "stage-top" }, h("span", { class: "led", "data-led": "off" }),
          h("span", { class: "stage-word", text: "Checking…" })),
        h("span", { class: "stage-name", text: label })));
    }
    return;
  }
  for (const stage of S.state.workflow) {
    const health = HEALTH[stage.health] || HEALTH.missing;
    const test = S.stageTests.get(stage.id);
    const parts = stage.parts.map((p) => (p === "brain" ? nameOf("brain") : nameOf(p)));
    const li = h("li", {
      class: "stage",
      tabindex: "0",
      role: "button",
      "data-health": stage.health,
      "data-test": test || null,
      "data-focus-key": `stage-${stage.id}`,
      "aria-label": `${stage.label}: ${health.word}. Uses ${parts.join(", ")}. Show in rack.`,
      onclick: () => spotlight(stage.parts),
      onkeydown: (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          spotlight(stage.parts);
        }
      },
    },
      h("div", { class: "stage-top" },
        h("span", { class: "led", "data-led": health.led, "aria-hidden": "true" }),
        h("span", { class: "stage-word", text: test === "testing" ? "Testing…" : health.word })),
      h("span", { class: "stage-name", text: stage.label }),
      parts.length === 1 && parts[0] === stage.label ? null : h("span", { class: "stage-parts", text: parts.join(" + ") }));
    if (stage.id === "listen") {
      const level = micLevel();
      if (level !== null) li.append(meter(level));
    }
    chain.append(li);
  }
}

function meter(dbfs) {
  // 12 segments from -60 dBFS to 0 dBFS; the top two warn, the last clips.
  const lit = Math.max(0, Math.min(12, Math.round(((dbfs + 60) / 60) * 12)));
  const bars = Array.from({ length: 12 }, (_, i) =>
    h("i", { "data-on": i < lit || null, "data-hot": i >= 9 || null, "data-clip": i === 11 || null }));
  return h("div", {},
    h("div", { class: "meter", "aria-hidden": "true" }, bars),
    h("span", { class: "meter-label", text: `Last test ${dbfs.toFixed(1)} dBFS` }));
}

function spotlight(ids) {
  const targets = ids.map((id) => document.querySelector(`.unit[data-cid="${CSS.escape(id)}"]`)).filter(Boolean);
  if (!targets.length) return;
  S.spotlight = new Set(ids);
  for (const el of document.querySelectorAll(".unit[data-spotlight]")) el.removeAttribute("data-spotlight");
  for (const el of targets) el.setAttribute("data-spotlight", "");
  targets[0].scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
  clearTimeout(spotlight.timer);
  spotlight.timer = setTimeout(() => {
    S.spotlight = null;
    for (const el of document.querySelectorAll(".unit[data-spotlight]")) el.removeAttribute("data-spotlight");
  }, 2400);
}

// ---------- rack ----------

function renderRack() {
  const rack = $("rack");
  rack.replaceChildren();
  if (S.offline && !S.state) {
    rack.append(h("div", { class: "offline" },
      "The control center isn't answering. In Terminal, run ",
      h("code", { text: "python3 -m gazevoice" }), " in the project folder, then refresh this page."));
    return;
  }
  if (!S.state) {
    for (let i = 0; i < 6; i += 1) {
      rack.append(h("div", { class: "unit skeleton", "aria-hidden": "true" },
        h("div", { class: "unit-id" }, h("span", { class: "bar" }), h("span", { class: "bar short" })),
        h("span", { class: "bar short" }),
        h("div", { class: "readout" }, h("span", { class: "bar" }), h("span", { class: "bar short" })),
        h("span", {})));
    }
    return;
  }
  const placed = new Set();
  const host = S.state.settings ? S.state.settings.voice_host : "blender";
  // Blender hides Unity and Unity VR; Unity hides Blender and Unity VR; Unity VR hides only Blender.
  const offShelves = host === "unity_vr" ? ["Blender"] : host === "unity" ? ["Blender", "Unity VR"] : ["Unity", "Unity VR"];
  // ML-Agents trains in Unity mode only, so Unity VR leaves it off its Unity shelf.
  const offUnits = host === "unity_vr" ? ["mlagents"] : [];
  const testingOff = appMode() === "test_3d" ? ["mlagents", "gaze"] : appMode() === "test_2d" ? ["mlagents"] : [];
  for (const group of GROUPS.filter((item) => !offShelves.includes(item.label))) {
    const ids = group.providers ? [...group.ids, ...components().filter((c) => c.provider).map((c) => c.id)] : group.ids;
    const units = ids.filter((id) => !offUnits.includes(id)).map(component).filter(Boolean).filter((c) => !testingOff.includes(c.id));
    if (!units.length) continue;
    units.forEach((c) => placed.add(c.id));
    rack.append(shelf(group.label, group.hint, units));
  }
  const hidden = new Set([...GROUPS.filter((item) => offShelves.includes(item.label)).flatMap((item) => item.ids), ...offUnits]);
  testingOff.forEach((id) => hidden.add(id));
  const others = components().filter((c) => !placed.has(c.id) && c.id !== "workflow" && !hidden.has(c.id));
  if (others.length) rack.append(shelf("Other", "", others));
}

function shelf(label, hint, units) {
  return h("section", { class: "shelf", "aria-label": label },
    h("div", { class: "shelf-head" }, h("h3", { text: label }), hint ? h("span", { text: hint }) : null),
    units.map(unit));
}

function unit(comp) {
  const health = HEALTH[comp.health] || HEALTH.missing;
  const busy = isBusy(comp.id);
  const working = isWorking(comp.id);
  const armed = S.armed && S.armed.cid === comp.id && S.armed.until > Date.now() ? S.armed : null;
  const flash = S.flash.get(comp.id);

  const specs = comp.details.filter(([k]) => !HIDDEN_DETAILS.has(k));
  const form = comp.provider && S.editing.has(comp.id) && !armed ? providerForm(comp) : null;
  const readout = h("div", { class: "readout" },
    armed
      ? h("p", { class: "confirm-text", text: confirmText(comp, armed.aid) })
      : h("p", { class: "summary", text: working ? `${runningLabel(comp.id)}…` : comp.summary }),
    specs.length
      ? h("dl", { class: "specs" }, specs.map(([k, v]) => h("div", {}, h("dt", { text: k }), h("dd", { text: v, title: v }))))
      : null,
    flash ? h("p", { class: "last", "data-tone": flash.tone, text: flash.text }) : lastLine(comp.id),
    form);

  return h("article", {
    class: "unit",
    "data-cid": comp.id,
    "data-health": comp.health,
    "data-spotlight": S.spotlight && S.spotlight.has(comp.id) ? "" : null,
    "aria-label": `${comp.name}: ${health.word}`,
  },
    h("div", { class: "unit-id" },
      h("span", { class: "tape", text: comp.name }),
      h("span", { class: "role", text: comp.role })),
    h("div", { class: "unit-status" },
      h("span", { class: "led", "data-led": working ? "busy" : health.led, "aria-hidden": "true" }),
      h("span", { text: working ? "Working" : health.word })),
    readout,
    keys(comp, busy, armed));
}

function runningLabel(cid) {
  const job = runningJob(cid);
  if (job) return `${actionLabel(cid, job.action)} running`;
  return S.workflowStep === cid ? "Being tested by Check everything" : "Working";
}

function confirmText(comp, aid) {
  if (aid === "remove") {
    return `Remove ${comp.name} and delete its key from your system credential store? Steps that use it go back to Auto.`;
  }
  const spec = comp.actions.find((a) => a.id === aid);
  return spec && spec.confirm ? spec.confirm : `Run “${aid}”?`;
}

function lastLine(cid) {
  const job = lastFinishedJob(cid);
  if (!job) return null;
  const when = ago(job.finished_at || job.started_at);
  const label = actionLabel(cid, job.action);
  if (job.state === "failed") {
    return h("p", { class: "last", "data-tone": "bad", text: `${label} failed ${when}: ${job.error}` });
  }
  return h("p", { class: "last", "data-tone": "ok", text: `${label} · ${resultLine(job)} · ${when}` });
}

function keys(comp, busy, armed) {
  const wrap = h("div", { class: "unit-keys" });
  if (armed) {
    wrap.append(
      h("button", {
        class: "key key-primary",
        type: "button",
        "data-armed": "",
        "data-focus-key": `${comp.id}-confirm`,
        onclick: () => (armed.aid === "remove" ? removeProvider(comp.id) : runAction(comp.id, armed.aid)),
      }, `Confirm ${actionLabel(comp.id, armed.aid).toLowerCase()}`),
      h("button", {
        class: "key key-quiet",
        type: "button",
        "data-focus-key": `${comp.id}-cancel`,
        onclick: () => disarm(),
      }, "Cancel"));
    return wrap;
  }
  let usesPlan = false;
  const running = runningJob(comp.id);
  for (const action of comp.actions) {
    usesPlan = usesPlan || action.uses_plan;
    const primary = action.id === "install" || action.id === "setup";
    wrap.append(h("button", {
      class: primary ? "key key-primary" : "key",
      type: "button",
      disabled: busy || null,
      "data-focus-key": `${comp.id}-${action.id}`,
      "aria-describedby": action.uses_plan ? `${comp.id}-plan` : null,
      onclick: () => pressKey(comp, action),
    }, running && running.action === action.id ? "Working…" : action.label,
      action.uses_plan ? h("span", { class: "plan-ring", "aria-hidden": "true" }) : null));
  }
  if (comp.provider && !comp.provider.has_key && !S.editing.has(comp.id)) {
    wrap.append(h("button", { class: "key key-primary", type: "button", "data-focus-key": `${comp.id}-add`,
      onclick: () => openProviderForm(comp.id) }, comp.provider.new ? "Add provider" : "Add API key"));
  }
  if (comp.provider && comp.provider.has_key && !S.editing.has(comp.id)) {
    wrap.append(
      h("button", { class: "key", type: "button", disabled: busy || null, "data-focus-key": `${comp.id}-change`,
        onclick: () => openProviderForm(comp.id) }, "Change key"),
      h("button", { class: "key key-quiet", type: "button", disabled: busy || null, "data-focus-key": `${comp.id}-remove`,
        onclick: () => pressKey(comp, { id: "remove", confirm: "remove" }) }, "Remove"));
  }
  if (usesPlan) {
    wrap.append(h("span", { class: "plan-note", id: `${comp.id}-plan`,
      text: comp.provider ? "uses your API credit" : "uses your plan" }));
  }
  return wrap;
}

function openProviderForm(cid) {
  S.editing.add(cid);
  renderRack();
  const first = document.querySelector(`.unit[data-cid="${CSS.escape(cid)}"] .provider-form input, .unit[data-cid="${CSS.escape(cid)}"] .provider-form select`);
  if (first) first.focus();
}

function providerField(comp, name, label, attrs = {}) {
  const draft = S.forms.get(comp.id) || {};
  const value = draft[name] !== undefined ? draft[name] : (name === "key" ? "" : comp.provider[name] || "");
  return h("label", { class: "provider-field" },
    h("span", { text: label }),
    h("input", {
      class: "provider-input",
      value,
      autocomplete: "off",
      spellcheck: "false",
      "data-focus-key": `${comp.id}-${name}`,
      oninput: (e) => S.forms.set(comp.id, { ...(S.forms.get(comp.id) || {}), [name]: e.target.value }),
      ...attrs,
    }));
}

function providerForm(comp) {
  const p = comp.provider;
  const draft = S.forms.get(comp.id) || {};
  const fields = [];
  if (p.new) {
    fields.push(providerField(comp, "name", "Name", { placeholder: "e.g. My server" }),
      providerField(comp, "base_url", "Address", { placeholder: "https://…/v1", type: "url" }));
  }
  if (p.kind === "qwen") {
    const region = draft.region || p.region;
    fields.push(h("label", { class: "provider-field" }, h("span", { text: "Region" }),
      h("select", {
        class: "select",
        "data-focus-key": `${comp.id}-region`,
        onchange: (e) => S.forms.set(comp.id, { ...(S.forms.get(comp.id) || {}), region: e.target.value }),
      }, (p.regions || []).map(([value, label]) => h("option", { value, selected: value === region || null, text: label })))),
    providerField(comp, "workspace", "Workspace ID (optional)", { placeholder: "From Model Studio › Workspace Details" }));
  }
  fields.push(providerField(comp, "key", p.has_key ? "New API key" : "API key", { type: "password", placeholder: "Paste your key" }));
  return h("form", {
    class: "provider-form",
    onsubmit: (e) => {
      e.preventDefault();
      saveProvider(comp);
    },
  }, ...fields,
  h("div", { class: "provider-keys" },
    h("button", { class: "key key-primary", type: "submit", "data-focus-key": `${comp.id}-save` }, "Save"),
    h("button", { class: "key", type: "button", "data-focus-key": `${comp.id}-cancel-edit`,
      onclick: () => { S.editing.delete(comp.id); S.forms.delete(comp.id); preservingFocus(renderRack); } }, "Cancel")),
  h("p", { class: "provider-note", text: "The key goes to your system credential store (Windows Credential Manager or macOS Keychain) and is never shown again." }));
}

async function saveProvider(comp) {
  const draft = S.forms.get(comp.id) || {};
  const body = { kind: comp.provider.kind };
  for (const name of ["name", "base_url", "region", "workspace", "key"]) {
    if (draft[name] !== undefined) body[name] = draft[name];
  }
  let response;
  try {
    response = await send("POST", `/api/providers/${encodeURIComponent(comp.id)}`, body);
  } catch {
    setFlash(comp.id, "Couldn't reach the control center.", "bad");
    preservingFocus(renderRack);
    return;
  }
  if (!response.ok) {
    setFlash(comp.id, (response.data && response.data.error) || `Didn't save (HTTP ${response.status}).`, "bad");
    preservingFocus(renderRack);
    return;
  }
  S.forms.delete(comp.id);
  S.editing.delete(comp.id);
  const saved = response.data.provider || {};
  S.models.delete(saved.id || comp.id);
  if (S.state) S.state.settings = response.data.settings;
  setFlash(saved.id || comp.id, "Key saved. Pick it for Editing or Cleanup in Routing.", "ok");
  await refresh();
}

async function removeProvider(cid) {
  S.armed = null;
  let response;
  try {
    response = await send("POST", `/api/providers/${encodeURIComponent(cid)}/remove`, {});
  } catch {
    setFlash(cid, "Couldn't reach the control center.", "bad");
    preservingFocus(renderRack);
    return;
  }
  if (!response.ok) {
    setFlash(cid, (response.data && response.data.error) || `Didn't remove (HTTP ${response.status}).`, "bad");
  } else {
    S.models.delete(cid);
    const moved = response.data.moved_to_auto || [];
    if (moved.length) {
      setFlash(cid, `Removed. ${moved.map((s) => STEP_WORDS[s]).join(" and ")} went back to Auto.`, "ok");
    }
  }
  await refresh();
}

function pressKey(comp, action) {
  if (action.href) {
    location.href = action.href;
    return;
  }
  if (action.confirm) {
    S.armed = { cid: comp.id, aid: action.id, until: Date.now() + ARM_MS };
    clearTimeout(pressKey.timer);
    pressKey.timer = setTimeout(disarm, ARM_MS);
    preservingFocus(renderRack);
    const confirm = document.querySelector(`[data-focus-key="${CSS.escape(`${comp.id}-confirm`)}"]`);
    if (confirm) confirm.focus();
    return;
  }
  runAction(comp.id, action.id);
}

function disarm() {
  if (!S.armed) return;
  const cid = S.armed.cid;
  S.armed = null;
  preservingFocus(renderRack);
  const first = document.querySelector(`.unit[data-cid="${CSS.escape(cid)}"] .key`);
  if (first && document.activeElement === document.body) first.focus();
}

function setFlash(cid, text, tone) {
  S.flash.set(cid, { text, tone });
  setTimeout(() => {
    S.flash.delete(cid);
    preservingFocus(renderRack);
  }, 7000);
}

async function runAction(cid, aid) {
  S.armed = null;
  let response;
  try {
    response = await send("POST", `/api/components/${encodeURIComponent(cid)}/actions/${encodeURIComponent(aid)}`);
  } catch {
    setFlash(cid, "Couldn't reach the control center.", "bad");
    preservingFocus(renderRack);
    return;
  }
  if (response.status === 202 && response.data && response.data.job) {
    const job = response.data.job;
    S.jobs.set(job.id, { ...S.jobs.get(job.id), ...job });
    S.open.add(job.id);
  } else if (response.status === 409) {
    setFlash(cid, "Already working on it. Watch the activity tape.", "bad");
  } else {
    setFlash(cid, (response.data && response.data.error) || `Didn't start (HTTP ${response.status}).`, "bad");
    refresh();
  }
  renderAll();
}

// ---------- voice ----------

function voice() {
  return S.voice || (S.state && S.state.voice) || { state: "off", reason: "", recent: [], missing: [] };
}

function voiceOn(v = voice()) {
  return !["off", "error", "starting"].includes(v.state);
}

function practiceInput() {
  // Keep an unfinished command only in this field, separate from the study draft.
  const field = h("input", {
    type: "text", autocomplete: "off", spellcheck: "false", autocorrect: "off",
    placeholder: "Or type a movement command",
    "aria-label": "Practice movement", "data-focus-key": "practice-type",
  });
  return h("form", {
    class: "voice-type", autocomplete: "off", "data-practice": "true",
    onsubmit: (event) => {
      event.preventDefault();
      const text = field.value.trim();
      field.value = "";
      if (text) voicePost("say", { text, practice: true });
    },
  }, field, h("button", { class: "key", type: "submit", "data-focus-key": "practice-send" }, "Send"));
}

function renderVoice() {
  const box = $("voice");
  if (!box) return;
  preservingFocus(() => {
    const draft = box.querySelector("form[data-practice]");
    box.replaceChildren();
    const v = voice();
    const on = voiceOn(v);
    const startingJob = jobRunning("voice");
    const [led, defaultWord] = VOICE_WORDS[v.state] || VOICE_WORDS.off;
    const key = v.key || S.state?.platform?.talk_key || "⌥ Space";
    const vr = v.vr ?? S.state?.settings?.voice_host === "unity_vr";
    const handsFree = v.hands_free ?? (vr || S.state?.settings?.hands_free !== false);
    const muted = Boolean(v.muted);
    const practice = isTesting() && (S.studySelectedTask === "W0" || (v.practice && on));
    const hostName = vr ? "Unity VR" : v.host === "unity" ? "Unity" : "Blender";
    const word = v.state === "editing" ? `Working in ${hostName}…` : muted && v.state === "ready" ? "Listening paused" : defaultWord;
    const gazeOff = (S.state?.settings?.gaze_mode || "on") === "off";
    if (practice) {
      $("voice-note").textContent = "Gaze is on. Ask to walk or turn in English or Mandarin. Voice, typed commands and gaze are not logged.";
    } else if (handsFree) {
      $("voice-note").textContent = appMode() === "test_2d"
        ? (gazeOff
          ? "2D Testing (Unity Desktop · Without Gaze): voice-only editing in Unity — gaze reticle and gaze targeting are off."
          : "2D Testing (Unity Desktop · With Gaze): move the liquid focus reticle over Unity (Scene or Play view) and speak naturally — no button needed.")
        : appMode() === "test_3d"
          ? (gazeOff
            ? "3D Testing (Unity VR · Without Gaze): voice-only editing in VR — gaze reticle and gaze targeting are off."
            : "VR starts automatically. Put on the headset, look at the target and speak naturally. Edits stay saved in Unity.")
          : vr
            ? "Press Play in Unity and put the headset on. Look where you mean and just speak naturally — no controller button needed. Edits made while playing are kept."
            : `Hands-free in ${hostName}: just speak naturally — no button needed. GazeVoice ignores chatter and sends real commands automatically.`;
    } else {
      $("voice-note").textContent = appMode() === "test_2d"
        ? (gazeOff
          ? `2D Testing (Unity Desktop · Without Gaze): hold ${key}, speak the task edit, and let go (gaze is off).`
          : `2D Testing (Unity Desktop · With Gaze): aim the liquid focus reticle in Unity, hold ${key}, speak the task edit, and let go.`)
        : appMode() === "test_3d"
          ? (gazeOff
            ? "3D Testing (Unity VR · Without Gaze): voice-only editing in VR — gaze reticle and gaze targeting are off."
            : "VR starts automatically. Put on the headset, look at the target and speak naturally. Edits stay saved in Unity.")
          : vr
            ? "Press Play in Unity and put the headset on. Look where you mean and just speak naturally. Edits made while playing are kept."
            : `In ${hostName}, hold ${key}, say what you want, and let go. Your selection is what “this” means.`;
    }
    let reason = v.reason;
    if (practice && v.practice && v.state === "ready" && !muted && !reason) {
      reason = v.practice_feedback || (handsFree ? "Look at the floor and say “Walk there”." : `Hold ${key} to speak.`);
    }
    if (!reason && v.state === "ready") {
      reason = handsFree
        ? (muted ? "Listening is paused. Click Resume listening when ready." : `Hands-free is active in ${hostName} — just speak naturally.`)
        : `Hold ${key} in ${hostName}, speak, and let go.`;
    }
    const testing = isTesting();
    const sessionLive = studySessionActive();
    if (!reason && v.state === "off") {
      reason = practice ? "Choose Start warm-up to try voice navigation." : testing && !sessionLive
        ? "Voice starts automatically when you click Start session & voice above."
        : `Turn voice on to start talking to ${hostName}.`;
    }
    if (v.state === "ready" && (v.host_connected ?? v.blender_connected) === false) reason = `${hostName} isn't connected. Voice picks up again when it's back.`;
    if (on && (v.speech_device || v.router?.device || v.mic_name)) {
      reason = [reason, v.mic_name, v.speech_device && "Speech " + v.speech_device.toUpperCase(),
        v.router?.device && "Router " + v.router.device.toUpperCase()].filter(Boolean).join(" · ");
    }

    const keys = h("div", { class: "voice-keys" });
    if (!on) {
      const missing = v.missing || [];
      const starting = startingJob || v.state === "starting";
      if (!testing || (sessionLive && !practice) || starting) {
        const startLabel = starting ? "Starting…" : testing ? "Restart voice" : "Start voice";
        keys.append(h("button", {
          class: "key key-primary",
          type: "button",
          "data-focus-key": "voice-start",
          disabled: starting || missing.length > 0 || null,
          title: missing.length ? "Fix the items listed below first" : "Uses a little of your plan to warm up the brain",
          onclick: () => voicePost("start"),
        }, startLabel, h("span", { class: "plan-ring", "aria-hidden": "true" })));
      }
      if (v.state === "starting") {
        keys.append(h("button", {
          class: "key", type: "button", "data-focus-key": "voice-cancel", onclick: () => voicePost("stop"),
        }, "Cancel"));
      }
    } else {
      keys.append(handsFree ? muteKey(v) : talkKey());
      if (!practice) keys.append(h("button", { class: "key", type: "button", "data-focus-key": "voice-undo", onclick: () => voicePost("undo") }, "Undo last"));
      keys.append(h("button", { class: "key", type: "button", "data-focus-key": "voice-stop", onclick: () => voicePost("stop") }, "Stop voice"));
    }
    box.append(h("div", { class: "transport-top" },
      h("div", { class: "voice-readout", role: "status" },
        h("span", { class: "led", "data-led": led, "aria-hidden": "true" }),
        h("div", { class: "voice-text" },
          h("span", { class: "voice-word", text: word }),
          reason ? h("span", { class: "voice-reason", text: reason }) : null)),
      keys));

    const missing = v.missing || [];
    if (!on && missing.length) {
      box.append(h("ul", { class: "voice-missing", "aria-label": "Before voice can start" },
        h("li", {}, h("strong", { text: "Before voice can start:" })),
        missing.map((m) => h("li", { text: `○ ${m}` }))));
    }
    if (S.voiceError) box.append(h("p", { class: "voice-note", "data-tone": "warn", text: S.voiceError }));
    if (practice) {
      if (on && v.practice && !S.studySceneBusy) {
        box.append(h("div", { class: "transport-mid" }, draft || practiceInput()));
      }
      return;
    }
    if (v.needs_restart) {
      box.append(h("p", { class: "voice-note", "data-tone": "warn", text: "Settings changed. Stop and start voice to use them." }));
    }
    if (gazeProblem(v)) box.append(h("p", { class: "voice-note", "data-tone": "warn", text: gazeProblem(v) }));
    const agreement = gazeAgreement(v);
    if (agreement) box.append(h("p", { class: "voice-note", text: agreement }));

    if (on) {
      const input = h("input", {
        type: "text",
        value: S.typed,
        placeholder: "Or type a command: make the selected object twice as tall",
        "aria-label": "Type a command",
        "data-focus-key": "voice-type",
        oninput: (e) => { S.typed = e.target.value; },
      });
      const form = h("form", {
        class: "voice-type",
        onsubmit: (e) => {
          e.preventDefault();
          sendTyped();
        },
      }, input, h("button", { class: "key", type: "submit", "data-focus-key": "voice-send" }, "Send"));
      box.append(h("div", { class: "transport-mid" }, form,
        h("div", { class: "voice-aside" },
          (vr || v.host === "unity" || S.state?.settings?.voice_host === "unity") ? h("button", {
            class: "key key-quiet",
            type: "button",
            disabled: S.studySceneBusy || studyState()?.session?.active_task_id || studyState()?.session?.recording_task_id || null,
            "data-focus-key": "voice-reset-scene",
            title: "Restore the open Unity scene to its pristine backup",
            onclick: async () => {
              S.voiceError = null;
              S.studySceneBusy = true;
              renderVoice();
              try {
                const response = await send("POST", "/api/study/scene", { task_id: "current", reset: true });
                const data = response.data || {};
                if (!response.ok) {
                  S.voiceError = data.error || "Couldn't reset scene in Unity.";
                } else {
                  const file = ((data.scene_path || data.scene || "") + "").split("/").pop();
                  S.studyNotice = data.queued
                    ? `✓ Exiting Play mode to reset ${file || "scene"} to pristine…`
                    : `✓ Reset ${file || "scene"} to pristine.`;
                }
              } catch (err) {
                S.voiceError = (err && err.message) || "Couldn't reach the control center.";
              } finally {
                S.studySceneBusy = false;
                renderVoice();
                if (isTesting()) renderStudy();
              }
            },
          }, "Reset scene") : null,
          h("button", {
            class: "key key-quiet",
            type: "button",
            "data-focus-key": "voice-reset",
            title: "Forget earlier commands, so “it” starts fresh",
            onclick: () => voicePost("reset"),
          }, "New conversation"))));
      box.append(h("p", { class: "voice-note", text: privacyNote(v) }));
    }

    const sent = providerNames();
    if (!on && sent.length) {
      box.append(h("p", { class: "voice-note", text: `Once voice is on, your commands and scene details go to ${sent.join(" and ")}.` }));
    }

    const recent = v.recent || [];
    box.append(commandList(recent, on
      ? (handsFree
        ? `Nothing yet. Just speak naturally in ${hostName}, for example “make this twice as tall”.`
        : `Nothing yet. Hold ${key} in ${hostName} and say something like “make this twice as tall”.`)
      : "Commands you speak show up here: what was heard, what was understood, and what changed."));
  });
}

// The recent commands, or `emptyText` when there are none. Either way the small pictures of commands that are no longer
// listed are let go, so an emptied list (a restarted dashboard, a rebuilt voice) leaves none behind.
function commandList(recent, emptyText) {
  return renderingPictures(() => recent.length
    ? h("ol", { class: "cmd-list", "aria-label": "Recent commands" }, recent.map(commandRow))
    : h("p", { class: "cmd-empty", text: emptyText }));
}

// With gaze on or watching, your selection is the right answer to "this", so how often gaze picked the same
// thing needs no labelling. Only commands with a pointing word and something selected are counted.
function gazeAgreement(v) {
  const gaze = v.gaze;
  if (!gaze || gaze.mode === "off" || !gaze.checked) return null;
  const share = Math.round((100 * gaze.matched) / gaze.checked);
  return `Gaze picked what you had selected on ${gaze.matched} of ${plural(gaze.checked, "command")} (${share}%).`;
}

// Why gaze didn't start, for as long as voice runs without it. Blender's status line says so for only a few seconds.
function gazeProblem(v) {
  return (v.state !== "off" && v.state !== "error" && v.gaze && v.gaze.problem) || null;
}

function providerNames() {
  const sources = (S.state && S.state.sources) || {};
  return [...new Set(Object.values(sources))].map(component).filter((c) => c && c.provider).map((c) => c.name);
}

function privacyNote(v) {
  const sources = (S.state && S.state.sources) || {};
  const providers = providerNames();
  const camera = v.gaze && v.gaze.live && v.gaze.source === "camera";
  let note = `${camera ? "The mic and camera are" : "The mic is"} open while voice is on. Audio and command records are saved in the app's local logs folder.`;
  if (Object.values(sources).includes("codex") || v.brain === "codex") note += " Codex keeps its own history of them.";
  if (Object.values(sources).includes("gemini") || v.brain === "gemini") note += " Antigravity CLI keeps local session history under ~/.gemini/antigravity-cli.";
  if (providers.length) note += ` Your commands and scene details go to ${providers.join(" and ")}.`;
  return note;
}

// What gaze picked for the command's pointing words. "Would have" covers Watch only, and a question nobody answered:
// the command ran on the selection then, so a reading of gaze never reached the editor.
function gazeLine(r) {
  const gaze = r.gaze;
  if (!gaze || !(gaze.targets || []).length && !(gaze.misses || []).some((miss) => miss.point)) return null;
  const said = [...gaze.targets, ...(gaze.misses || [])].sort((a, b) => a.at - b.at).map((word) => {
    const best = word.candidates ? `${word.candidates[0].name} (${Math.round(word.candidates[0].score * 100)}%)`
      : word.point ? `work-plane point (${word.point.map((n) => Number(n).toFixed(2)).join(", ")})` : "nothing";
    return `“${word.word}” → ${best}`;
  });
  return `${r.focus && r.focus.gaze ? "Gaze picked" : "Gaze would have picked"} ${said.join(" · ")}`;
}

// The pictures that went to the AI for this command, one for each pointing word it was sent for. `said` is what the AI
// made of it (null when it couldn't tell). The picture itself is in the control center's memory, which keeps the last
// 20 and nothing once it stops, so it may be gone. The record only says that one was sent, never what was in it.
function sentPictures(r) {
  const gaze = r.gaze;
  if (!gaze || !Array.isArray(gaze.targets) || !Array.isArray(gaze.pictures_sent)) return [];
  const items = [];
  for (const number of gaze.pictures_sent) {
    const target = Number.isInteger(number) && number >= 0 ? gaze.targets[number] : null;
    if (!target) continue;
    items.push({
      number,
      command: r.id,
      word: target.word,
      said: target.picture || null,
      url: `/api/voice/pictures/${encodeURIComponent(r.id)}/${number}`,
    });
  }
  return items;
}

function pictureLine(item, gone) {
  const said = item.said ? `The AI said: “${item.said}”.` : "The AI couldn't say what was in it.";
  const lost = gone ? " The picture isn't kept any more: only the last 20 are, and none after the dashboard stops." : "";
  return `Picture sent for “${item.word}”. ${said}${lost}`;
}

// The list is drawn from scratch each time, but a small picture that has loaded is moved into the new draw, so that it
// isn't fetched again (the control center tells the browser to keep none). Whatever the draw doesn't use is let go.
function renderingPictures(draw) {
  S.oldThumbs = S.thumbs;
  S.thumbs = new Map();
  try {
    return draw();
  } finally {
    S.oldThumbs = new Map();
  }
}

function pictureThumb(item) {
  let img = S.thumbs.get(item.url) || S.oldThumbs.get(item.url);
  if (!img) {
    img = h("img", {
      src: item.url,
      alt: `The picture sent for “${item.word}”, with the gaze bubble on it`,
      onerror: () => pictureGone(item),
    });
  }
  S.thumbs.set(item.url, img);
  const key = `picture-${item.url}`;
  return h("button", {
    class: "cmd-thumb",
    type: "button",
    "data-focus-key": key,
    "aria-label": `Show the picture sent for “${item.word}” full size`,
    title: "Show full size",
    onclick: () => showPicture(item, key),
  }, img);
}

// How a command's row is found again after the list has been drawn anew (see preservingFocus).
function commandKey(id) {
  return `command-${id}`;
}

function pictureGone(item) {
  S.gonePictures.add(item.url);
  S.thumbs.delete(item.url);
  renderVoice();
}

function pictureRows(r) {
  return sentPictures(r).map((item) => {
    const gone = S.gonePictures.has(item.url);
    const line = h("p", { class: "cmd-heard", text: pictureLine(item, gone) });
    return h("div", { class: "cmd-picture" }, gone ? null : pictureThumb(item), line);
  });
}

// One dialog for them all. showModal() gives it Escape, keeps the keyboard inside it, and darkens the page behind.
function pictureView() {
  if (S.pictureView) return S.pictureView;
  const img = h("img", { class: "picture-view-img", alt: "" });
  const caption = h("p", { class: "picture-view-caption", id: "picture-view-caption" });
  const dialog = h("dialog", {
    class: "picture-view",
    "aria-label": "Picture sent to the AI",
    "aria-describedby": "picture-view-caption",
  }, img, caption, h("button", { class: "key", type: "button" }, "Close"));
  const view = { dialog, img, caption, item: null };
  dialog.addEventListener("click", () => dialog.close()); // the picture, the words, the button or the dark around it
  // The focus goes back to the small picture. If that is gone from the page (the picture turned out not to be kept), it
  // goes to the command's row instead, so it never falls to the top of the page.
  dialog.addEventListener("close", () => {
    const find = (key) => key && document.querySelector(`[data-focus-key="${CSS.escape(key)}"]`);
    const again = find(dialog.dataset.opener) || (view.item && find(commandKey(view.item.command)));
    if (again) again.focus({ preventScroll: true });
  });
  img.addEventListener("load", () => { img.hidden = false; }); // until then the last picture mustn't show in its place
  img.addEventListener("error", () => {
    img.hidden = true;
    caption.textContent = pictureLine(view.item, true);
    pictureGone(view.item);
  });
  document.body.append(dialog);
  S.pictureView = view;
  return view;
}

function showPicture(item, openerKey) {
  const view = pictureView();
  view.item = item;
  view.img.hidden = true;
  view.img.alt = `The picture sent for “${item.word}”, with the gaze bubble on it`;
  view.img.src = item.url;
  view.caption.textContent = pictureLine(item, false);
  view.dialog.dataset.opener = openerKey || "";
  view.dialog.showModal();
}

function commandRow(r) {
  const led = { done: "live", failed: "fault", stopped: "off" }[r.stage] || (r.stage === "ignored" ? "off" : "busy");
  let understood = (r.kind === "ignore" ? `Not a ${["unity", "unity_vr"].includes(voice().host) ? "Unity" : "Blender"} command` : KIND_WORDS[r.kind])
    || r.refined || r.heard || STAGE_WORDS[r.stage] || "…";
  if (r.kind === "command" && r.refined) understood = r.refined;
  const heard = r.heard ? `${r.source === "typed" ? "Typed" : "Heard"}: “${r.heard}”` : "";
  let tone = null;
  let result = STAGE_WORDS[r.stage] || "";
  if (r.stage === "failed") {
    tone = "bad";
    result = `✗ ${r.error}`;
  } else if (r.stage === "stopped") {
    result = `■ ${r.reply || "Stopped."}`;
  } else if (r.stage === "ignored") {
    if (r.route === "laya_ignore") {
      const conf = r.laya?.intent_confidence != null ? ` · p=${r.laya.intent_confidence}` : "";
      result = `○ Ignored (Laya System 1${conf})`;
    } else if (r.route === "fast_ignore") {
      result = `○ Ignored (fast filter${r.route_reason ? ` · ${r.route_reason}` : ""})`;
    } else {
      result = "○ Ignored — not an editor command";
    }
  } else if (r.stage === "done") {
    tone = "ok";
    result = r.reply ? `✓ ${r.reply}` : "✓ Done";
  } else if (r.tools && r.tools.length) {
    result += ` · ${r.tools[r.tools.length - 1].replaceAll("_", " ")}`;
  }
  const t = r.timings || {};
  const meta = [
    clock(r.created),
    t.stt != null && `heard ${t.stt}s`,
    t.route != null && r.route && r.route !== "llm" && `routed ${t.route}s`,
    t.refine != null && `understood ${t.refine}s`,
    t.edit != null && `edited ${t.edit}s`,
    t.total != null && `total ${t.total}s`,
    r.fallback && "used what was heard",
  ].filter(Boolean).join(" · ");
  const editedBy = r.route === "laya_direct"
    ? `Laya Multilingual · direct tool (0 LLM${r.laya?.intent_confidence != null ? `, p=${r.laya.intent_confidence}` : ""})`
    : r.route === "fast_direct"
      ? "Fast router · direct tool (0 LLM)"
      : r.model ? [r.provider, modelLabel(r.model), effortLabel(r.effort)].filter(Boolean).join(" · ") : "";
  return h("li", { class: "cmd", "data-stage": r.stage, "data-focus-key": commandKey(r.id), tabindex: "-1" },
    h("span", { class: "led", "data-led": led, "aria-hidden": "true" }),
    h("div", { class: "cmd-main" },
      h("p", { class: "cmd-understood", text: understood }),
      heard ? h("p", { class: "cmd-heard", text: heard }) : null,
      gazeLine(r) ? h("p", { class: "cmd-heard", text: gazeLine(r) }) : null,
      pictureRows(r),
      r.prompt && r.prompt !== r.refined
        ? h("details", { class: "cmd-prompt" }, h("summary", { text: "Prompt sent to the editor" }), h("p", { text: r.prompt }))
        : null,
      result ? h("p", { class: "cmd-result", "data-tone": tone, text: result }) : null),
    h("div", { class: "cmd-meta" },
      h("span", { text: meta }),
      editedBy ? h("span", { class: "cmd-model", text: editedBy }) : null));
}

function muteKey(v) {
  const muted = Boolean(v.muted);
  const led = muted ? "standby" : v.state === "listening" ? "rec" : "live";
  return h("button", {
    class: "key key-talk",
    type: "button",
    "data-focus-key": "voice-mute",
    "aria-pressed": String(muted),
    title: muted ? "Resume hands-free listening" : "Pause hands-free listening",
    onclick: () => voicePost("mute", { muted: !muted }),
  }, h("span", { class: "led", "data-led": led, "aria-hidden": "true" }),
  muted ? "Resume listening" : "Pause listening");
}

function talkKey() {
  return h("button", {
    class: "key key-talk",
    type: "button",
    "data-focus-key": "voice-talk",
    "data-held": S.talkHeld || null,
    "aria-pressed": String(S.talkHeld),
    title: "Press and hold while you speak (or hold Space on this key)",
    onpointerdown: (e) => {
      e.preventDefault();
      pressTalk();
    },
    onkeydown: (e) => {
      if ((e.key === " " || e.key === "Enter") && !e.repeat) {
        e.preventDefault();
        pressTalk();
      }
    },
  }, h("span", { class: "led", "data-led": S.talkHeld ? "rec" : "off", "aria-hidden": "true" }),
  S.talkHeld ? "Listening… release to send" : "Hold to talk");
}

function pressTalk() {
  if (S.talkHeld) return;
  S.talkHeld = true;
  voicePost("ptt", { state: "down" });
  // Releasing sends; anything that ends the hold some other way (the window losing focus,
  // the browser taking the pointer) cancels, so a stuck hold never sends room audio.
  const listening = new AbortController();
  S.talkListeners = listening;
  window.addEventListener("pointerup", releaseTalk, { signal: listening.signal });
  window.addEventListener("pointercancel", cancelTalk, { signal: listening.signal });
  window.addEventListener("blur", cancelTalk, { signal: listening.signal });
  renderVoice();
}

function endTalk(state) {
  if (!S.talkHeld) return;
  S.talkHeld = false;
  if (S.talkListeners) S.talkListeners.abort();
  S.talkListeners = null;
  voicePost("ptt", { state });
  renderVoice();
}

function releaseTalk() {
  endTalk("up");
}

function cancelTalk() {
  endTalk("cancel");
}

async function sendTyped() {
  const text = S.typed.trim();
  if (!text) return;
  S.typed = "";
  const response = await voicePost("say", { text });
  if (!response.ok) {
    S.typed = text;
    renderVoice();
  }
}

async function voicePost(name, body) {
  S.voiceError = null;
  let response;
  try {
    response = await send("POST", `/api/voice/${name}`, body || {});
  } catch {
    S.voiceError = "Couldn't reach the control center.";
    renderVoice();
    return { ok: false };
  }
  if (response.status === 409 && response.data && response.data.missing) {
    S.voice = { ...voice(), missing: response.data.missing };
  } else if (!response.ok) {
    S.voiceError = (response.data && response.data.error) || `That didn't work (HTTP ${response.status}).`;
  } else if (name === "mute" && response.data) {
    S.voice = { ...voice(), ...response.data };
  } else if (name === "stop" && response.data) {
    S.voice = { ...response.data, missing: [] };
    refresh();
  } else if (name === "start" && response.data && response.data.job) {
    const job = response.data.job;
    S.jobs.set(job.id, job);
    S.open.add(job.id);
    renderLog();
  }
  renderVoice();
  return response;
}

function upsertCommand(record) {
  const v = voice();
  const recent = (v.recent || []).filter((r) => r.id !== record.id);
  recent.unshift(record);
  recent.sort((a, b) => b.created - a.created);
  // The service says how many it keeps (recent_limit), and the page keeps as many. Not told yet: nothing is cut.
  S.voice = { ...v, recent: v.recent_limit ? recent.slice(0, v.recent_limit) : recent };
}

// ---------- routing (settings) ----------

function renderRouting() {
  const box = $("routing");
  box.replaceChildren();
  const settings = S.state ? S.state.settings : null;
  if (!settings) {
    box.append(h("p", { class: "route-note", text: "Loading settings…" }));
    return;
  }
  const mode = appMode();
  const hostLockNote = mode === "test_2d"
    ? h("div", { class: "route-row" },
      h("span", { class: "route-label", text: "Testing mode" }),
      h("span", { class: "route-locked", text: "2D Testing · Unity Desktop" }))
    : mode === "test_3d"
      ? h("div", { class: "route-row" },
        h("span", { class: "route-label", text: "Testing mode" }),
        h("span", { class: "route-locked", text: "3D Testing · Unity VR" }))
      : routeRow("3D host", "voice_host", settings.voice_host, [["blender", "Blender"], ["unity", "Unity"], ["unity_vr", "Unity VR"]]);
  const gazeComp = component("gaze");
  const cameraReady = Boolean(gazeComp && gazeComp.health === "ready");
  const practice = isTesting() && S.studySelectedTask === "W0";
  S.routingPractice = practice;
  const gazeSection = practice
    ? [h("div", { class: "route-row" },
      h("span", { class: "route-label", text: "Warm-up gaze" }),
      h("span", { class: "route-locked", text: mode === "test_3d"
        ? "Always on · Eye tracking when available, otherwise head direction"
        : "Always on · Center of the Unity view" }))]
    : mode === "test_2d"
    ? [
      routeRow("Gaze", "gaze_mode", settings.gaze_mode, [["off", "Off (Voice only)"], ["shadow", "Watch only"], ["on", "On (With Gaze)"]]),
      routeRow("Gaze source", "gaze_source", settings.gaze_source, [["head", "Center Z-axis"], ["mouse", "Mouse"], ["camera", "Camera"]]),
      h("p", {
        class: "route-note",
        "data-tone": settings.gaze_mode !== "off" && settings.gaze_source === "camera" && !cameraReady ? "warn" : undefined,
        text: settings.gaze_mode === "off"
          ? "Gaze is OFF (Without Gaze condition). Voice edits rely on spoken names or your Unity selection."
          : settings.gaze_source === "head"
            ? "2D Gaze casts along Unity's camera Z-axis center reticle (just like VR head gaze — no webcam or calibration needed)."
            : settings.gaze_source === "camera" && !cameraReady
              ? "Camera gaze isn't calibrated yet — switch Gaze source to Center Z-axis for instant head gaze, or click Calibrate on the Gaze unit in the rack."
              : "2D Gaze shows a live liquid-glass focus reticle and 3D object highlight in Unity (SceneView & desktop Play mode).",
      }),
    ]
    : mode === "test_3d"
      ? [
        routeRow("Gaze", "gaze_mode", settings.gaze_mode, [["off", "Off (Voice only)"], ["shadow", "Watch only"], ["on", "On (With Gaze)"]]),
        h("p", {
          class: "route-note",
          text: settings.gaze_mode === "off"
            ? "3D VR Gaze is OFF (Without Gaze condition). The headset gaze reticle and gaze targeting are disabled."
            : "3D VR Gaze is ON inside the headset (Quest Pro eye tracking when active, otherwise head-gaze direction).",
        }),
      ]
      : settings.voice_host === "unity_vr" ? vrGazeRows(settings) : [cameraRow(settings.camera_device), ...gazeRows(settings)];
  const speechChoices = Array.isArray(S.state?.speech_engines) && S.state.speech_engines.length
    ? S.state.speech_engines
    : [["sensevoice", "SenseVoice (Fast EN+中文)"], ["whisper", "Whisper"]];
  const activeSpeechSetting = speechChoices.some(([k]) => k === settings.stt_engine)
    ? settings.stt_engine
    : (S.state?.speech_engine?.key === "faster-whisper" ? "whisper" : speechChoices[0][0]);
  box.append(
    h("p", { class: "route-note", text: `System: ${S.state?.platform?.name || "Detecting…"} · Speech: ${S.state?.speech_engine?.label || "Detecting…"}` }),
    hostLockNote,
    routeRow("Speech engine", "stt_engine", activeSpeechSetting, speechChoices),
    practice ? h("div", { class: "route-row" },
      h("span", { class: "route-label", text: "Warm-up language" }),
      h("span", { class: "route-locked", text: "Auto · English + 中文" }))
      : routeRow("Voice language", "stt_language", settings.stt_language || "auto",
        [["auto", "Bilingual (EN + 中文)"], ["en", "English"], ["zh", "中文 (Chinese)"]]),
    ...(S.state?.speech_engine?.key === "parakeet" && (practice || (settings.stt_language || "auto") !== "en")
      ? [h("p", { class: "route-note", "data-tone": "warn", text: "Parakeet is English-only. Switch Speech engine to SenseVoice or Whisper for Chinese + English bilingual support." })]
      : []),
    routeRow("Fast intent router", "fast_router", settings.fast_router !== false,
      [[true, "On (local rules + optional Laya)"], [false, "Off (always use LLM)"]]),
    ...(settings.fast_router !== false
      ? [h("p", {
        class: "route-note",
        text: component("router")?.health === "ready"
          ? "Simple Unity commands run locally. Laya checks possible side talk. Complex or unclear edits go to the editing AI."
          : "Install Laya Intent Router in the rack above (~644 MB, EN + 中文) for neural System 1 routing; uses lightweight local rules until installed.",
      })]
      : []),
    ...(settings.voice_host === "unity_vr" || mode === "test_3d"
      ? [h("div", { class: "route-row" },
        h("span", { class: "route-label", text: "Voice input" }),
        h("span", { class: "route-locked", text: "Hands-free (always on · no button needed)" }))]
      : [routeRow("Voice input", "hands_free", settings.hands_free !== false, [[true, "Hands-free (auto)"], [false, "Hold to talk"]])]),
    ...(settings.voice_host === "unity" || settings.voice_host === "unity_vr" ? unityMcpRows(settings) : []),
    inputRow(settings.mic_device),
    ...(mode === "test_2d" ? [cameraRow(settings.camera_device)] : []),
    ...gazeSection,
    stepRow("editor", settings),
    stepRow("refiner", settings),
    h("p", { class: "route-note", text: "Auto uses Claude Code, Codex or Gemini (Antigravity) when logged in. More thinking can make big builds better, but each command takes longer." }),
    h("p", { class: "route-note", id: "route-note" }));
}

function gazeRows(settings) {
  const sourceChoices = settings.voice_host === "unity"
    ? [["head", "Center Z-axis"], ["mouse", "Mouse"], ["camera", "Camera"]]
    : [["camera", "Camera"], ["mouse", "Mouse"]];
  return [
    routeRow("Gaze", "gaze_mode", settings.gaze_mode, [["off", "Off"], ["shadow", "Watch only"], ["on", "On"]]),
    routeRow("Gaze source", "gaze_source", settings.gaze_source, sourceChoices),
    h("p", { class: "route-note", text: "Gaze tells the editor what you were looking at when you say this, that or there. Watch only records it and compares it with your selection, but changes nothing. Mouse uses the pointer over the active 3D viewport, with an indicator in Unity. Just speak about that spot. Camera uses the Gaze unit in the rack: it has to be installed and calibrated, and until then voice uses your selection. The camera is only on while voice is on, or while you calibrate or test it, and no picture from the camera is kept." }),
    ...(settings.voice_host === "blender" ? [routeRow("Pictures · each unnamed target uses a little of your plan", "gaze_pictures", settings.gaze_pictures === true,
      [[false, "Off"], [true, "On"]]),
    h("p", { class: "route-note", text: "When gaze is On and you look at a big part of a model that has nothing to name it, a picture of just that spot in Blender's viewport (never your camera) goes to a short-lived Claude Code process, which says in a few words what it shows. Only those words reach the editor. Pictures stay off until you turn them on here and press Check pictures get cleaned up on the Gaze unit; a new Claude Code version needs the check again. GazeVoice never saves a picture. Claude Code gets it for one reply, and the check looks for any copy left behind. Anthropic keeps what's sent under your account's terms. The dashboard keeps the last 20 pictures in memory so you can see what the AI was shown, and drops them when it stops." })] : []),
  ];
}

function vrGazeRows(settings) {
  return [
    routeRow("Gaze", "gaze_mode", settings.gaze_mode, [["off", "Off"], ["shadow", "Watch only"], ["on", "On"]]),
    h("p", { class: "route-note", text: "In Unity VR, gaze comes from the headset: the Quest Pro's eye tracking, or where your head points when eye tracking is off. Unity VR has its own project, made from Unity's VR template, so your Unity project is left alone. Auto uses your default microphone input." }),
  ];
}

function unityMcpRows(settings) {
  return [
    h("label", { class: "route-row" },
      h("span", { class: "route-label", text: "Unity MCP command" }),
      h("input", {
        class: "provider-input",
        value: settings.unity_mcp_command || "",
        placeholder: "Absolute path, for example /usr/local/bin/unity-mcp",
        "aria-label": "Unity MCP command path",
        "data-focus-key": "route-unity-mcp-command",
        onchange: (e) => saveSetting("unity_mcp_command", e.target.value.trim()),
      })),
    h("label", { class: "route-row" },
      h("span", { class: "route-label", text: "Unity MCP arguments" }),
      h("input", {
        class: "provider-input",
        value: JSON.stringify(settings.unity_mcp_args || []),
        placeholder: "[\"serve\"]",
        "aria-label": "Unity MCP arguments as JSON",
        "data-focus-key": "route-unity-mcp-args",
        onchange: (e) => {
          try {
            const args = JSON.parse(e.target.value);
            if (!Array.isArray(args) || !args.every((arg) => typeof arg === "string")) throw new Error("Use a JSON array of strings.");
            saveSetting("unity_mcp_args", args);
          } catch (error) {
            const note = $("route-note");
            if (note) { note.textContent = `Couldn't save: ${error.message}`; note.dataset.tone = "bad"; }
          }
        },
      })),
    h("p", { class: "route-note", text: "Unity needs the GazeVoice package open in the Editor. Leave the MCP command blank for the built-in tools, which can run any C#, or provide another stdio MCP server." }),
  ];
}

function menu(key, options, label, value, onchange) {
  return h("select", {
    class: "select",
    "aria-label": label,
    "data-focus-key": `route-${key}`,
    onchange: onchange || ((e) => saveSetting(key, e.target.value)),
  }, options.map(([optionValue, optionLabel]) => h("option", {
    value: optionValue, selected: optionValue === value || null, text: optionLabel,
  })));
}

function stepRow(step, settings) {
  const role = STEP_WORDS[step];
  const id = `route-${step}`;
  const source = settings[`${step}_source`];
  const saved = new Set((settings.providers || []).map((p) => p.id));
  const providers = components().filter((c) => c.provider && saved.has(c.id));
  const sources = [["auto", "Auto"], ["claude", "Claude Code"], ["codex", "Codex"], ["gemini", "Gemini (Antigravity)"],
    ...providers.map((c) => [c.id, c.provider.has_key ? c.name : `${c.name} · add a key in the rack`])];
  const resolved = S.state && S.state.sources ? S.state.sources[step] : null;
  const provider = providers.find((c) => c.id === source);
  let menus;
  if (provider) {
    menus = providerMenus(step, provider, settings);
  } else if (source === "codex" || resolved === "codex") {
    menus = [h("p", { class: "route-note", text: "Codex uses the model and reasoning level set in its own config." })];
  } else if (source === "gemini" || resolved === "gemini") {
    menus = [
      menu(`${step}_gemini_model`, GEMINI_MODELS, `${role} model`, settings[`${step}_gemini_model`]),
      h("p", { class: "route-note", text: "Uses your Antigravity Google subscription login (no API key)." }),
    ];
  } else {
    menus = [h("div", { class: "route-pair" },
      menu(`${step}_model`, CLAUDE_MODELS, `${role} model`, settings[`${step}_model`]),
      menu(`${step}_effort`, EFFORTS, `${role} thinking`, settings[`${step}_effort`]))];
  }
  if (!providers.length && step === "editor") {
    menus.push(h("p", { class: "route-note", text: "Add a DeepSeek, Qwen or custom API key in the rack to pick it here." }));
  }
  return h("div", { class: "route-row" },
    h("span", { class: "route-label", id, text: role }),
    menu(`${step}_source`, sources, `${role} source`, source),
    ...menus);
}

function providerMenus(step, provider, settings) {
  const role = STEP_WORDS[step];
  const modelKey = `${step}_api_model`;
  const current = settings[modelKey];
  if (!S.models.has(provider.id) && provider.provider.has_key) loadModels(provider.id);
  const listed = S.models.get(provider.id); // null while loading
  const models = listed ? listed.models : [];
  let modelPicker;
  if (models.length) {
    const options = [["", "Pick a model…"], ...models.map((m) => [m, m])];
    if (current && !models.includes(current)) options.push([current, current]);
    modelPicker = menu(modelKey, options, `${role} model`, current);
  } else {
    modelPicker = h("input", {
      class: "provider-input",
      value: current,
      placeholder: !provider.provider.has_key ? "Add a key in the rack first" : listed ? "Model name" : "Loading models…",
      "aria-label": `${role} model name`,
      "data-focus-key": `route-${modelKey}`,
      onchange: (e) => saveSetting(modelKey, e.target.value.trim()),
    });
  }
  const thinking = provider.provider.thinking || ["default"];
  const pieces = [h("div", { class: thinking.length > 1 ? "route-pair" : "" },
    modelPicker,
    thinking.length > 1
      ? menu(`${step}_api_thinking`, thinking.map((t) => [t, THINKING_WORDS[t] || t]), `${role} thinking`, settings[`${step}_api_thinking`])
      : null)];
  if (listed && listed.error) pieces.push(h("p", { class: "route-note", "data-tone": "bad", text: listed.error }));
  return pieces;
}

async function loadModels(pid) {
  S.models.set(pid, null);
  let response;
  try {
    response = await send("GET", `/api/providers/${encodeURIComponent(pid)}/models`);
  } catch {
    S.models.set(pid, { models: [], error: "Couldn't reach the control center." });
    preservingFocus(renderRouting);
    return;
  }
  S.models.set(pid, response.ok ? response.data : { models: [], error: `HTTP ${response.status}` });
  preservingFocus(renderRouting);
}

function routeRow(label, key, value, options) {
  const id = `route-${key}`;
  return h("div", { class: "route-row" },
    h("span", { class: "route-label", id, text: label }),
    h("div", { class: "seg", role: "radiogroup", "aria-labelledby": id },
      options.map(([optionValue, optionLabel]) => h("button", {
        class: "key",
        type: "button",
        role: "radio",
        "aria-checked": String(optionValue === value),
        "data-focus-key": `${id}-${optionValue}`,
        onclick: () => saveSetting(key, optionValue),
      }, optionLabel))));
}

function inputRow(current) {
  const mic = component("microphone");
  const detail = (key) => (mic ? (mic.details.find(([k]) => k === key) || [])[1] : null);
  const devicesText = detail("Devices");
  const devices = devicesText
    ? devicesText.split(" | ").map((part) => {
      const at = part.indexOf("=");
      return [part.slice(0, at), part.slice(at + 1)];
    })
    : [];
  if (current && !devices.some(([index]) => index === current)) devices.unshift([current, "not connected"]);
  const using = detail("Using");
  const autoLabel = current === "" && using ? `Auto · ${using.replace(/ \(auto\)$/, "")}`
    : S.state?.platform?.id === "windows" ? "Auto · Windows default input" : "Auto · built-in mic first";
  return h("label", { class: "route-row" },
    h("span", { class: "route-label", text: "Microphone input" }),
    h("select", {
      class: "select",
      "data-focus-key": "route-mic",
      onchange: (e) => saveSetting("mic_device", e.target.value),
    },
      h("option", { value: "", selected: current === "" || null, text: autoLabel }),
      devices.map(([index, name]) => h("option", { value: index, selected: index === current || null,
        text: S.state?.platform?.id === "windows" ? name : `${index} · ${name}` }))));
}

function cameraRow(current) {
  const gaze = component("gaze");
  const detail = (key) => (gaze ? (gaze.details.find(([k]) => k === key) || [])[1] : null);
  const listed = detail("Cameras");
  const cameras = listed ? listed.split(" | ") : [];
  const using = detail("Using");
  const autoLabel = current === "" && using ? `Auto · ${using.replace(/ \(auto\)$/, "")}`
    : (S.state?.platform?.id === "windows" ? "Auto · webcam first" : "Auto · the Mac's own camera");
  return h("label", { class: "route-row" },
    h("span", { class: "route-label", text: "Camera" }),
    h("select", {
      class: "select",
      "data-focus-key": "route-camera",
      title: "The camera is remembered by name. Auto skips recognized phone and virtual cameras; choose a named device to override.",
      onchange: (e) => saveSetting("camera_device", e.target.value),
    },
      h("option", { value: "", selected: current === "" || null, text: autoLabel }),
      current && !cameras.includes(current)
        ? h("option", { value: current, selected: true, text: `${current} · not connected` })
        : null,
      cameras.map((name) => h("option", { value: name, selected: name === current || null, text: name }))));
}

async function saveSetting(key, value) {
  const note = $("route-note");
  try {
    const response = await send("PUT", "/api/settings", { [key]: value });
    if (!response.ok) throw new Error((response.data && response.data.error) || `HTTP ${response.status}`);
    if (S.state) S.state.settings = response.data;
    preservingFocus(renderRouting);
    renderStudy();
    renderVoice();
    refresh();
  } catch (error) {
    if (note) {
      note.textContent = `Couldn't save: ${error.message}`;
      note.dataset.tone = "bad";
    }
  }
}

// ---------- activity tape ----------

function renderLog() {
  const list = $("log");
  list.replaceChildren();
  const jobs = [...S.jobs.values()].sort((a, b) => b.started_at - a.started_at).slice(0, 25);
  if (!jobs.length) {
    list.append(h("li", { class: "log-empty" },
      "Nothing has run yet. Press a key on any unit: installs and tests stream here line by line."));
    return;
  }
  for (const job of jobs) list.append(entry(job));
}

function entry(job) {
  const open = S.open.has(job.id);
  const led = job.state === "running" ? "busy" : job.state === "failed" ? "fault" : "live";
  const title = `${nameOf(job.component_id)} · ${actionLabel(job.component_id, job.action)}`;
  const when = job.state === "running" ? `${clock(job.started_at)} · running` : `${clock(job.started_at)} · ${duration(job)}`;
  const body = h("pre", { class: "entry-body", "data-job": job.id, hidden: !open || null });
  body.textContent = job.lines.join("\n") || "Waiting for output…";
  return h("li", { class: "entry", "data-state": job.state },
    h("button", {
      class: "entry-head",
      type: "button",
      "aria-expanded": String(open),
      "data-focus-key": `job-${job.id}`,
      onclick: () => {
        if (S.open.has(job.id)) S.open.delete(job.id);
        else S.open.add(job.id);
        preservingFocus(renderLog);
      },
    },
      h("span", { class: "led", "data-led": led, "aria-hidden": "true" }),
      h("span", { class: "entry-title", text: title }),
      h("span", { class: "entry-time", text: when })),
    job.state === "failed" && job.error ? h("p", { class: "entry-error", text: job.error }) : null,
    job.state === "succeeded" && job.result ? h("p", { class: "entry-result", text: resultLine(job) }) : null,
    body);
}

function appendLine(job, line) {
  const pre = document.querySelector(`pre[data-job="${CSS.escape(job.id)}"]`);
  if (!pre) return;
  const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24;
  if (pre.textContent === "Waiting for output…") pre.textContent = line;
  else pre.textContent += `\n${line}`;
  if (atBottom) pre.scrollTop = pre.scrollHeight;
}

// The workflow check logs "▶ id.action", "✓ id.action: …" or "✗ id.action: …" per step.
function trackWorkflow(job, line) {
  if (job.component_id !== "workflow") return;
  const match = /^([▶✓✗])\s+([a-z_]+)\.([a-z_]+)/.exec(line);
  if (!match) return;
  const status = { "▶": "testing", "✓": "passed", "✗": "failed" }[match[1]];
  for (const stage of stepStages(match[2])) S.stageTests.set(stage, status);
  S.workflowStep = status === "testing" ? match[2] : null;
  preservingFocus(() => {
    renderChain();
    renderRack();
  });
}

// ---------- ML-Agents terminal ----------

// The trainer's output, read only. Lines arrive as `training.output` events and, to catch up after a load, a reconnect or
// a missed line, from GET /api/mlagents/output. Every line is put in as text, never as markup.
const TERM_MAX = 1000; // lines kept on the page: as many as the control center keeps
const TERM_LIVE = new Set(["waiting", "training", "stopping"]);
const TERM_LEDS = { waiting: "standby", training: "live", stopping: "busy", finished: "off", stopped: "off", failed: "fault" };
// "Ready" is said only once the trainer listens for Unity: before that, pressing Play would find nobody.
const TERM_SAYS = {
  starting: "ML-Agents is starting up. It will say when it is ready.",
  waiting: "ML-Agents is ready. Press Play in Unity to start training.",
  training: "ML-Agents training started.",
  finished: "ML-Agents training finished.",
  stopped: "ML-Agents training stopped.",
  failed: "ML-Agents training failed.",
};
const TERM_STARTING = "ML-Agents is starting up. Press Play once it says it is waiting for Unity.";
const TERM_IDLE = { serial: null, state: "idle", listening: false }; // what the page has seen while no run exists
const TERM_CLOSED_KEY = "gazevoice.terminal.closed"; // sessionStorage: the serial of the run whose panel was closed
const TERM_EXCEPTION = /^(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Exception)\b/; // "OSError: …", "mlagents_envs.exception.UnityTimeOutException: …"

// What a line is, for its colour: "error", "warn", "progress" or null.
function termKind(text) {
  if (/^\s*\[ERROR\]/.test(text) || /^\s*Traceback\b/.test(text) || TERM_EXCEPTION.test(text)) return "error";
  if (/^\s*\[WARNING\]/.test(text)) return "warn";
  if (text.includes(". Step: ")) return "progress";
  return null;
}

// The run the ML-Agents unit reports: {run_id, serial, state, listening}. null when there is none, and undefined while the
// unit is still being checked, so that is never taken for a change.
function trainerRun(comp) {
  if (!comp || comp.health !== "ready") return undefined;
  return comp.run || null;
}

// The panel's line of words. While the trainer isn't listening yet it says so, whatever the unit's summary was made of.
function terminalStatus(comp, now) {
  if (now && now.state === "waiting" && !now.listening) return TERM_STARTING;
  return comp ? comp.summary : "";
}

// The page is about this run now: forget the lines of the one before (a run with the same name counts its lines from 1
// again). Closing the panel was for a serial, so a run with another one shows it again.
function startTerminalRun(runId, serial) {
  const t = S.term;
  t.runId = runId;
  t.serial = serial;
  t.last = 0;
  t.shown = false;
  t.following = true;
  $("terminal-log").replaceChildren();
  $("terminal-jump").hidden = true;
}

// Add lines (numbered above S.term.last, in order) to the screen, keeping the newest in view while it is being followed.
function termAppend(records) {
  const screen = $("terminal-log");
  const follow = S.term.following;
  screen.append(...records.map((record) => h("div", { class: "term-line", "data-kind": termKind(record.text), text: record.text })));
  S.term.last = records[records.length - 1].n;
  S.term.shown = true;
  while (screen.children.length > TERM_MAX) screen.firstChild.remove();
  if (follow) screen.scrollTop = screen.scrollHeight;
}

function onTrainingOutput(data) {
  const t = S.term;
  if (!data || typeof data.run_id !== "string" || !Number.isInteger(data.serial) || !Number.isInteger(data.n)
      || typeof data.text !== "string") return;
  if (data.serial === t.dismissed) return;
  if (data.serial !== t.serial) startTerminalRun(data.run_id, data.serial);
  if (data.n <= t.last) return; // already on the page
  if (data.n > t.last + 1) fillTerminal(); // a line was missed: ask for it, and for everything after it
  else termAppend([data]);
  renderTerminal();
}

// Show what GET /api/mlagents/output answered, asked (after `asked`) while the page was on the run `from`. True when it was
// another run than the page's, so that lines before `asked` were left out of it and it has to be asked for again from the start.
function takeOutput(data, asked, from) {
  const t = S.term;
  if (!data || typeof data.run_id !== "string" || !Number.isInteger(data.serial) || !Array.isArray(data.lines)) return false;
  if (data.serial === t.dismissed) return false;
  if (t.serial !== from && data.serial === from) return false; // about the run the page has left since it asked
  if (data.serial !== t.serial) {
    startTerminalRun(data.run_id, data.serial);
    if (asked > 0) return true;
  }
  const fresh = data.lines.filter((line) => line.n > t.last);
  if (fresh.length) termAppend(fresh);
  renderTerminal();
  return false;
}

// Ask for the lines after the last one shown. One fetch at a time; one more follows if another was wanted meanwhile.
async function fillTerminal() {
  const t = S.term;
  if (t.filling) {
    t.again = true;
    return;
  }
  t.filling = true;
  try {
    for (let round = 0; round < 3; round += 1) {
      t.again = false;
      const asked = t.last;
      const from = t.serial;
      let data;
      try {
        data = await getJSON(`/api/mlagents/output?after=${asked}`);
      } catch {
        return; // the next event, reconnect or load tries again
      }
      if (!takeOutput(data, asked, from) && !t.again) break;
    }
  } finally {
    t.filling = false;
  }
}

// Say a change of the trainer's run aloud, only for the ones worth hearing and only while the panel is up. A waiting run is
// "starting up" until it is listening for Unity and "ready" only after that, also when Unity lost it and it starts over.
// Another run, even one with the same name, is a change too.
function noteTrainer(now, show) {
  if (now === undefined) return; // still being checked
  const here = now || TERM_IDLE;
  const before = S.term.seen;
  S.term.seen = here;
  if (before === null || !show) return;
  const waiting = here.state === "waiting";
  if (before.serial === here.serial && before.state === here.state && (!waiting || before.listening === here.listening)) return;
  const words = waiting && !here.listening ? TERM_SAYS.starting : TERM_SAYS[here.state];
  if (!words) return;
  const comp = component("mlagents");
  // The summary of a failure ends with "The log is at <path>." Aloud, a path is only noise.
  const why = here.state === "failed" && comp && comp.summary ? comp.summary.replace(/\s*The log is at\b[\s\S]*$/, "") : "";
  announce(why ? `${words} ${why}` : words);
}

function renderTerminal() {
  const box = $("terminal");
  if (!box) return;
  const t = S.term;
  const comp = component("mlagents");
  const now = trainerRun(comp);
  if (now && now.serial !== t.serial) {
    // The unit is on another run than the page: start over, and ask for that run's lines.
    startTerminalRun(now.run_id, now.serial);
    fillTerminal();
  }
  const live = Boolean(now && TERM_LIVE.has(now.state));
  const show = t.serial !== null && t.serial !== t.dismissed && (t.shown || live);
  noteTrainer(now, show);
  const wasHidden = box.hidden;
  box.hidden = !show;
  if (!show) return;
  $("terminal-run").textContent = t.runId;
  $("terminal-status").textContent = terminalStatus(comp, now);
  if (now) $("terminal-led").dataset.led = now.state === "waiting" && !now.listening ? "busy" : TERM_LEDS[now.state] || "off";
  const stop = Boolean(comp && (comp.actions || []).find((action) => action.id === "stop"));
  const stopKey = $("terminal-stop");
  // A key that goes away takes the focus with it, so the focus goes to the log, which can be scrolled with the keyboard.
  if (!stop && document.activeElement === stopKey) $("terminal-log").focus({ preventScroll: true });
  stopKey.hidden = !stop;
  stopKey.disabled = isBusy("mlagents");
  const job = runningJob("mlagents");
  stopKey.textContent = job && job.action === "stop" ? "Stopping…" : "Stop training";
  if (wasHidden && t.following) {
    const screen = $("terminal-log");
    screen.scrollTop = screen.scrollHeight; // a hidden box has no scroll position to keep
  }
}

// A closed panel stays closed for that run when the page is loaded again. A browser that won't keep it only forgets.
function rememberClosed(serial) {
  try {
    sessionStorage.setItem(TERM_CLOSED_KEY, String(serial));
  } catch {
    // not kept
  }
}

function recallClosed() {
  try {
    const text = sessionStorage.getItem(TERM_CLOSED_KEY);
    return text !== null && /^\d+$/.test(text) ? Number(text) : null;
  } catch {
    return null;
  }
}

function closeTerminal() {
  const t = S.term;
  if (t.serial === null) return;
  t.dismissed = t.serial;
  rememberClosed(t.serial);
  renderTerminal();
  const next = document.querySelector("#voice .key"); // the box the focus was in is gone
  if (next) next.focus();
}

function jumpToLatest() {
  const screen = $("terminal-log");
  S.term.following = true;
  $("terminal-jump").hidden = true;
  screen.scrollTop = screen.scrollHeight;
  screen.focus({ preventScroll: true }); // the key just pressed is gone
}

// Scrolling up leaves the newest line behind: stop following and offer the way back. Reaching the end follows again.
function onTerminalScroll() {
  const screen = $("terminal-log");
  const atEnd = screen.scrollHeight - screen.scrollTop - screen.clientHeight < 24;
  S.term.following = atEnd;
  $("terminal-jump").hidden = atEnd;
}

function wireTerminal() {
  $("terminal-close").addEventListener("click", closeTerminal);
  $("terminal-stop").addEventListener("click", () => runAction("mlagents", "stop"));
  $("terminal-jump").addEventListener("click", jumpToLatest);
  $("terminal-log").addEventListener("scroll", onTerminalScroll);
}

// ---------- live updates ----------

// A unit's state changed after the page got its snapshot (a slow check finished, or a training run moved on). The page asks
// for a fresh snapshot a moment later. The ML-Agents unit's state is also taken in straight away, so the terminal panel's
// status, keys and run are never a refresh behind the lines it shows.
function onComponentUpdated(late) {
  const shown = component(late.id);
  const changed = !shown || shown.health !== late.health || shown.summary !== late.summary;
  if (shown && late.id === "mlagents") {
    S.state.components[S.state.components.indexOf(shown)] = late;
    renderTerminal();
  }
  if (changed) {
    clearTimeout(onComponentUpdated.timer);
    onComponentUpdated.timer = setTimeout(refresh, 400);
  }
}

function connectEvents() {
  const source = new EventSource("/api/events");
  let wasDown = false;
  source.addEventListener("open", () => {
    S.link = "live";
    renderLink();
    if (wasDown) {
      wasDown = false;
      loadJobs();
      refresh();
      fillTerminal();
    }
  });
  source.addEventListener("error", () => {
    S.link = "reconnecting";
    wasDown = true;
    renderLink();
  });
  source.addEventListener("job.started", (event) => {
    const { job } = JSON.parse(event.data);
    S.jobs.set(job.id, job);
    S.open.add(job.id);
    if (job.component_id === "workflow") S.stageTests.clear();
    renderAll();
  });
  source.addEventListener("job.log", (event) => {
    const { job_id: jobId, line } = JSON.parse(event.data);
    const job = S.jobs.get(jobId);
    if (!job) return;
    job.lines.push(line);
    if (job.lines.length > MAX_LINES) job.lines.splice(0, job.lines.length - MAX_LINES);
    appendLine(job, line);
    trackWorkflow(job, line);
  });
  source.addEventListener("job.finished", (event) => {
    const { job } = JSON.parse(event.data);
    S.jobs.set(job.id, job);
    const what = `${nameOf(job.component_id)} ${actionLabel(job.component_id, job.action).toLowerCase()}`;
    announce(job.state === "failed" ? `${what} failed: ${job.error}` : `${what} finished`);
    if (job.component_id === "workflow") {
      S.workflowStep = null;
      setTimeout(() => { S.stageTests.clear(); renderChain(); }, 12000);
    }
    renderAll();
    refresh();
  });
  source.addEventListener("training.output", (event) => {
    onTrainingOutput(JSON.parse(event.data));
  });
  source.addEventListener("voice.state", (event) => {
    const data = JSON.parse(event.data);
    const wasOn = voiceOn();
    S.voice = { ...voice(), ...data };
    if (voiceOn() !== wasOn) S.voice.missing = [];
    if (isTesting() && S.studySelectedTask === "W0") renderStudy();
    renderVoice();
  });
  source.addEventListener("voice.command", (event) => {
    upsertCommand(JSON.parse(event.data));
    renderVoice();
  });
  source.addEventListener("study.updated", (event) => {
    S.study = JSON.parse(event.data);
    if (S.state) S.state.study = S.study;
    renderStudy();
    renderVoice();
  });
  source.addEventListener("component.updated", (event) => {
    onComponentUpdated(JSON.parse(event.data));
  });
  source.addEventListener("settings.updated", (event) => {
    if (S.state) S.state.settings = JSON.parse(event.data);
    preservingFocus(renderRouting);
  });
}

async function loadJobs() {
  try {
    const { jobs } = await getJSON("/api/jobs");
    for (const job of jobs) S.jobs.set(job.id, job);
  } catch {
    // The state refresh reports the outage.
  }
  renderLog();
}

let inFlight = null;
// fresh=true (the Refresh key) re-runs every probe; otherwise the server may reuse
// answers from the last few seconds, which keeps a busy Mac responsive.
function refresh(fresh = false) {
  if (inFlight) return inFlight;
  const button = $("refresh");
  button.disabled = true;
  button.textContent = "Checking…";
  inFlight = (async () => {
    try {
      S.state = await getJSON(fresh ? "/api/state?fresh=1" : "/api/state");
      S.voice = S.state.voice || null;
      S.study = S.state.study || null;
      S.offline = false;
    } catch {
      S.offline = true;
    } finally {
      S.loading = false;
      inFlight = null;
      button.disabled = false;
      button.textContent = "Refresh";
      renderAll();
      scheduleRecheck();
    }
  })();
  return inFlight;
}

// A unit that's still checking (a busy Mac) gets looked at again soon, not in 45 s.
function scheduleRecheck() {
  clearTimeout(scheduleRecheck.timer);
  const pending = components().some((c) => c.health === "checking");
  if (pending && !SNAPSHOT) scheduleRecheck.timer = setTimeout(refresh, 4000);
}

function renderAll() {
  preservingFocus(() => {
    renderHeader();
    renderChain();
    renderStudy();
    renderVoice();
    renderRack();
    renderRouting();
    renderLog();
    renderTerminal();
  });
}

function start() {
  $("refresh").addEventListener("click", () => refresh(true));
  $("check-all").addEventListener("click", () => {
    const workflow = component("workflow");
    const spec = workflow && workflow.actions.find((a) => a.id === "check");
    if (!spec) return;
    const armed = S.armed && S.armed.cid === "workflow" && S.armed.until > Date.now();
    if (spec.confirm && !armed) {
      S.armed = { cid: "workflow", aid: "check", until: Date.now() + ARM_MS };
      clearTimeout(pressKey.timer);
      pressKey.timer = setTimeout(() => { disarm(); renderHeader(); }, ARM_MS);
      renderAll();
      return;
    }
    runAction("workflow", "check");
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && S.talkHeld) {
      cancelTalk();
    } else if (event.key === "Escape" && S.armed) {
      disarm();
      renderHeader();
    }
  });
  document.addEventListener("keyup", (event) => {
    if (S.talkHeld && (event.key === " " || event.key === "Enter")) releaseTalk();
  });

  S.term.dismissed = recallClosed();
  wireTerminal();
  renderAll();
  loadJobs();
  refresh();
  fillTerminal();
  if (SNAPSHOT) return;

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refresh();
  });
  setInterval(() => {
    if (document.visibilityState === "visible") refresh();
  }, REFRESH_MS);
  setInterval(() => {
    // Keep "2 min ago" labels honest without refetching.
    if (!S.armed) preservingFocus(renderRack);
  }, 30000);
  connectEvents();
}

start();
