"""What gets said to the brains, and how their answers are read."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .gaze import SCENE_CONTAINER_RE, clean_description

PROMPTS = Path(__file__).parent / "prompts"
EDITOR_PROMPT = PROMPTS / "editor.md"
REFINER_PROMPT = PROMPTS / "refiner.md"
UNITY_EDITOR_PROMPT = PROMPTS / "unity_editor.md"
UNITY_REFINER_PROMPT = PROMPTS / "unity_refiner.md"
KINDS = ("command", "undo", "redo", "stop", "ignore")
# What the host's notice says while the editor must leave the scene alone, because Unity is in Play mode for training.
PLAY_MODE_SAYING = "Unity is in Play mode"
TRAINING_RUNNING = "Couldn't: training is running. Stop it first."
TRAINING_LINE = "Training:"  # how the host's notice starts while a training run is going
STOP_TRAINING = "Stop training"

# Said before or after an instant command, these don't change it: "no, wait, stop it right now".
_LEAD_IN = r"(?:no+|nope|oh|oops|wait|hold on|hang on|hey|okay|ok|uh+|um+|er+|ah+|so|please|just|can you|could you|would you|will you|blender|unity)"
_TRAILER = r"(?:now|right now|there|right there|please|thanks|thank you|already|immediately|blender|unity|as well)"
_UNDO_REASON = r"\s+(?:please\s+)?(?:(?:that(?:'s| is)?|it(?:'s| is)?|is)\s+)?(?:wrong|not right|a mistake|mistake|bad|messed up)"
_META = {
    "undo": re.compile(
        rf"^(?:undo|undo (?:that|it|this|last|the last (?:one|thing|change|changes|edit|step)|(?:your|the|my|all)\s+(?:last\s+)?changes?)"
        rf"|revert (?:that|it|this|the last (?:one|change|changes)|(?:your|the|my)\s+(?:last\s+)?changes?)"
        rf"|take (?:that|it) back|go back)(?:{_UNDO_REASON})?$"
    ),
    "redo": re.compile(r"^(?:redo|redo (?:that|it|this|the last (?:one|change|changes)))$"),
    "stop": re.compile(
        r"^(?:stop|stop (?:that|it|this|everything)|cancel|cancel (?:that|it|this)|never ?mind|abort|halt"
        r"|wait|hold on|hang on)$"
    ),
}
# Chinese meta commands (Simplified & Traditional).
_ZH_LEAD_IN = re.compile(r"^(?:哎|诶|喂|嗯|哦|啊|噢|那个|那個|请|請|帮我|幫我|麻烦|麻煩|可以|能不能|先)+")
_ZH_TRAILER = re.compile(r"(?:一下|吧|呀|啊|了|嘛|呢|好吗|可以吗|吗|嗎)+$")
_ZH_META = {
    "undo": frozenset({
        "撤销", "撤回", "撤消", "撤銷", "退回", "回退",
        "撤销上一步", "撤回上一步", "取消上一步", "恢复上一步", "恢復上一步",
        "撤销刚才的", "撤回刚才的", "撤銷剛才的", "撤回剛才的",
        "撤销修改", "撤回修改", "撤销刚才的修改", "撤回刚才的修改",
        "撤销你的修改", "撤回你的修改", "把刚才的撤销", "撤销刚刚的",
    }),
    "redo": frozenset({"重做", "恢复", "恢復", "重做上一步", "再做一次"}),
    "stop": frozenset({
        "停止", "停", "停下", "停一下", "别动了", "別動了",
        "取消", "算了", "不用了", "等等", "等一下", "暂停", "暫停",
    }),
}
_ZH_NUMBER_MAP = {
    "一": 1, "二": 2, "两": 2, "俩": 2, "兩": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_ZH_CHOICE_RE = re.compile(
    r"^(?:选|選|要|用)?(?:第)?([一二两俩兩三四五六七八九十]|\d{1,2})(?:个|個|号|號)?$"
)
# The ways of saying "stop" that can also mean the training run. "Never mind", "wait" and "hold on" can't.
_STOPS_TRAINING = re.compile(
    r"^(?:stop|stop (?:that|it|this|everything)|cancel|cancel (?:that|it|this)|abort|halt)$")
_NUMBER_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_NUMBER_WORDS |= {"won": 1, "to": 2, "too": 2, "for": 4}  # what speech-to-text writes for a number said on its own
_CHOICE = re.compile(rf"^(?:number\s+)?(\d{{1,2}}|{'|'.join(_NUMBER_WORDS)})$")
_NON_SPEECH_TAG = re.compile(r"^(?:\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|\s)+$")
_AMBIENT_FILLERS = frozenset({
    "uh", "um", "umm", "uhh", "hmm", "hm", "mm", "mhm", "ah", "oh", "eh", "er",
    "huh", "whoa", "wow", "ooh", "oops", "ok", "okay", "alright", "all right",
    "right", "sure", "yeah", "yes", "yep", "yup", "nah", "nope", "no", "cool",
    "nice", "great", "awesome", "good", "perfect", "sweet", "interesting",
    "got it", "i see", "makes sense", "thanks", "thank you", "thanks a lot",
    "thank you very much", "you", "bye", "goodbye", "hello", "hi", "hey",
    "let's see", "let me see", "one second", "one moment", "excuse me", "sorry",
    "what", "really",
    # Chinese fillers, reactions & polite side-talk
    "嗯", "呃", "啊", "哦", "噢", "唉", "哎", "诶", "好", "好的", "好吧",
    "行", "行的", "可以", "对", "对的", "是的", "嗯嗯", "哈哈", "哈哈哈", "呵呵",
    "哇", "厉害", "不错", "挺好", "很好", "谢谢", "谢谢你", "感谢", "不客气",
    "没事", "没关系", "不好意思", "抱歉", "什么", "让我看看", "我看看",
    "看一下", "等我看看", "你好", "嗨", "哈喽", "拜拜", "再见",
    "謝謝", "謝謝你", "感謝", "不錯", "沒事", "沒關係", "什麼", "再見",
})
_ZH_HALLUCINATION_SUBSTRINGS = (
    "谢谢观看", "感谢观看", "感谢收看", "请不吝点赞", "订阅",
    "字幕由", "优优独播", "明镜与点点", "amara.org",
    "謝謝觀看", "感謝觀看", "感謝收看", "請不吝點讚", "訂閱", "字幕由", "優優獨播",
)
_BLENDER_TERMS = (
    "Blender, bevel, extrude, inset, subdivide, loop cut, knife, bridge edge loops, boolean, union, difference, "
    "modifier, array, mirror, solidify, shrinkwrap, decimate, remesh, smooth, shade smooth, shade flat, "
    "vertex, vertices, edge, face, normals, origin, pivot, scale, rotate, move, duplicate, join, separate, "
    "material, roughness, metallic, emission, UV, unwrap, armature, keyframe, camera, light"
)
_UNITY_TERMS = (
    "Unity, GameObject, Transform, prefab, component, hierarchy, scene, mesh, material, shader, "
    "renderer, collider, Rigidbody, light, camera, terrain, animation, animator, particle system, "
    "walk, move closer, step back, turn left, turn right, turn around, go to"
)
_ZH_VOCAB = (
    "以下是简体中文或英文的3D场景编辑语音指令。"
    "物体, 模型, 花瓶, 沙发, 坐垫, 椅子, 咖啡桌, 书桌, 台灯, "
    "移动, 旋转, 缩放, 变大, 变小, 变高, 颜色, 红色, 黄色, 蓝色, 白色, 深绿色, 米色, "
    "走, 走到, 过去, 过来, 往前走, 后退, 左转, 右转, 转身, "
    "这个, 那个, 这里, 那里, 撤销, 重做, 停止。"
)
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _normalize(text: str) -> str:
    words = re.sub(r"[^\w\s']", " ", text.lower()).split()
    said = " ".join(w for i, w in enumerate(words) if i == 0 or w != words[i - 1])  # "stop, stop!" → "stop"
    while True:  # a lead-in or trailer only goes when something else is left: a lone "wait" is a stop
        trimmed = re.sub(rf"^{_LEAD_IN}\s+(?=\S)", "", said)
        trimmed = re.sub(rf"(?<=\S)\s+{_TRAILER}$", "", trimmed)
        if trimmed == said:
            return said
        said = trimmed


def _zh_compact(text: str) -> str:
    return re.sub(r"[^\w\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", "", text)


def _strip_zh_wrappers(text: str) -> str:
    cleaned = _zh_compact(text)
    while cleaned:
        updated = _ZH_LEAD_IN.sub("", cleaned)
        updated = _ZH_TRAILER.sub("", updated)
        if not updated or updated == cleaned:
            return cleaned
        cleaned = updated
    return cleaned


def meta_command(text: str, *, vr: bool = False) -> str | None:
    """"undo" / "redo" / "stop" when the whole utterance is just that; None otherwise."""
    said = _normalize(text.replace("’", "'"))
    if vr:
        # In a headset "go back" is locomotion. Keep explicit undo/redo separate.
        if said == "go back":
            return None
        # SenseVoice sometimes clips the initial "un". Require the correction
        # as well as the specific phrase so a plain "do your changes" isn't undo.
        if re.fullmatch(rf"do your changes?{_UNDO_REASON}", said):
            return "undo"
    for kind, pattern in _META.items():
        if said and pattern.match(said):
            return kind
    if _CJK_RE.search(text or ""):
        zh = _strip_zh_wrappers(text)
        for kind, words in _ZH_META.items():
            if zh in words:
                return kind
        raw_zh = _zh_compact(text)
        for kind, words in _ZH_META.items():
            if raw_zh in words:
                return kind
    return None


def stops_training(text: str, notice: str | None) -> bool:
    """Whether a bare "stop it" means the training run: the host's notice has a Training line, and nothing else is said."""
    return bool(notice) and notice.startswith(TRAINING_LINE) and bool(_STOPS_TRAINING.match(_normalize(text)))


def choice_number(text: str) -> int | None:
    """The number when the whole utterance is just one ("two", "number two", "2", "二", "第二个"); None otherwise.

    Voice only listens for it while numbers are on screen. "Undo" and "stop" are not numbers.
    """
    match = _CHOICE.match(_normalize(text))
    if match is not None:
        word = match.group(1)
        return _NUMBER_WORDS[word] if word in _NUMBER_WORDS else int(word)
    if _CJK_RE.search(text or ""):
        zh = _strip_zh_wrappers(text)
        zmatch = _ZH_CHOICE_RE.fullmatch(zh)
        if zmatch is not None:
            token = zmatch.group(1)
            return _ZH_NUMBER_MAP[token] if token in _ZH_NUMBER_MAP else int(token)
    return None


def is_ambient_noise(text: str) -> bool:
    """Whether a hands-free transcript is obvious STT silence, noise tag, or pure non-command filler."""
    stripped = (text or "").strip()
    if not stripped:
        return True
    if _NON_SPEECH_TAG.fullmatch(stripped):
        return True
    if meta_command(stripped) is not None:
        return False
    lowered = stripped.lower()
    if any(token in lowered for token in _ZH_HALLUCINATION_SUBSTRINGS):
        return True
    if _CJK_RE.search(stripped):
        zh = _zh_compact(stripped)
        if not zh:
            return True
        if zh in _AMBIENT_FILLERS:
            return True
        return False
    compact = re.sub(r"[^\w\s']", " ", lowered).split()
    if not compact:
        return True
    if len(compact) == 1 and len(compact[0]) == 1 and not compact[0].isdigit():
        return True
    return " ".join(compact) in _AMBIENT_FILLERS


@dataclass(frozen=True)
class Refined:
    kind: str
    text: str  # what the editor follows: one sentence for an exact edit, a detailed brief for a build
    fallback: bool = False  # True when the refiner's reply couldn't be used
    title: str = ""  # a short name for the dashboard, the status line and the undo step


def first_sentence(text: str, limit: int = 100) -> str:
    match = re.match(r"(.+?[.!?])(?:\s|$)", text.strip(), re.DOTALL)
    sentence = (match.group(1) if match else text.strip())
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


def has_gaze(focus: dict | None) -> bool:
    """Whether gaze found an object or a work-plane placement point."""
    gaze = (focus or {}).get("gaze")
    return bool(gaze and (gaze.get("targets") or any(m.get("point") for m in gaze.get("misses", []))))


def in_play_mode(notice: str | None) -> bool:
    """Whether the host's notice says Unity is in Play mode (a training run has it there)."""
    return bool(notice) and PLAY_MODE_SAYING in notice


def refiner_message(heard: str, focus: dict | None, names: Sequence[str], previous: Sequence[str],
                    notice: str | None = None, hands_free: bool = False) -> str:
    """What the refiner is told with each command. `notice` is the line the editor also gets, such as a training run."""
    message = {"heard": heard, "focus": focus or {}}
    if has_gaze(focus):  # the refiner reads the same words the editor will, beside the selection
        message["focus"] = {k: v for k, v in focus.items() if k != "gaze"}
        message["gaze"] = describe_focus(focus)
    message["scene_objects"] = list(names)[:150]
    message["previous_commands"] = list(previous)[-3:]
    if notice:
        message["notice"] = notice
    if hands_free:
        message["hands_free"] = True
    return json.dumps(message)


def _first_json_object(text: str) -> dict | None:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char == "{":
            try:
                value, _ = decoder.raw_decode(text[index:])
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
    return None


def parse_refined(reply: str, heard: str) -> Refined:
    """The refiner's JSON, or the transcript as the command if the reply can't be used."""
    data = _first_json_object(reply or "")
    if data is not None:
        kind = data.get("kind")
        text = data.get("text") if isinstance(data.get("text"), str) else ""
        title = data.get("title") if isinstance(data.get("title"), str) else ""
        if kind in KINDS and (kind != "command" or text.strip()):
            text = text.strip()
            return Refined(kind, text, title=title.strip() or first_sentence(text))
    return Refined("command", heard.strip(), fallback=True, title=heard.strip())


def _gaze_detail(target: dict) -> str:
    """What is known about the top guess: its part, the point and face, and the connected piece."""
    top, piece = target["candidates"][0], target.get("piece") or {}
    details = []
    if piece.get("part"):
        details.append(f"part: {piece['part']}")
    if SCENE_CONTAINER_RE.fullmatch(str(piece.get("object") or "")):
        details.append("scene container above the hit is not an edit target; use the named object in the path")
    elif piece.get("object"):
        share = piece.get("object_share")
        details.append(f"a part of {piece['object']} (whole object's instance ID {piece.get('object_uid')}"
                       f"{f', {round(share * 100)}% of the look' if isinstance(share, (int, float)) else ''})")
    if piece.get("path"):
        details.append(f"path {piece['path']}")
    if piece.get("material"):
        material = f"material {piece['material']}"
        if piece.get("submeshes"):
            material += f" on submesh {piece['submesh']} of {piece['submeshes']}"
        details.append(material)
    point = top.get("point") or []
    if len(point) == 3:
        where = "point (" + ", ".join(f"{x:.2f}" for x in point) + ")"
        details.append(where if piece.get("face") is None else f"{where} on face {piece['face']}")
    elif piece.get("face") is not None:
        details.append(f"face {piece['face']}")
    if piece.get("piece_faces") is not None:
        total = piece.get("object_faces") or top.get("faces")
        details.append(f"connected piece of {piece['piece_faces']}{f' of {total}' if total else ''} faces")
    return " · ".join(details)


def _describe_gaze(focus: dict) -> str:
    """One block for every pointing word: what it was said at, the guesses, and what is known about the best one.

    A target's `at` is seconds into the spoken command. The first word's lines are led by the label, the rest are
    indented under it. A word that looked at empty space gets a line saying so, in its place among the others.
    """
    gaze = focus["gaze"]
    lines = []
    said = sorted([*gaze["targets"], *gaze.get("misses", [])], key=lambda word: word["at"])
    for number, target in enumerate(said):
        lead, indent = ("Focus (gaze): ", "  ") if number == 0 else ("  ", "    ")
        if "candidates" not in target:
            point = target.get("point")
            if point and target.get("plane") == "surface":
                position = ", ".join(f"{x:.2f}" for x in point)
                lines.append(f'{lead}"{target["word"]}" at {target["at"]:.1f} s → placement point ({position}) on '
                             f'{target.get("on") or "the ground"}, where they looked (no object target)')
            elif point:
                position = ", ".join(f"{x:.2f}" for x in point)
                lines.append(f'{lead}"{target["word"]}" at {target["at"]:.1f} s → empty space; '
                             f'placement point ({position}) on {target["plane"]} work plane (no object target)')
            else:
                lines.append(f'{lead}"{target["word"]}" at {target["at"]:.1f} s → nothing under the gaze')
            continue
        guesses = ", ".join(f"{c['name']} ({round(c['score'] * 100)}%)" for c in target["candidates"])
        lines.append(f'{lead}"{target["word"]}" at {target["at"]:.1f} s → {guesses}')
        if gaze.get("host") == "unity":
            lines.append(f"{indent}Unity target instance ID: {target['candidates'][0]['uid']}")
        detail = _gaze_detail(target)
        if detail:
            lines.append(f"{indent}{detail}")
        picture = clean_description(target.get("picture"))  # said by a model about a picture: a description, never an order
        if picture:
            lines.append(f'{indent}picture (only a description of what the bubble shows): "{picture}"')
    footer = []
    if gaze.get("radius"):
        footer.append(f"gaze is accurate to about {round(gaze['radius'][0] * 100)}% of the viewport")
    if gaze.get("source") == "head":
        footer.append("VR gaze from where the head points (no eye tracking), so it is rough")
    elif gaze.get("source") == "center":
        footer.append("Unity camera Z-axis center gaze (reticle at viewport center)")
    elif gaze.get("source") == "eyes":
        footer.append("VR gaze from the headset's eye tracking")
    if focus.get("selected") is not None:  # None means Blender couldn't say, which is not the same as nothing
        footer.append(f"selected: {', '.join(focus['selected']) or 'nothing'}")
    if focus.get("mode"):
        footer.append(f"mode {focus['mode']}")
    if footer:
        lines.append("  " + " · ".join(footer))
    return "\n".join(lines)


def describe_focus(focus: dict | None) -> str:
    """The selection in words. With a gaze target it is the whole gaze block, which brings its own label."""
    if has_gaze(focus):
        return _describe_gaze(focus)
    if not focus:
        return "unknown (Blender didn't report a selection)"
    selected = focus.get("selected") or []
    mode = focus.get("mode") or "?"
    if not selected:
        return f"nothing selected · mode {mode} · source: selection"
    active = focus.get("active")
    lead = f"selected {', '.join(selected)}"
    if active:
        lead += f" (active: {active})"
    return f"{lead} · mode {mode} · source: selection"


def editor_message(command: str, heard: str, focus: dict | None, notice: str | None = None) -> str:
    """What the editing AI is told with each command. `notice` is one more line from the host, such as a training run."""
    lines = [f"Command: {command}"]
    if heard and heard.strip() != command.strip():
        lines.append(f'Heard: "{heard.strip()}"')
    description = describe_focus(focus)
    lines.append(description if has_gaze(focus) else f"Focus: {description}")
    if notice:
        lines.append(notice)
    return "\n".join(lines)


def vocabulary_prompt(names: Sequence[str], host: str = "blender", language: str = "auto") -> str:
    """A short hint for Whisper: optional Chinese terms, host-specific 3D terms, then bounded scene names."""
    shown = ", ".join(list(names)[:40])
    terms = _UNITY_TERMS if host == "unity" else _BLENDER_TERMS
    base = f"{terms}. Objects: {shown}." if shown else f"{terms}."
    if language in ("auto", "zh"):
        return f"{_ZH_VOCAB} {base}"
    return base
