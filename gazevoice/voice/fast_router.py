"""Fast local intent classifier & direct Unity tool router (zero-LLM fast path).

Sits in front of the Refiner and Editor LLMs with a 3-tier decision cascade:

  Tier 0 (ignore):
      Drops ASR hallucinations, gibberish/stutters, noise tags, and pure
      conversational chatter (both English and Chinese) in < 1 ms without
      calling any LLM.

  Tier 1 (direct):
      Detects high-confidence, repetitive 1-shot commands (color change,
      rotate, scale, vertical/gaze move, delete, duplicate, select, walk/turn,
      and clean 2-step same-target combos like "rotate 90° and make 1.5x taller")
      and compiles them into direct Unity bridge tool calls — skipping BOTH
      the Refiner LLM and the Editor LLM.

  Tier 2 (llm):
      Any creative, multi-object relational layout, ambiguous target, multi-submesh
      material, scripting/lighting, or complex instruction escalates transparently
      to the full Refiner + Editor LLM pipeline.

Also provides a lightweight, zero-dependency multilingual character-ngram TF-IDF
cosine prototype classifier (`PrototypeClassifier`) with an optional pluggable
`SemanticClassifier` protocol so local ONNX embedding models can be attached
without changing the router interface.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol, Sequence

from .commands import choice_number, is_ambient_noise, meta_command
from .gaze import CONFIDENT_GAP, CONFIDENT_SCORE, POINTING_WORDS, SCENE_CONTAINER_RE, ZH_OBJECT_WORDS, ZH_PLACE_WORDS
from .laya_client import LayaVerdict

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_NON_WORD_RE = re.compile(r"[^\w\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff#]+")


# --- public decision types -------------------------------------------------------------------

@dataclass(frozen=True)
class ToolStep:
    """One direct Unity bridge action (executed without invoking an LLM)."""

    kind: str  # set_color | rotate | scale | move_rel | move_to_point | delete_object | duplicate_object | select_object | walk_to
    arguments: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    mutates: bool = True


@dataclass(frozen=True)
class RouteDecision:
    """Outcome of the fast local router."""

    tier: str  # "ignore" | "direct" | "llm"
    reason: str
    confidence: float = 1.0
    title: str = ""
    steps: tuple[ToolStep, ...] = ()
    target_uid: int | None = None
    target_name: str = ""
    target_query: str = ""  # unique scene name resolved via get_scene_objects if target_uid is None
    needs_target: bool = False
    use_whole_object: bool = False


class SemanticClassifier(Protocol):
    """Optional semantic intent scorer (e.g. local ONNX embedder or built-in PrototypeClassifier)."""

    def score(self, text: str) -> dict[str, float]:
        """Return similarity scores keyed by 'ignore', 'simple_edit', 'complex_edit'."""
        ...


# --- lightweight zero-dependency multilingual char-ngram prototype classifier ----------------

_PROTOTYPES: dict[str, tuple[str, ...]] = {
    "ignore": (
        # English conversational chatter, experimenter talk, comfort, thinking aloud
        "can you hear me",
        "is the microphone working",
        "is it recording right now",
        "wait let me think about this",
        "let me see what am i supposed to do",
        "this headset is a bit heavy",
        "my eyes feel tired",
        "it looks a bit blurry",
        "sorry excuse me one second",
        "okay i think i am done now",
        "ready for the next task",
        "what should i do next",
        "oh that is pretty cool actually",
        "thank you so much for watching",
        "please like and subscribe to my channel",
        "subtitles by amara org",
        "um uh hmm okay yeah sure",
        "haha oh wait never mind i guess",
        "hello testing one two three",
        # Chinese chatter, experimenter talk, comfort, thinking aloud
        "你能听见我说话吗",
        "麦克风有没有开",
        "现在开始录音了吗",
        "等一下让我想想怎么弄",
        "让我看看这个任务是什么",
        "这个头显有点重有点紧",
        "眼睛有点累有点模糊",
        "不好意思稍等一下",
        "好了我觉得做完了",
        "可以进入下一个任务了吗",
        "接下来要干什么",
        "哇这个还挺有意思的",
        "谢谢观看请不吝点赞订阅",
        "嗯嗯好的行吧没关系",
        "哈哈哦没事没事",
        "你好测试一下一二三",
    ),
    "simple_edit": (
        "make this red",
        "change this color to deep green",
        "turn it warm beige",
        "paint this blue",
        "rotate this 90 degrees",
        "turn it clockwise 45 degrees",
        "make this 1.5 times taller",
        "make it twice as big",
        "scale this smaller",
        "move this here",
        "put this there",
        "move this up half a meter",
        "delete this object",
        "remove that",
        "duplicate this",
        "select this",
        "walk there",
        "go over there",
        "walk forward two meters",
        "step back a little",
        "turn left 90 degrees",
        "turn around",
        "把这个变成红色",
        "改成深绿色",
        "换成浅米色",
        "旋转90度",
        "顺时针转45度",
        "把这个拉高1.5倍",
        "放大两倍",
        "缩小一点",
        "把这个移到这里",
        "放到那里",
        "删除这个",
        "复制这个",
        "选中这个",
        "我想走到那里",
        "往前走两米",
        "后退一点",
        "左转90度",
        "转身",
    ),
    "complex_edit": (
        "create a modern desk lamp on the desk",
        "add a wooden coffee table in the middle of the room",
        "arrange the two chairs flanking and facing the coffee table",
        "align all the vases evenly along the shelf",
        "build a spiral staircase with handrails",
        "change the lighting to warm sunset mood",
        "write a script to make the fan spin continuously",
        "make a realistic ceramic texture with high roughness",
        "在书桌上创建一个现代台灯",
        "把两把椅子摆在咖啡桌两侧并面向桌子",
        "在房间中间添加一个木质书架",
        "把所有花瓶整齐排列在架子上",
        "把灯光调成温暖的日落氛围",
        "写一个脚本让风扇一直旋转",
    ),
}


def _ngrams(text: str) -> Counter[str]:
    norm = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not norm:
        return Counter()
    feats: Counter[str] = Counter()
    # Word tokens (strong signal for English and mixed commands)
    for tok in re.findall(r"[a-z0-9_#]+", norm):
        feats[f"w:{tok}"] += 2.0
    # Character 2-grams and 3-grams (works uniformly across Chinese & English with zero tokenizer)
    compact = norm.replace(" ", "_")
    padded = f"_{compact}_"
    for n in (2, 3):
        if len(padded) >= n:
            for i in range(len(padded) - n + 1):
                feats[f"c{n}:{padded[i:i + n]}"] += 1.0
    return feats


def _cosine(a: Counter[str], b: Counter[str], b_norm: float) -> float:
    if not a or not b or b_norm <= 0.0:
        return 0.0
    dot = sum(val * b[k] for k, val in a.items() if k in b)
    if dot <= 0.0:
        return 0.0
    a_norm = math.sqrt(sum(v * v for v in a.values()))
    return dot / (a_norm * b_norm) if a_norm > 0.0 else 0.0


class PrototypeClassifier:
    """Fast zero-dependency bilingual char-ngram cosine prototype classifier (<0.3 ms)."""

    def __init__(self, prototypes: dict[str, Sequence[str]] | None = None):
        source = prototypes or _PROTOTYPES
        self._vectors: dict[str, list[tuple[Counter[str], float]]] = {}
        for label, samples in source.items():
            vecs = []
            for sample in samples:
                v = _ngrams(sample)
                norm = math.sqrt(sum(x * x for x in v.values()))
                vecs.append((v, norm))
            self._vectors[label] = vecs

    def score(self, text: str) -> dict[str, float]:
        query = _ngrams(text)
        if not query:
            return {"ignore": 1.0, "simple_edit": 0.0, "complex_edit": 0.0}
        out: dict[str, float] = {}
        for label, vecs in self._vectors.items():
            if not vecs:
                out[label] = 0.0
                continue
            sims = sorted((_cosine(query, v, n) for v, n in vecs), reverse=True)
            # Blend top-1 and top-3 mean for stability against single-phrase overlap.
            top1 = sims[0]
            top3 = sum(sims[:3]) / min(3, len(sims))
            out[label] = round(0.65 * top1 + 0.35 * top3, 4)
        return out


_DEFAULT_CLASSIFIER = PrototypeClassifier()


# --- Tier 0: Gibberish / Hallucination / Chatter gate ----------------------------------------

_HALLUCINATION_PHRASES = (
    "thanks for watching",
    "thank you for watching",
    "thanks for listening",
    "please like and subscribe",
    "like and subscribe",
    "subscribe to my channel",
    "subtitles by",
    "captioned by",
    "amara.org",
    "transcribed by",
    "copyright",
    "all rights reserved",
    "www.",
    "http://",
    "https://",
    "谢谢观看",
    "感谢观看",
    "感谢收看",
    "请不吝点赞",
    "点赞订阅",
    "点赞投币",
    "订阅我的频道",
    "字幕由",
    "优优独播",
    "明镜与点点",
    "謝謝觀看",
    "感謝觀看",
    "感謝收看",
    "請不吝點讚",
    "字幕由",
    "優優獨播",
)

_CHATTER_PATTERNS = (
    # English conversational / experiment / hardware chatter (must never collide with 3D edits)
    re.compile(
        r"^(?:(?:oh|ah|um+|uh+|hmm+|well|hey|so|wait|okay|ok|actually|sorry|excuse me)[,\s]+)*"
        r"(?:can you hear me|do you hear me|is (?:the )?(?:mic|microphone|voice|it|this) (?:on|working|recording|listening)"
        r"|testing(?:\s+one\s+two(?:\s+three)?)?|mic check|check check"
        r"|let me (?:see|think|check|look)|hold on let me (?:see|think|check)"
        r"|i(?:'m| am) (?:done|finished|ready|not sure|confused|tired|lost)"
        r"|(?:ready|good) for the next (?:one|task|room|scene)"
        r"|what (?:am i|should i|do i) (?:supposed to|need to)? ?do(?: next)?"
        r"|what time is it|what day is it|how is it going|how's it going"
        r"|how does this work|how do i use this"
        r"|(?:this|the) (?:headset|vr|goggles|screen|view|display) is (?:(?:a bit|a little|so|too|really|very|quite|kind of)\s+)?(?:heavy|tight|loose|blurry|foggy|uncomfortable)"
        r"|my (?:eyes|head|neck) (?:hurt|feel tired|are tired)"
        r"|never ?mind|no worries|that's (?:fine|good|cool|nice|great|awesome|weird|interesting|better)"
        r"|oh (?:cool|nice|great|wow|my god|no|wait|okay|i see)"
        r"|thank you(?: very much| so much)?|thanks(?: a lot)?|you're welcome"
        r"|good (?:morning|afternoon|evening|job)|how are you|nice to meet you)\b[.!?]*$",
        re.IGNORECASE,
    ),
    # Chinese conversational / experiment / hardware chatter
    re.compile(
        r"^(?:哎|诶|嗯|哦|啊|噢|喂|那个|好吧|其实|不好意思)*"
        r"(?:你能听见(?:我(?:说话)?)?吗|听得见吗|麦克风(?:开了吗|有没有开|坏了吗)"
        r"|测试(?:一下)?(?:一二三)?|试一下音|开始录音了吗"
        r"|(?:等一下|稍等(?:一下)?)?(?:让我|我)(?:看看|想想|看一下|想一下)"
        r"|我(?:做完了|弄好了|好了|准备好了|不太清楚|不知道怎么弄|有点累)"
        r"|可以(?:下一个|下一题|下一个任务|开始)了吗"
        r"|(?:这个|这)头显(?:有点|太)?(?:重|紧|松|模糊|晕)"
        r"|眼睛(?:有点)?(?:累|酸|花|晕)|有点晕"
        r"|这个怎么(?:用|弄|操作)|接下来(?:做什么|干什么)"
        r"|没什么|没事没事|算了算了|挺好的|还可以|太棒了|真不错|有意思"
        r"|谢谢(?:你|啦|啊)?|不客气|你好(?:啊)?|早上好|下午好|晚上好|再见|拜拜)[。！？!?.，,\s]*$"
    ),
)

# Strong positive 3D/action/navigation/color/spatial signal tokens — if ANY appear, NEVER Tier-0 ignore!
_EN_DOMAIN_SIGNAL = re.compile(
    r"\b(?:make|change|set|turn|paint|color|colour|recolor|move|put|place|shift|push|pull|raise|lower|lift|drop"
    r"|rotate|spin|flip|tilt|scale|resize|shrink|grow|enlarge|expand|stretch|widen|narrow|shorten|lengthen"
    r"|taller|shorter|bigger|larger|smaller|wider|thicker|thinner|higher|closer|farther|further"
    r"|delete|remove|erase|destroy|clear|duplicate|copy|clone|select|pick|highlight|focus|reset|undo|redo|revert|changes|fix|align|arrange|flank"
    r"|create|add|build|spawn|generate|insert|group|ungroup|attach|detach|parent|hide|show|rename"
    r"|walk|go|step|come|approach|enter|leave|head|take\s+me|bring\s+me|straight|forward|back|backward|left|right|up|down|around"
    r"|degrees?|deg|meters?|metres?|cm|percent|twice|double|half|triple"
    r"|red|crimson|maroon|blue|navy|cyan|teal|green|emerald|olive|lime|yellow|gold|amber|orange|purple|violet|pink|magenta"
    r"|white|ivory|cream|beige|tan|brown|wood|oak|walnut|black|charcoal|gray|grey|silver"
    r"|cube|sphere|cylinder|plane|quad|capsule|vase|sofa|couch|cushion|pillow|chair|table|desk|lamp|light|bowl|shelf"
    r"|rug|carpet|wall|floor|door|window|plant|tree|room|object|model|mesh|material|texture|script|train|play)\b"
    r"|#[0-9a-fA-F]{6}\b",
    re.IGNORECASE,
)

_ZH_DOMAIN_SIGNAL = re.compile(
    r"(?:把|将|变|改|换|涂|染|上色|颜色|调色|移|搬|放|摆|挪|推|拉|抬|升|降|落"
    r"|转|旋|翻|歪|斜|缩|放|大|小|高|矮|宽|窄|长|短|厚|薄|倍|一半|度|米|厘米"
    r"|删|去|移掉|清|复制|拷贝|克隆|选|挑|撤销|撤回|重做|恢复|还原|改错|弄错|创建|新建|生成|添加|建|做|加|隐藏|显示|重命名|对齐|排列|面向|朝向"
    r"|走|去|过|来|前|后|退|进|左|右|上|下|近|远|转身|回头"
    r"|红|蓝|绿|黄|白|黑|灰|米|棕|褐|木|橙|橘|紫|粉|青|金|银|暖|深|浅"
    r"|花瓶|沙发|坐垫|靠垫|椅子|桌|茶几|书桌|台灯|灯|碗|架|地毯|墙|地|门|窗|植物|树|房间|物体|模型|材质|脚本|训练)"
)

_GIBBERISH_VOWELS = frozenset("aeiouy")
_EN_FILLER_TOKENS = frozenset({
    "uh", "um", "umm", "uhh", "er", "erm", "ah", "ahh", "oh", "ohh", "hm", "hmm", "hmmm",
    "mm", "mmm", "mhm", "eh", "huh", "bla", "blah", "blabla", "la", "da", "na", "ha", "haha",
    "hahaha", "hehe", "lol", "whoa", "wow", "oops", "yay", "ugh", "meh", "bleh", "psst", "shh",
    "so", "well", "like", "just", "actually", "basically", "anyway", "anyways", "okay", "ok",
    "yeah", "yep", "yup", "yes", "no", "nah", "nope", "right", "sure", "alright", "fine",
    "and", "but", "or", "the", "a", "an", "to", "of", "in", "on", "at", "for", "with", "is", "are",
})
_ZH_FILLER_CHARS = frozenset("嗯呃啊哦噢唉哎诶哈呵哇嘿哼喂嘛呢吧呀啦咯咧的了着过就那这")


def _is_gibberish(text: str) -> str | None:
    """Detect stutters, repeated syllables, keyboard/phonetic mash, or pure filler sequences."""
    stripped = (text or "").strip()
    if not stripped:
        return "empty"
    lowered = stripped.lower()
    if any(phrase in lowered for phrase in _HALLUCINATION_PHRASES):
        return "hallucination"

    # Chinese / CJK repetition or pure filler strings (e.g. "啊啊啊啊", "嗯嗯嗯好的吧")
    if _CJK_RE.search(stripped):
        compact = re.sub(r"[^\w\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", "", stripped)
        if not compact:
            return "empty"
        if len(compact) == 1 and compact in _ZH_FILLER_CHARS:
            return "filler"
        # Same single character repeated >= 3 times (e.g. "啊啊啊", "嗯嗯嗯", "哈哈哈")
        if len(compact) >= 3 and len(set(compact)) == 1:
            return "gibberish_repeat"
        # Same 2-char syllable repeated >= 3 times (e.g. "这个这个这个", "啦啦啦啦啦啦")
        if len(compact) >= 6 and len(compact) % 2 == 0 and compact[:2] * (len(compact) // 2) == compact:
            return "gibberish_repeat"
        if all(ch in _ZH_FILLER_CHARS for ch in compact) and not _ZH_DOMAIN_SIGNAL.search(compact):
            return "filler"
        return None

    # Latin / English tokens
    tokens = re.findall(r"[a-zA-Z0-9']+", lowered)
    if not tokens:
        return "punctuation_only"
    # Repeated identical token >= 3 times dominating the utterance ("la la la", "the the the")
    if len(tokens) >= 3 and len(set(tokens)) == 1:
        return "gibberish_repeat"
    # Every token is a pure filler word ("uh um okay yeah")
    if all(tok in _EN_FILLER_TOKENS for tok in tokens):
        return "filler"
    # Elongated single-char or vowel-less nonsense ("zzzzz", "brrrrr", "xkcdq", "asdfghj")
    if len(tokens) <= 2 and all(
        (len(tok) >= 4 and len(set(tok)) <= 2)
        or (len(tok) >= 4 and tok.isalpha() and not any(ch in _GIBBERISH_VOWELS for ch in tok))
        for tok in tokens
    ):
        return "gibberish_nonsense"
    return None


def _mentions_scene_object(text: str, scene_names: Sequence[str]) -> bool:
    if not scene_names:
        return False
    lowered = text.lower()
    for name in scene_names:
        if not name or len(name) < 3:
            continue
        clean = name.lower()
        spaced = re.sub(r"[_\-]+", " ", clean).strip()
        if len(clean) >= 3 and re.search(rf"\b{re.escape(clean)}\b", lowered):
            return True
        if spaced != clean and len(spaced) >= 3 and re.search(rf"\b{re.escape(spaced)}\b", lowered):
            return True
    return False


_CHATTER_CLAUSE_SPLIT_RE = re.compile(r"[,;，。！？!?]+")


def _matches_chatter(text: str) -> bool:
    """True when the whole utterance (or every clause of a compound utterance) is known chatter."""
    if any(pat.match(text) for pat in _CHATTER_PATTERNS):
        return True
    parts = [p.strip() for p in _CHATTER_CLAUSE_SPLIT_RE.split(text) if p.strip()]
    return len(parts) >= 2 and all(any(pat.match(p) for pat in _CHATTER_PATTERNS) for p in parts)


def classify_utterance(
    text: str,
    *,
    scene_names: Sequence[str] = (),
    hands_free: bool = True,
    semantic_backend: SemanticClassifier | None = None,
    laya_verdict: LayaVerdict | None = None,
    deterministic_only: bool = False,
) -> RouteDecision:
    """Tier-0 gatekeeper: reject hallucinations, gibberish, and non-command chatter.

    Deterministic rules (hallucinations, gibberish, and explicit hardware/experiment chatter)
    run first in <1 ms. When `laya_verdict` (from Laya Multilingual / Jev System 1) is supplied,
    its calibrated probabilities catch open-ended non-3D conversation while explicit 3D domain
    signals protect real commands from false drops.

    Returns:
      - RouteDecision(tier="ignore", ...) when the utterance is definitely NOT a 3D command.
      - RouteDecision(tier="llm", reason="...", ...) when it should continue to gaze + Tier-1/Tier-2.
    """
    stripped = (text or "").strip()
    if not stripped:
        return RouteDecision("ignore", "empty", 1.0)
    # Never swallow meta commands ("undo", "redo", "stop") or choice numbers ("2", "第二个").
    if meta_command(stripped) is not None or choice_number(stripped) is not None:
        return RouteDecision("llm", "meta_or_choice", 1.0)

    if is_ambient_noise(stripped):
        return RouteDecision("ignore", "ambient_noise", 0.99)

    gibberish = _is_gibberish(stripped)
    if gibberish is not None:
        return RouteDecision("ignore", gibberish, 0.98)

    if _matches_chatter(stripped):
        return RouteDecision("ignore", "chatter_pattern", 0.96)

    has_domain = bool(_EN_DOMAIN_SIGNAL.search(stripped) or _ZH_DOMAIN_SIGNAL.search(stripped)) or _mentions_scene_object(
        stripped, scene_names
    )
    if has_domain:
        return RouteDecision("llm", "domain_signal", 1.0)
    if deterministic_only:
        return RouteDecision("llm", "pass_precheck", 0.5)

    # Primary neural System 1 path: trust Laya's calibrated probabilities for open-ended side-talk,
    # while never letting a low `is_command` score silently drop an utterance with explicit 3D terms.
    if laya_verdict is not None:
        ignore_prob = float(laya_verdict.probabilities.get("ignore", max(0.0, 1.0 - laya_verdict.is_command)))
        if hands_free and laya_verdict.intent == "ignore" and laya_verdict.is_command <= 0.10 and ignore_prob >= 0.90:
            return RouteDecision("ignore", "laya_ignore", round(ignore_prob, 4))
        return RouteDecision("llm", f"laya:{laya_verdict.intent}", round(laya_verdict.intent_confidence, 4))

    # In push-to-talk mode, only drop explicit hallucinations/gibberish/chatter patterns above.
    if not hands_free:
        return RouteDecision("llm", "ptt_pass", 0.7)

    # Hands-free semantic prototype check for open-ended non-3D conversational side-talk.
    classifier = semantic_backend or _DEFAULT_CLASSIFIER
    scores = classifier.score(stripped)
    ignore_s = scores.get("ignore", 0.0)
    cmd_s = max(scores.get("simple_edit", 0.0), scores.get("complex_edit", 0.0))
    if ignore_s >= 0.28 and (ignore_s - cmd_s) >= 0.10:
        return RouteDecision("ignore", "chatter_semantic", min(0.95, ignore_s))

    # Conversational question with zero domain signal ("what time is it?", "are you ready?", "今天吃什么")
    if (stripped.endswith("?") or stripped.endswith("？") or re.match(r"^(?:who|when|where|why|how|are you|do you|did you|have you)\b", stripped, re.I)):
        if not any(re.search(rf"\b{w}\b", stripped, re.I) for w in POINTING_WORDS):
            return RouteDecision("ignore", "offtopic_question", 0.85)

    return RouteDecision("llm", "pass", 0.6)


# --- Tier 1: Direct Unity 1-shot tool planner (EN + 中文) ------------------------------------

# Ordered longest-first at lookup time so "deep green" beats "green", "warm beige" beats "beige".
_COLORS_EN: dict[str, str] = {
    "deep green": "#1B5E20",
    "dark green": "#1B5E20",
    "forest green": "#1E5631",
    "emerald green": "#2E7D32",
    "olive green": "#556B2F",
    "light green": "#81C784",
    "lime green": "#8BC34A",
    "mint green": "#98FF98",
    "warm beige": "#E8DCC8",
    "light beige": "#EFE6D5",
    "soft beige": "#E6D8C3",
    "dark beige": "#C2B280",
    "off white": "#F5F2EB",
    "warm white": "#FAF6EE",
    "dark red": "#8B0000",
    "deep red": "#8B0000",
    "bright red": "#E53935",
    "light red": "#EF5350",
    "dark blue": "#153E75",
    "deep blue": "#153E75",
    "navy blue": "#1B2A4A",
    "royal blue": "#2E5BFF",
    "sky blue": "#64B5F6",
    "light blue": "#81D4FA",
    "baby blue": "#89CFF0",
    "dark yellow": "#C99700",
    "bright yellow": "#FFD600",
    "light yellow": "#FFF176",
    "warm yellow": "#F4C430",
    "golden yellow": "#E6B800",
    "dark gray": "#4A4A4A",
    "dark grey": "#4A4A4A",
    "light gray": "#BDBDBD",
    "light grey": "#BDBDBD",
    "dark brown": "#4E342E",
    "light brown": "#A1887F",
    "dark purple": "#4A148C",
    "light purple": "#BA68C8",
    "hot pink": "#EC407A",
    "light pink": "#F8BBD0",
    "dark orange": "#E65100",
    "red": "#D32F2F",
    "crimson": "#B71C1C",
    "maroon": "#800000",
    "burgundy": "#7B1E2B",
    "coral": "#FF6F61",
    "orange": "#F57C00",
    "amber": "#FFB300",
    "gold": "#D4AF37",
    "golden": "#D4AF37",
    "yellow": "#FBC02D",
    "green": "#2E7D32",
    "emerald": "#2E7D32",
    "olive": "#6B8E23",
    "lime": "#7CB342",
    "teal": "#00897B",
    "cyan": "#00ACC1",
    "turquoise": "#26C6DA",
    "blue": "#1976D2",
    "navy": "#1B2A4A",
    "indigo": "#3949AB",
    "purple": "#7B1FA2",
    "violet": "#8E24AA",
    "lavender": "#B39DDB",
    "magenta": "#C2185B",
    "pink": "#E91E63",
    "white": "#F5F5F5",
    "ivory": "#FFFFF0",
    "cream": "#F5EEDC",
    "beige": "#E5D7BE",
    "tan": "#D2B48C",
    "sand": "#DCCBB1",
    "brown": "#6D4C41",
    "chocolate": "#4E342E",
    "black": "#212121",
    "charcoal": "#333333",
    "gray": "#808080",
    "grey": "#808080",
    "silver": "#C0C0C0",
}

_COLORS_ZH: dict[str, str] = {
    "深绿色": "#1B5E20", "深绿": "#1B5E20", "墨绿色": "#1B4D3E", "墨绿": "#1B4D3E",
    "森林绿": "#1E5631", "浅绿色": "#81C784", "浅绿": "#81C784", "草绿色": "#689F38",
    "暖米色": "#E8DCC8", "浅米色": "#EFE6D5", "米白色": "#F3ECE0", "米白": "#F3ECE0",
    "米黄色": "#E8DCC8", "米黄": "#E8DCC8", "米色": "#E5D7BE", "奶白色": "#F5EEDC", "奶油色": "#F5EEDC",
    "深红色": "#8B0000", "深红": "#8B0000", "暗红色": "#8B0000", "酒红色": "#7B1E2B", "大红色": "#D32F2F",
    "深蓝色": "#153E75", "深蓝": "#153E75", "藏蓝色": "#1B2A4A", "海蓝色": "#1565C0",
    "天蓝色": "#64B5F6", "浅蓝色": "#81D4FA", "浅蓝": "#81D4FA", "湖蓝色": "#00ACC1",
    "明黄色": "#FFD600", "浅黄色": "#FFF176", "暖黄色": "#F4C430", "金黄色": "#E6B800", "土黄色": "#C9A227",
    "深灰色": "#4A4A4A", "深灰": "#4A4A4A", "浅灰色": "#BDBDBD", "浅灰": "#BDBDBD",
    "深棕色": "#4E342E", "浅棕色": "#A1887F", "咖啡色": "#6D4C41", "卡其色": "#C2B280",
    "深紫色": "#4A148C", "浅紫色": "#BA68C8", "粉红色": "#E91E63", "浅粉色": "#F8BBD0",
    "橘黄色": "#F57C00", "橘红色": "#E64A19", "橙红色": "#E64A19", "青绿色": "#00897B",
    "红色": "#D32F2F", "红": "#D32F2F", "紅色": "#D32F2F", "紅": "#D32F2F",
    "蓝色": "#1976D2", "蓝": "#1976D2", "藍色": "#1976D2", "藍": "#1976D2",
    "绿色": "#2E7D32", "绿": "#2E7D32", "綠色": "#2E7D32", "綠": "#2E7D32",
    "黄色": "#FBC02D", "黄": "#FBC02D", "黃色": "#FBC02D", "黃": "#FBC02D",
    "白色": "#F5F5F5", "白": "#F5F5F5",
    "黑色": "#212121", "黑": "#212121",
    "灰色": "#808080", "灰": "#808080",
    "棕色": "#6D4C41", "棕": "#6D4C41", "褐色": "#5D4037",
    "橙色": "#F57C00", "橙": "#F57C00", "橘色": "#F57C00",
    "紫色": "#7B1FA2", "紫": "#7B1FA2",
    "粉色": "#E91E63", "粉": "#E91E63",
    "青色": "#00ACC1", "青": "#00ACC1",
    "金色": "#D4AF37", "金": "#D4AF37",
    "银色": "#C0C0C0", "银": "#C0C0C0", "銀色": "#C0C0C0",
}

_COLOR_EN_PATTERN = "|".join(re.escape(k) for k in sorted(_COLORS_EN, key=len, reverse=True))
_COLOR_ZH_PATTERN = "|".join(re.escape(k) for k in sorted(_COLORS_ZH, key=len, reverse=True))

# Things that ALWAYS require the full Editor LLM (creation, multi-object layout, materials/lighting/scripts).
_COMPLEX_EN_RE = re.compile(
    r"\b(?:create|add|build|spawn|generate|make\s+(?:me\s+)?(?:a|an|some|new|two|three|four|five)\b"
    r"|put\s+(?:a|an|new)\s+\w+|place\s+(?:a|an|new)\s+\w+"
    r"|flank|flanking|facing|face\s+the|between|beside|next\s+to|behind|in\s+front\s+of|on\s+top\s+of|underneath|around\s+(?:the|this|that|it|a|an)\b"
    r"|align|arrange|layout|organize|symmetry|symmetrical|evenly|spread|scatter|stack|line\s+up"
    r"|match|same\s+(?:color|colour|size|height|as)|both|all\s+the|all\s+\w+s|every|each"
    r"|chairs|vases|cushions|tables|lamps|objects|cubes|spheres"
    r"|script|c#|csharp|shader|texture|metallic|roughness|glossy|matte|wood(?:en)?|glass|marble|fabric|leather|ceramic|plastic"
    r"|looks?\s+like|like\s+a\b|brushed|polished|antique|vintage|rusty|shiny|transparent|translucent|frosted|reflective|finish|styled?"
    r"|lighting|shadow|sun|skybox|ambient|emission|glow|bloom|physics|gravity|rigidbody|collider|animate|animation|continuously"
    r"|train|training|ml-?agents|play\s+mode|save\s+scene|export|import|package"
    r"|instead|except|unless|don['’]?t|not|never|without|rename|call\s+it|but|or|if|until"
    r"|what\s+is|how\s+many|describe|tell\s+me|list\s+all)\b",
    re.IGNORECASE,
)

_COMPLEX_ZH_RE = re.compile(
    r"(?:创建|新建|生成|添加|放一个|加一个|做一个|建一个|摆一个|造一个"
    r"|面向|朝向|对着|正对|两边|两侧|旁边|后面|前面|上面|下面|之间|对齐|排列|整齐|摆放|布局|对称|均匀"
    r"|所有|全部|两个|两把|三个|几个|每一|一起|都变成|都改成|全都"
    r"|脚本|(?:材质|材質)(?!(?:颜色|色彩)?(?:变成|变为|改成|改为|换成|涂成|染成|弄成|调成|设为))|纹理|贴图|金属|粗糙|光泽|哑光|木头|木质|玻璃|大理石|陶瓷|布料|皮革|看起来像|做旧|复古|拉丝|抛光|透明|反光|风格|灯光|光照|阴影|天空盒|发光|物理|重力|碰撞|动画|一直转"
    r"|训练|播放模式|保存场景|重命名|不要|别|不想|除了|除非|如果|有多少|是什么|这些|那些|它们|這些|它們)"
)

# English & Chinese number parsing helpers.
_EN_NUM_WORDS: dict[str, float] = {
    "zero": 0.0, "half": 0.5, "quarter": 0.25,
    "one": 1.0, "a": 1.0, "an": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0,
    "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
    "fifteen": 15.0, "twenty": 20.0, "thirty": 30.0, "forty": 40.0, "forty-five": 45.0,
    "forty five": 45.0, "fifty": 50.0, "sixty": 60.0, "ninety": 90.0,
    "hundred": 100.0, "one hundred": 100.0, "one eighty": 180.0, "one hundred eighty": 180.0,
    "one hundred and eighty": 180.0, "three sixty": 360.0, "three hundred sixty": 360.0,
    "twice": 2.0, "double": 2.0, "triple": 3.0, "quadruple": 4.0,
}

_ZH_DIGITS: dict[str, int] = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}


def _parse_number(token: str) -> float | None:
    if not token:
        return None
    raw = token.strip().lower()
    if raw in _EN_NUM_WORDS:
        return _EN_NUM_WORDS[raw]
    if raw in ("半", "一半"):
        return 0.5
    try:
        val = float(raw)
        return val if math.isfinite(val) else None
    except ValueError:
        pass
    # Chinese numerals (e.g. "九十", "四十五", "一百八十", "一点五", "两", "一点二五")
    if "点" in raw or "點" in raw:
        parts = re.split(r"[点點]", raw, maxsplit=1)
        whole = _parse_zh_int(parts[0]) if parts[0] else 0
        if whole is None or not parts[1]:
            return None
        frac_digits = []
        for ch in parts[1]:
            if ch in _ZH_DIGITS:
                frac_digits.append(str(_ZH_DIGITS[ch]))
            elif ch.isdigit():
                frac_digits.append(ch)
            else:
                return None
        return float(f"{whole}.{''.join(frac_digits)}")
    zh_int = _parse_zh_int(raw)
    return float(zh_int) if zh_int is not None else None


def _parse_zh_int(text: str) -> int | None:
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text in _ZH_DIGITS:
        return _ZH_DIGITS[text]
    total = 0
    current = 0
    saw = False
    for ch in text:
        if ch in _ZH_DIGITS:
            current = _ZH_DIGITS[ch]
            saw = True
        elif ch == "十":
            total += (current if saw else 1) * 10
            current = 0
            saw = False
        elif ch == "百":
            total += (current if saw else 1) * 100
            current = 0
            saw = False
        else:
            return None
    return total + current


# Object / target alias hints for Chinese→English scene object matching.
_ZH_OBJECT_ALIASES: dict[str, tuple[str, ...]] = {
    "花瓶": ("vase",),
    "沙发": ("sofa", "couch"),
    "坐垫": ("cushion", "seat", "pillow"),
    "靠垫": ("cushion", "pillow"),
    "椅子": ("chair",),
    "咖啡桌": ("coffeetable",),
    "茶几": ("coffeetable",),
    "书桌": ("desk",),
    "桌子": ("table", "desk"),
    "台灯": ("lamp",),
    "碗": ("bowl",),
    "地毯": ("rug", "carpet"),
    "立方体": ("cube",),
    "方块": ("cube",),
    "球": ("sphere",),
}
_POSITION_MODIFIERS: dict[str, tuple[str, ...]] = {
    "left": ("left",),
    "right": ("right",),
    "middle": ("middle", "center", "centre", "mid"),
    "center": ("middle", "center", "centre", "mid"),
    "front": ("front",),
    "back": ("back", "rear"),
    "左": ("left",),
    "左边": ("left",),
    "左侧": ("left",),
    "右": ("right",),
    "右边": ("right",),
    "右侧": ("right",),
    "中间": ("middle", "center", "centre", "mid"),
    "正中": ("middle", "center", "centre", "mid"),
}
_WHOLE_OBJECT_RE = re.compile(r"\b(?:whole|entire)\b|整个|整個|全部", re.IGNORECASE)
_PART_WORDS_RE = re.compile(r"\b(?:cushion|pillow|seat|leg|arm|backrest|lid|handle|shade|base|top|part|piece|trim)\b|坐垫|靠垫|扶手|腿|盖子|把手|灯罩|底座|部分", re.IGNORECASE)
_EN_DEMONSTRATIVE_OBJ_RE = re.compile(r"\b(?:this|that|it)\b", re.IGNORECASE)
_EN_DEMONSTRATIVE_PLACE_RE = re.compile(r"\b(?:here|there)\b", re.IGNORECASE)
_ZH_DEMONSTRATIVE_OBJ_RE = re.compile("|".join(re.escape(w) for w in sorted(ZH_OBJECT_WORDS, key=len, reverse=True)))
_ZH_DEMONSTRATIVE_PLACE_RE = re.compile("|".join(re.escape(w) for w in sorted(ZH_PLACE_WORDS, key=len, reverse=True)))


def _match_unique_scene_name(phrase: str, scene_names: Sequence[str]) -> str | None:
    """Match a spoken object phrase against `scene_names`, returning a name ONLY when unambiguous (unique)."""
    if not phrase or not scene_names:
        return None
    clean = phrase.strip().lower()
    clean = re.sub(r"^(?:the|a|an|this|that)\s+", "", clean).strip()
    clean = re.sub(r"\bseat\s+cushion\b", "cushion", clean)
    clean = re.sub(r"^(?:这|那|這)[个個把张張只隻盏盞件座]?|^(?:把|将)", "", clean).strip()
    clean = re.sub(r"(?:的)?(?:颜色|色彩|大小|尺寸|高度|位置)$", "", clean).strip()
    if not clean or clean in ("one", "thing", "object", "it", "this", "that", "物体", "东西", "它"):
        return None

    # 1. Exact case-insensitive / normalized name match
    norm_phrase = re.sub(r"[\s_\-]+", "", clean)
    exact = [n for n in scene_names if re.sub(r"[\s_\-]+", "", n.lower()) == norm_phrase]
    if len(exact) == 1:
        return exact[0]

    # 2. Tokenized match (supporting Chinese object nouns & left/right/middle qualifiers)
    required_groups: list[tuple[str, ...]] = []
    if _CJK_RE.search(clean):
        for zh_mod in sorted(_POSITION_MODIFIERS, key=len, reverse=True):
            if clean.startswith(zh_mod):
                required_groups.append(_POSITION_MODIFIERS[zh_mod])
                clean = clean[len(zh_mod):].removeprefix("的")
                break
        if clean not in _ZH_OBJECT_ALIASES:
            return None
        required_groups.append(_ZH_OBJECT_ALIASES[clean])
    else:
        if not re.fullmatch(r"[a-z0-9 _-]+", clean):
            return None
        words = re.findall(r"[a-z0-9]+", clean)
        for w in words:
            if w in _POSITION_MODIFIERS:
                required_groups.append(_POSITION_MODIFIERS[w])
            else:
                required_groups.append((w,))

    if not required_groups:
        return None

    matches = []
    for name in scene_names:
        name_tokens = set(re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower()))
        name_flat = re.sub(r"[\s_\-]+", "", name.lower())
        ok = True
        for group in required_groups:
            if not any(alias in name_tokens or alias == name_flat for alias in group):
                ok = False
                break
        if ok:
            matches.append(name)
    return matches[0] if len(matches) == 1 else None


_GENERIC_MESH_NAME_RE = re.compile(r"^(?:default|mesh|model|body|geo|geometry|group\d*|object_?\d*)$", re.IGNORECASE)


def _clear_hit(target: dict) -> bool:
    """A direct edit needs a clear winner, including when most rays miss."""
    candidates = target.get("candidates") or []
    if not candidates or not isinstance(candidates[0].get("uid"), int):
        return False
    score = candidates[0].get("score", 0.0)
    return score >= CONFIDENT_SCORE and all(score - c.get("score", 0.0) >= CONFIDENT_GAP for c in candidates[1:])


def _extract_gaze_target(
    focus: dict | None,
    *,
    gaze_mode: str,
    action_kind: str,
    heard: str,
    scene_names: Sequence[str] = (),
) -> tuple[int | None, str, str, bool, str | None]:
    """Return (uid, name, query_name, use_whole_object, escalation_reason) from gaze or active selection.

    `escalation_reason` is non-None if Tier 1 must hand off to Tier 2 LLM (e.g. multiple targets or multi-submesh).
    """
    focus = focus or {}
    gaze = focus.get("gaze") if gaze_mode == "on" else None
    targets = (gaze or {}).get("targets") or []
    if any(not _clear_hit(t) for t in targets):
        return None, "", "", False, "ambiguous_gaze"
    if len(targets) > 1:
        unique_uids = {
            t["candidates"][0].get("uid")
            for t in targets
            if t.get("candidates")
        }
        if len(unique_uids) != 1:
            return None, "", "", False, "multi_gaze_target"
    if len(targets) >= 1:
        target = targets[0]
        cands = target.get("candidates") or []
        if not cands:
            return None, "", "", False, "no_candidate"
        top = cands[0]
        uid = top.get("uid")
        name = str(top.get("name") or "")
        piece = target.get("piece") or {}
        # Multi-submesh color edits need targeted sharedMaterials[submesh] in C# (Tier 2 LLM).
        if action_kind == "set_color" and isinstance(piece.get("submeshes"), int) and piece["submeshes"] > 1:
            return None, "", "", False, "multi_submesh_color"
        whole = False
        obj_uid = piece.get("object_uid")
        obj_name = str(piece.get("object") or "")
        path = str(piece.get("path") or "")
        segments = [seg for seg in path.split("/") if seg]
        if isinstance(obj_uid, int) and obj_uid != uid:
            wants_whole = bool(_WHOLE_OBJECT_RE.search(heard))
            wants_part = bool(_PART_WORDS_RE.search(heard))
            if action_kind in ("rotate", "scale", "move_rel", "move_to_point", "delete_object", "duplicate_object"):
                if not wants_part:
                    is_container_root = bool(SCENE_CONTAINER_RE.match(obj_name)) or len(segments) > 2
                    if is_container_root:
                        # Never promote to a top-level scene/room container like "Rooms" (which would
                        # rotate/scale/delete the whole room!). Instead, if the hit leaf is a generic
                        # child mesh (e.g. "Rooms/T1_Vases/Vase_Middle/default"), target its immediate
                        # semantic parent ("Vase_Middle") when unique in the scene.
                        if len(segments) >= 2:
                            parent_seg, leaf_seg = segments[-2], segments[-1]
                            leaf_is_generic = bool(_GENERIC_MESH_NAME_RE.match(leaf_seg))
                            if (leaf_is_generic or wants_whole) and not SCENE_CONTAINER_RE.match(parent_seg):
                                exact_parents = [n for n in scene_names if n.lower() == parent_seg.lower()]
                                if len(exact_parents) == 1:
                                    return None, exact_parents[0], exact_parents[0], True, None
                                return None, "", "", True, "nested_prefab_target"
                        if wants_whole or _GENERIC_MESH_NAME_RE.fullmatch(name.split(" (in ")[0]):
                            return None, "", "", True, "nested_prefab_target"
                    else:
                        if wants_whole or _GENERIC_MESH_NAME_RE.fullmatch(name.split(" (in ")[0]):
                            uid = obj_uid
                            name = obj_name or name
                            whole = True
            elif action_kind == "set_color" and wants_whole:
                # Whole-object color on a multi-part prefab needs recursive child renderers → Tier 2 LLM!
                return None, "", "", True, "whole_prefab_color"
        return (int(uid) if isinstance(uid, int) else None), name, "", whole, None

    # No gaze target: use active selection only when exactly 1 object is selected.
    selected_ids = focus.get("selected_ids") or []
    selected_names = focus.get("selected") or []
    if len(selected_ids) == 1 and isinstance(selected_ids[0], int):
        name = str(selected_names[0]) if selected_names else ""
        return selected_ids[0], name, "", False, None
    return None, "", "", False, None


def _extract_gaze_point(focus: dict | None, *, gaze_mode: str) -> tuple[list[float] | None, str]:
    """Return (point, surface_name) when gaze resolved a 3D placement/destination point."""
    if gaze_mode != "on":
        return None, ""
    gaze = (focus or {}).get("gaze") or {}
    for miss in gaze.get("misses") or []:
        pt = miss.get("point")
        if isinstance(pt, (list, tuple)) and len(pt) == 3 and all(isinstance(v, (int, float)) for v in pt):
            return [round(float(v), 4) for v in pt], str(miss.get("on") or miss.get("plane") or "")
    # For walking ("walk there"), a looked-at object's hit point is also a valid destination.
    for target in gaze.get("targets") or []:
        cands = target.get("candidates") or []
        if cands:
            pt = cands[0].get("point")
            if isinstance(pt, (list, tuple)) and len(pt) == 3 and all(isinstance(v, (int, float)) for v in pt):
                return [round(float(v), 4) for v in pt], str(cands[0].get("name") or "")
    return None, ""


def _clean_lead_trail(text: str) -> str:
    s = (text or "").strip(" .!?。！？,，")
    s = re.sub(
        r"^(?:(?:please|can you|could you|would you|will you|let['’]?s|i want to|i'd like to|just|now|hey|ok|okay|uh+|um+|so)[,\s]+)+",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"^(?:请|請|帮我|幫我|麻烦|麻煩|我想|我要|给我|給我|现在|現在|先|可以|能不能|能否)+", "", s)
    s = re.sub(r"(?:[,\s]+(?:please|thanks|thank you|for me|now|right now))+$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:一下|吧|呀|啊|哦|呢|好吗|可以吗|吗|嗎)+$", "", s)
    return s.strip(" .!?。！？,，")


def practice_request(heard: str) -> str:
    """Normalize conversational navigation in W0 only. Always match the whole request."""
    s = re.sub(r"[\s,，、…]+", " ", heard.casefold().replace("’", "'")).strip()
    s = re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", s)
    s = re.sub(r"^(?:(?:would|do) you mind |请你|請你|麻烦你|麻煩你)", "", s)
    s = _clean_lead_trail(s)
    s = re.sub(
        r"^(?:(?:can we|could we|can i|could i|i would like to|"
        r"i want you to|i'd like you to|let me|help me|go ahead and|kindly|please|just) +)+", "", s,
    )
    s = re.sub(r"^(?:你能不能|你可以|你能|能帮我|能幫我)+", "", s)
    s = _clean_lead_trail(s)
    s = re.sub(r"^(walking|going|moving|turning|taking|stepping)\b",
               lambda m: {"walking": "walk", "going": "go", "moving": "move",
                          "turning": "turn", "taking": "take", "stepping": "step"}[m[0]], s)
    s = re.sub(r"^(?:take|bring|walk) me (forward|back|left|right)", r"move me \1", s)
    s = re.sub(r"^(?:walk|go|move|step) (?:straight |directly )?(forward|backward)s? a bit$", r"walk \1 a little", s)
    s = re.sub(r"^(?:go|walk|move) straight forwards?$", "walk forward", s)
    count = r"(?P<count>a|one|two|three|four|five|[1-5]) (?:small )?steps?"
    direction = r"(?P<direction>forwards?|back(?:wards?)?|left|right)"
    steps = re.fullmatch(rf"(?:take|walk|move|go) {count} (?:to (?:the )?)?{direction}", s)
    if not steps:
        steps = re.fullmatch(rf"(?:walk|move|go) {direction} (?:by )?{count}", s)
    if steps:
        amount = "one" if steps["count"] == "a" else steps["count"]
        return f"walk {steps['direction']} {amount} meters"
    if re.fullmatch(
        r"(?:go|walk|move(?: me)?|take me|bring me|head) (?:over )?(?:(?:to|towards?) )?"
        r"(?:here|there|right there|where i'm looking|where i am looking)|"
        r"(?:走到|去|去到|走去|移到|走)(?:这里|那里|这边|那边|这儿|那儿|过去|過去|這裡|那裡)", s,
    ):
        return "walk there"
    return s


# --- single-clause parsers -------------------------------------------------------------------

def _parse_walk(clause: str, focus: dict | None, scene_names: Sequence[str], gaze_mode: str) -> RouteDecision | None:
    s = _clean_lead_trail(clause)
    if not s:
        return None
    low = s.lower()

    # 1. Turn in place (English & Chinese)
    en_turn = re.fullmatch(
        r"(?:turn|look|rotate\s+(?:my\s+view|camera|myself))\s+"
        r"(?:(?:to\s+(?:the\s+)?)?(?P<dir>around|back|left|right))"
        r"(?:\s+(?:by\s+)?(?P<deg>\d+(?:\.\d+)?|ninety|forty[- ]five|thirty|sixty|one\s+eighty)(?:\s*(?:degrees?|deg|°))?)?"
        r"(?:\s+a\s+(?:little\s+bit|little|bit))?",
        low,
    )
    if en_turn:
        d = en_turn.group("dir")
        if d in ("around", "back"):
            if en_turn.group("deg"):
                return None
            deg = 180.0
        else:
            mag = _parse_number(en_turn.group("deg")) if en_turn.group("deg") else (45.0 if ("little" in low or "bit" in low) else 90.0)
            if mag is None:
                return None
            deg = -abs(mag) if d == "left" else abs(mag)
        if not (5.0 <= abs(deg) <= 360.0):
            return None
        step = ToolStep("walk_to", {"turn_degrees": deg}, f"Turn {d} {abs(deg):.0f}°", mutates=False)
        return RouteDecision("direct", "direct:walk_turn", 0.97, f"Turn {d}", (step,))

    zh_turn = re.fullmatch(
        r"(?:转身|轉身|回头|回頭|向后转|向後轉|往后转|往後轉|(?:向|往)?(?P<dir>左|右)(?:边|邊|侧|側)?转(?:(?P<deg>[零〇一二两兩三四五六七八九十百\d]+(?:\.\d+)?)[度°]?)?)",
        s,
    )
    if zh_turn:
        d = zh_turn.group("dir")
        if not d:
            deg = 180.0
            label = "Turn around"
        else:
            mag = _parse_number(zh_turn.group("deg")) if zh_turn.group("deg") else 90.0
            if mag is None or not 5.0 <= mag <= 360.0:
                return None
            deg = -abs(mag) if d == "左" else abs(mag)
            label = "Turn left" if d == "左" else "Turn right"
        step = ToolStep("walk_to", {"turn_degrees": deg}, label, mutates=False)
        return RouteDecision("direct", "direct:walk_turn", 0.97, label, (step,))

    # 2. Relative directional walk (English & Chinese)
    en_dir = re.fullmatch(
        r"(?:walk|go|move(?:\s+me)?|step|head|come)\s+(?:a\s+(?:little\s+bit|little|bit)\s+)?"
        r"(?:to\s+(?:the\s+)?)?"
        r"(?P<dir>straight(?:\s+ahead)?|forward|forwards|ahead|closer|back|backward|backwards|away|left|right|up|down)"
        r"(?:\s+(?:by\s+)?(?P<amt>\d+(?:\.\d+)?|half|one|two|three|four|five|a\s+little\s+bit|a\s+little|a\s+bit|one\s+step))?"
        r"(?:\s*(?P<unit>meters?|metres?|m|cm|steps?))?"
        r"(?:\s+a\s+(?:little\s+bit|little|bit))?",
        re.sub(r"^back up\b", "step back", low),
    )
    if en_dir and not _EN_DEMONSTRATIVE_OBJ_RE.search(low):
        raw_dir = re.sub(r"\s+", " ", en_dir.group("dir").strip())
        dir_map = {
            "straight": "forward", "straight ahead": "forward",
            "forward": "forward", "forwards": "forward", "ahead": "forward", "closer": "forward",
            "back": "back", "backward": "back", "backwards": "back", "away": "back",
            "left": "left", "right": "right", "up": "up", "down": "down",
        }
        direction = dir_map[raw_dir]
        amt_raw = (en_dir.group("amt") or "").strip()
        unit = (en_dir.group("unit") or "").strip()
        if unit.startswith("step") and amt_raw and amt_raw not in ("one", "1"):
            return None
        if "little" in low or "bit" in low or "step" in amt_raw or unit.startswith("step"):
            dist = 1.0
        elif amt_raw:
            val = _parse_number(amt_raw)
            if val is None or val <= 0:
                return None
            dist = val / 100.0 if unit == "cm" else val
        else:
            dist = 1.2 if raw_dir == "closer" else 2.0
        dist = max(0.2, min(20.0, dist))
        step = ToolStep("walk_to", {"direction": direction, "distance": round(dist, 2)}, f"Walk {direction} {dist:.1f}m", mutates=False)
        return RouteDecision("direct", "direct:walk_dir", 0.96, f"Walk {direction}", (step,))

    zh_dir = re.fullmatch(
        r"(?:(?:往|向)?(?P<dir>前|后|後|左|右|上|下)(?:边|邊|侧|側|面)?(?:走|移|移动|退|步)|(?P<back>后退|後退|退后|退後)|(?P<close>走近|靠近|往前靠))"
        r"(?:(?P<amt>[零〇一二两兩三四五六七八九十百\d]+(?:\.\d+)?|一点|一點|一点点|一步)(?P<unit>米|公尺|厘米|公分|步)?)?",
        s,
    )
    if zh_dir:
        d = zh_dir.group("dir")
        if zh_dir.group("back"):
            direction = "back"
        elif zh_dir.group("close"):
            direction = "forward"
        else:
            direction = {"前": "forward", "后": "back", "後": "back", "左": "left", "右": "right", "上": "up", "下": "down"}[d]
        amt_raw = (zh_dir.group("amt") or "").strip()
        unit = (zh_dir.group("unit") or "").strip()
        if unit == "步" and amt_raw not in ("一", "1"):
            return None
        if amt_raw in ("一点", "一點", "一点点", "一步") or unit == "步":
            dist = 1.0
        elif amt_raw:
            val = _parse_number(amt_raw)
            if val is None or val <= 0:
                return None
            dist = val / 100.0 if unit in ("厘米", "公分") else val
        else:
            dist = 1.2 if zh_dir.group("close") else 2.0
        dist = max(0.2, min(20.0, dist))
        step = ToolStep("walk_to", {"direction": direction, "distance": round(dist, 2)}, f"Walk {direction} {dist:.1f}m", mutates=False)
        return RouteDecision("direct", "direct:walk_dir", 0.96, f"Walk {direction}", (step,))

    # 3. Walk to gaze point or gaze/named object ("walk there", "go here", "走到那里", "走过去", "walk to the sofa")
    en_walk_to = re.fullmatch(
        r"(?:walk|go|move\s+me|take\s+me|bring\s+me|head|come)(?:\s+(?:over|closer|up))?\s*"
        r"(?:(?:to|toward|towards)\s+)?(?P<dest>here|there|over\s+there|right\s+there|right\s+here|this|that|the\s+[a-z0-9 _-]+)",
        low,
    )
    zh_walk_to = re.fullmatch(
        r"(?:走到|走过去|走過去|走去|走近|去到|过去|過去|移到|去|过来|過來)(?:到)?(?P<dest>这里|这儿|这边|那里|那儿|那边|這個|那個|这个|那个|[\u4e00-\u9fffA-Za-z0-9_ ]{0,16})",
        s,
    )
    dest = ""
    if en_walk_to:
        dest = en_walk_to.group("dest").strip()
    elif zh_walk_to:
        dest = (zh_walk_to.group("dest") or "").strip()
    else:
        return None

    # Gaze destination ("here"/"there"/"那里"/"走过去")
    is_gaze_dest = (
        not dest
        or dest in ("here", "there", "over there", "right there", "right here", "this", "that")
        or bool(_ZH_DEMONSTRATIVE_PLACE_RE.fullmatch(dest))
        or bool(_ZH_DEMONSTRATIVE_OBJ_RE.fullmatch(dest))
    )
    if is_gaze_dest:
        targets = ((focus or {}).get("gaze") or {}).get("targets") or []
        if gaze_mode != "on" or any(not _clear_hit(t) for t in targets):
            return None
        pt, surface = _extract_gaze_point(focus, gaze_mode=gaze_mode)
        if pt is not None:
            step = ToolStep("walk_to", {"position": pt}, f"Walk to {surface or 'point'}", mutates=False)
            return RouteDecision("direct", "direct:walk_gaze", 0.96, "Walk there", (step,))
        uid, name, query, _, esc = _extract_gaze_target(
            focus, gaze_mode=gaze_mode, action_kind="walk_to", heard=clause, scene_names=scene_names
        )
        if not esc and (uid is not None or query):
            step = ToolStep("walk_to", {"target": uid} if uid is not None else {}, f"Walk to {name or 'target'}", mutates=False)
            return RouteDecision(
                "direct", "direct:walk_target", 0.94, f"Walk to {name}" if name else "Walk there",
                (step,), target_uid=uid, target_name=name, target_query=query, needs_target=bool(query),
            )
        return None  # No gaze point/target → let Tier 2 LLM handle gracefully

    # Named object walk ("walk to the coffee table", "走到咖啡桌")
    unique = _match_unique_scene_name(dest, scene_names)
    if unique:
        step = ToolStep("walk_to", {}, f"Walk to {unique}", mutates=False)
        return RouteDecision("direct", "direct:walk_named", 0.92, f"Walk to {unique}", (step,), target_name=unique, target_query=unique, needs_target=True)
    return None


def _parse_color(clause: str) -> tuple[ToolStep, str] | None:
    """Parse a color change clause, returning (ToolStep, raw_target_phrase)."""
    s = _clean_lead_trail(clause)
    if not s:
        return None
    low = s.lower()

    # Check direct hex color first
    hex_match = re.search(r"(#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?)\b", s)
    color_hex: str | None = None
    color_label = ""
    target_phrase = ""

    if hex_match:
        color_hex = hex_match.group(1).upper()
        color_label = color_hex
        # Extract target phrase before the hex color
        m = re.match(
            r"^(?:make|change|set|turn|paint|color|colour|recolor)\s+"
            r"(?:(?:the\s+)?(?:(?:material\s+)?colou?r|material)\s+of\s+)?"
            r"(?P<tgt>.+?)\s*(?:(?:material(?:\s+colou?r)?|colou?r)\s+)?(?:(?:to|into)\s+)?#[0-9a-fA-F]{6,8}$",
            s,
            re.IGNORECASE,
        )
        if m:
            target_phrase = m.group("tgt").strip()
        else:
            zm = re.match(r"^(?:把|将|给)?(?P<tgt>.*?)(?:的)?(?:(?:材质|材質)?(?:颜色|色彩)|材质|材質)?(?:变成|变为|改成|改为|换成|涂成|染成|弄成|调成|设为)\s*#[0-9a-fA-F]{6,8}$", s)
            if zm:
                target_phrase = zm.group("tgt").strip()
            else:
                return None
    else:
        # English color command (including "change [this/the] material [color] to red")
        en = re.fullmatch(
            rf"(?:(?:make|turn|paint|color|colour|recolor)\s+(?P<tgt1>.+?)(?:\s+(?:material(?:\s+colou?r)?|colou?r))?\s+(?:to\s+|into\s+)?(?P<c1>{_COLOR_EN_PATTERN})(?:\s+colou?r)?"
            rf"|(?:change|set)\s+(?:the\s+)?(?:(?:material\s+)?colou?r\s+of\s+|material\s+of\s+)?(?P<tgt2>.+?)(?:\s+(?:material(?:\s+colou?r)?|colou?r))?\s+(?:to|into)\s+(?P<c2>{_COLOR_EN_PATTERN})(?:\s+colou?r)?"
            rf"|add\s+(?P<c3>{_COLOR_EN_PATTERN})\s+colou?r\s+(?:to\s+|on\s+)?(?P<tgt3>.+?))",
            low,
        )
        if en:
            target_phrase = (en.group("tgt1") or en.group("tgt2") or en.group("tgt3") or "").strip()
            color_label = (en.group("c1") or en.group("c2") or en.group("c3") or "").strip()
            color_hex = _COLORS_EN.get(color_label)
        else:
            # Chinese color command: "把这个变成红色", "把材质改成红色", "把中间的花瓶改成深绿色", "改成红色", "这个涂成浅米色"
            zh = re.fullmatch(
                rf"(?:(?:把|将|给)?(?P<tgt>[^变改换涂设并，,]{{0,18}}?)(?:的)?(?:(?:材质|材質)?(?:颜色|色彩)|材质|材質)?(?:变成|变为|改成|改为|换成|涂成|染成|弄成|调成|设为)"
                rf"|(?:改|变|换|涂)成)\s*(?P<c>{_COLOR_ZH_PATTERN})",
                s,
            )
            if zh:
                target_phrase = (zh.group("tgt") or "").strip()
                color_label = zh.group("c").strip()
                color_hex = _COLORS_ZH.get(color_label)

    if not color_hex:
        return None
    # Strip trailing or bare "material" / "color" nouns so "change material to red" / "把材质改成红色"
    # resolves its target from gaze or active selection.
    target_phrase = re.sub(
        r"^(?:the\s+)?(?:material(?:\s+colou?r)?|colou?r)$",
        "",
        target_phrase,
        flags=re.IGNORECASE,
    ).strip()
    target_phrase = re.sub(
        r"\s+(?:material(?:\s+colou?r)?|colou?r)$",
        "",
        target_phrase,
        flags=re.IGNORECASE,
    ).strip()
    target_phrase = re.sub(r"(?:的)?(?:(?:材质|材質)?(?:颜色|色彩)|材质|材質)$", "", target_phrase).strip()
    # Reject accidental match on creation like "make a red cube" (already blocked by complex guard too)
    if re.match(r"^(?:a|an|new)\s+", target_phrase, re.I):
        return None
    step = ToolStep("set_color", {"color": color_hex}, f"Set color to {color_label} ({color_hex})", mutates=True)
    return step, target_phrase


def _parse_rotate(clause: str) -> tuple[ToolStep, str] | None:
    """Parse a relative rotation command on an object."""
    s = _clean_lead_trail(clause)
    if not s:
        return None
    low = s.lower()

    # English: "rotate this 90 degrees", "rotate it to the right", "turn this 45 degrees to the left", "rotate this a little bit"
    num_pat = r"-?\d+(?:\.\d+)?|ninety|forty[- ]five|thirty|sixty|fifteen|twenty|one\s+eighty|one\s+hundred(?:\s+and)?\s+eighty"
    en = re.fullmatch(
        rf"(?:rotate|turn|spin)\s+(?P<tgt>.+?)"
        rf"(?:\s+(?:(?:to\s+(?:the\s+)?)?(?P<dir1>clockwise|counter-?clockwise|anti-?clockwise|left|right|around)))?"
        rf"(?:\s+(?:(?:by|for)\s+)?(?:like\s+|about\s+|around\s+)?(?P<deg>{num_pat})(?:\s*(?:degrees?|deg|°))?)?"
        rf"(?:\s+(?:(?:to\s+(?:the\s+)?)?(?P<dir2>clockwise|counter-?clockwise|anti-?clockwise|left|right)))?"
        rf"(?:\s+(?P<qual>a\s+little\s+bit|a\s+little|a\s+bit|slightly))?"
        rf"(?:\s+(?:on|around|along)\s+(?:the\s+)?(?P<axis>[xyz])(?:\s+axis)?)?",
        low,
    )
    if en:
        target_phrase = en.group("tgt").strip()
        if not target_phrase or target_phrase in ("left", "right", "around", "back", "to the left", "to the right"):
            return None  # That's a camera walk_turn, not object rotate
        direction = (en.group("dir1") or en.group("dir2") or "").strip()
        deg_raw = (en.group("deg") or "").strip()
        qual = (en.group("qual") or "").strip()
        if en.group("dir1") and en.group("dir2"):
            return None
        if direction == "around" and not deg_raw:
            delta = 180.0
        elif deg_raw:
            val = _parse_number(deg_raw)
            if val is None or val == 0 or abs(val) > 360:
                return None
            if direction in ("counterclockwise", "counter-clockwise", "anticlockwise", "anti-clockwise", "left"):
                delta = -abs(val)
            else:
                delta = val
        elif direction in ("left", "right", "clockwise", "counterclockwise", "counter-clockwise"):
            mag = 30.0 if qual else 90.0
            delta = -mag if direction in ("left", "counterclockwise", "counter-clockwise") else mag
        elif qual:
            delta = 30.0
        else:
            return None
        axis = (en.group("axis") or "y").lower()
        vec = [delta, 0.0, 0.0] if axis == "x" else ([0.0, 0.0, delta] if axis == "z" else [0.0, delta, 0.0])
        step = ToolStep("rotate", {"delta": vec}, f"Rotate {delta:+.0f}° on {axis.upper()}", mutates=True)
        return step, target_phrase

    # Chinese: "把这个旋转90度", "把花瓶顺时针转90度", "逆时针旋转45度", "转180度", "帮我把这个转一下"
    zh = re.fullmatch(
        r"(?:(?:把|将)?(?P<tgt>[^旋转向顺逆]{0,16}?))?"
        r"(?:(?P<dir>顺时针|順時針|逆时针|逆時針|向左|向右|往左|往右))?"
        r"(?:旋转|旋轉|转|轉)(?:动|動)?"
        r"(?:(?P<dir2>顺时针|順時針|逆时针|逆時針|向左|向右))?"
        r"(?:(?P<deg>-?\d+(?:\.\d+)?|[零〇一二两兩三四五六七八九十百]+(?:\.\d+)?)[度°]|(?P<half>半圈)|(?P<qual>一点|一點))?",
        s,
    )
    if zh:
        target_phrase = (zh.group("tgt") or "").strip()
        direction = (zh.group("dir") or zh.group("dir2") or "").strip()
        if zh.group("half"):
            val = 180.0
        elif zh.group("deg"):
            val = _parse_number(zh.group("deg") or "")
        elif zh.group("qual") or "一下" in clause or direction:
            val = 30.0 if (zh.group("qual") or "一下" in clause) else 90.0
        else:
            return None
        if val is None or val == 0 or abs(val) > 360:
            return None
        if direction in ("逆时针", "逆時針", "向左", "往左"):
            delta = -abs(val)
        else:
            delta = val
        step = ToolStep("rotate", {"delta": [0.0, delta, 0.0]}, f"Rotate {delta:+.0f}°", mutates=True)
        return step, target_phrase

    return None


def _parse_scale(clause: str) -> tuple[ToolStep, str] | None:
    """Parse uniform or single-axis scale commands (EN + 中文)."""
    s = _clean_lead_trail(clause)
    if not s:
        return None
    low = s.lower()

    # English explicit multiplier: "make this 1.5x taller", "make it twice as tall", "scale this 2x", "make this half the size"
    en_size_of = re.fullmatch(
        r"(?P<fac>double|triple|halve|half)\s+(?:the\s+)?(?:(?P<dim>size|height|width|scale)\s+of\s+)?(?P<tgt>.+)",
        low,
    )
    if en_size_of:
        fac_word = en_size_of.group("fac")
        val = 0.5 if fac_word in ("halve", "half") else (3.0 if fac_word == "triple" else 2.0)
        dim = en_size_of.group("dim") or "size"
        mult = [1.0, val, 1.0] if dim == "height" else ([val, 1.0, 1.0] if dim == "width" else [val, val, val])
        return ToolStep("scale", {"multiplier": mult}, f"Scale {dim} {val:.2g}x", mutates=True), en_size_of.group("tgt").strip()

    # English direct verb scale: "scale it up", "scale this down", "shrink this", "enlarge this"
    en_verb_scale = re.fullmatch(
        r"(?:(?P<verb>shrink|enlarge|grow)\s+(?P<tgt1>.+?)(?:\s+(?P<mod1>a\s+little\s+bit|a\s+bit|a\s+little|slightly|much|a\s+lot))?"
        r"|(?:scale|size)\s+(?P<tgt2>.+?)\s+(?P<dir>up|down)(?:\s+(?P<mod2>a\s+little\s+bit|a\s+bit|a\s+little|slightly|much|a\s+lot))?)",
        low,
    )
    if en_verb_scale:
        verb = (en_verb_scale.group("verb") or en_verb_scale.group("dir") or "").strip()
        tgt = (en_verb_scale.group("tgt1") or en_verb_scale.group("tgt2") or "").strip()
        mod = (en_verb_scale.group("mod1") or en_verb_scale.group("mod2") or "").strip()
        up = 1.15 if mod in ("a little bit", "a bit", "a little", "slightly") else (1.5 if mod in ("much", "a lot") else 1.25)
        val = (1.0 / up) if verb in ("shrink", "down") else up
        mult = [round(val, 4)] * 3
        return ToolStep("scale", {"multiplier": mult}, f"Scale {val:.2g}x", mutates=True), tgt

    factor_pat = r"\d+(?:\.\d+)?(?:\s*x)?|(?:\d+(?:\.\d+)?|two|three|four|five|half)\s*times|twice|double|triple|half"
    en_explicit = re.fullmatch(
        rf"(?:make|scale|resize|stretch)\s+(?P<tgt>.+?)\s+"
        rf"(?:(?:by|to)\s+)?(?P<fac>{factor_pat})"
        rf"(?:\s+(?:as\s+)?(?P<dim>taller|tall|higher|high|shorter|wider|wide|thicker|bigger|big|larger|large|smaller|small|size|the\s+size))?",
        low,
    )
    if en_explicit:
        target_phrase = en_explicit.group("tgt").strip()
        fac_raw = en_explicit.group("fac").strip().lower()
        fac_clean = re.sub(r"(?:x|\s*times)$", "", fac_raw).strip()
        val = _parse_number(fac_clean)
        dim = (en_explicit.group("dim") or "").strip()
        if val is None or not (0.05 < val < 20.0):
            return None
        if dim == "shorter" and val > 1.0:
            val = 1.0 / val
        elif dim == "smaller" and val > 1.0:
            val = 1.0 / val
        if dim in ("taller", "tall", "higher", "high", "shorter"):
            mult = [1.0, val, 1.0]
            desc = f"Scale height {val:.2g}x"
        elif dim in ("wider", "wide"):
            mult = [val, 1.0, 1.0]
            desc = f"Scale width {val:.2g}x"
        else:
            mult = [val, val, val]
            desc = f"Scale {val:.2g}x"
        return ToolStep("scale", {"multiplier": mult}, desc, mutates=True), target_phrase

    percent = re.fullmatch(
        r"make\s+(?P<tgt>.+?)\s+(?P<percent>\d+(?:\.\d+)?|fifty)\s*(?:%|percent)\s+"
        r"(?P<dim>taller|shorter|bigger|smaller|wider|narrower)", low
    )
    if percent:
        amount = _parse_number(percent["percent"])
        dim = percent["dim"]
        if amount is None or not 0 < amount <= 100:
            return None
        factor = 1 + (-1 if dim in ("shorter", "smaller", "narrower") else 1) * amount / 100
        if factor <= 0.05:
            return None
        axis = {"taller": 1, "shorter": 1, "wider": 0, "narrower": 0}.get(dim)
        mult = [round(factor, 4) if axis is None or axis == i else 1.0 for i in range(3)]
        return ToolStep("scale", {"multiplier": mult}, f"Make {amount:g}% {dim}"), percent["tgt"].strip()

    # English qualitative: "make this bigger", "make it slightly taller", "make it a little bit bigger"
    en_qual = re.fullmatch(
        r"(?:make|scale|resize)\s+(?P<tgt>.+?)\s+(?:(?P<mod>a\s+little\s+bit|a\s+bit|a\s+little|slightly|much|way|a\s+lot)\s+)?"
        r"(?P<dim>bigger|larger|smaller|taller|higher|shorter|wider|narrower|thicker|thinner)",
        low,
    )
    if en_qual:
        target_phrase = en_qual.group("tgt").strip()
        mod = (en_qual.group("mod") or "").strip()
        dim = en_qual.group("dim").strip()
        up = 1.15 if mod in ("a little bit", "a bit", "a little", "slightly") else (1.5 if mod in ("much", "way", "a lot") else 1.25)
        down = 1.0 / up
        if dim in ("bigger", "larger"):
            mult = [up, up, up]
        elif dim == "smaller":
            mult = [down, down, down]
        elif dim in ("taller", "higher"):
            mult = [1.0, up, 1.0]
        elif dim == "shorter":
            mult = [1.0, down, 1.0]
        elif dim == "wider":
            mult = [up, 1.0, 1.0]
        elif dim == "narrower":
            mult = [down, 1.0, 1.0]
        elif dim == "thicker":
            mult = [up, 1.0, up]
        else:
            mult = [down, 1.0, down]
        return ToolStep("scale", {"multiplier": [round(x, 4) for x in mult]}, f"Make {dim}", mutates=True), target_phrase

    # Chinese explicit or qualitative: "把这个拉高1.5倍", "放大两倍", "缩小一半", "变大一点", "变矮一点"
    zh = re.fullmatch(
        r"(?:(?:把|将)?(?P<tgt>[^放缩变拉增减扩旋转并，,]{0,16}?))?"
        r"(?:稍微|略微|一点)?"
        r"(?P<verb>放大|缩小|变大|變大|变小|變小|拉高|变高|變高|增高|加高|变矮|變矮|压矮|变宽|變寬|加宽|变窄|變窄)"
        r"(?:到|为|成|了)?"
        r"(?:(?P<fac>\d+(?:\.\d+)?|[零〇一二两兩三四五六七八九十]+(?:[点點][零〇一二两兩三四五六七八九]+)?)(?P<unit>倍)|(?P<half>一半)|(?P<qual>一点|一點|一点点|一些|很多))?",
        s,
    )
    if zh:
        target_phrase = (zh.group("tgt") or "").strip()
        verb = zh.group("verb")
        if zh.group("half"):
            val = 0.5
        elif zh.group("fac"):
            val = _parse_number(zh.group("fac"))
            if val is None or not (0.05 < val < 20.0):
                return None
            if verb in ("缩小", "变小", "變小", "变矮", "變矮", "压矮", "变窄", "變窄") and val > 1.0:
                val = 1.0 / val
        else:
            qual = zh.group("qual") or ""
            step_up = 1.5 if qual == "很多" else (1.15 if "稍微" in s or "略微" in s else 1.25)
            val = (1.0 / step_up) if verb in ("缩小", "变小", "變小", "变矮", "變矮", "压矮", "变窄", "變窄") else step_up
        if verb in ("拉高", "变高", "變高", "增高", "加高", "变矮", "變矮", "压矮"):
            mult = [1.0, round(val, 4), 1.0]
        elif verb in ("变宽", "變寬", "加宽", "变窄", "變窄"):
            mult = [round(val, 4), 1.0, 1.0]
        else:
            mult = [round(val, 4)] * 3
        return ToolStep("scale", {"multiplier": mult}, f"Scale {val:.2g}x", mutates=True), target_phrase

    return None


def _parse_move(clause: str, focus: dict | None, gaze_mode: str) -> tuple[ToolStep, str] | None:
    """Parse vertical relative moves (+Y/-Y) or gaze-grounded 'move this here/there'."""
    s = _clean_lead_trail(clause)
    if not s:
        return None
    low = s.lower()

    # 1. Camera-independent vertical relative move ("move this up 0.5 meters", "raise this", "put this down", "向上移0.5米")
    en_vert = re.fullmatch(
        r"(?:(?P<verb>move|shift|lift|raise|lower|drop|put)\s+(?P<tgt>.+?)\s*(?P<dir>up|down)?)"
        r"(?:\s+(?:by\s+)?(?P<amt>\d+(?:\.\d+)?|half|one|two|a\s+little\s+bit|a\s+little|a\s+bit)(?:\s*(?P<unit>meters?|metres?|m|cm))?)?",
        low,
    )
    if en_vert:
        verb = en_vert.group("verb")
        direction = en_vert.group("dir") or ("up" if verb in ("lift", "raise") else ("down" if verb in ("lower", "drop") else ""))
        if direction in ("up", "down"):
            tgt = en_vert.group("tgt").strip()
            # Ensure target doesn't absorb "up"/"down" wrongly when trailing
            tgt = re.sub(r"\s+(?:up|down)$", "", tgt).strip()
            amt_raw = (en_vert.group("amt") or "").strip()
            unit = (en_vert.group("unit") or "").strip()
            if not amt_raw or "little" in amt_raw or "bit" in amt_raw:
                dist = 0.3 if ("little" in low or "bit" in low) else 0.5
            else:
                val = _parse_number(amt_raw)
                if val is None or val <= 0 or val > 20:
                    return None
                dist = val / 100.0 if unit == "cm" else val
            dy = dist if direction == "up" else -dist
            return ToolStep("move_rel", {"delta": [0.0, round(dy, 4), 0.0]}, f"Move {direction} {dist:.2g}m", mutates=True), tgt

    zh_vert = re.fullmatch(
        r"(?:(?:把|将)?(?P<tgt>[^向往上下抬升降低]{0,16}?))?"
        r"(?:(?:向|往)?(?P<dir>上|下)(?:移|移动|挪|拉|提|放)|(?P<up>抬高|升高|上移)|(?P<dn>降低|放低|下移))"
        r"(?:(?P<amt>\d+(?:\.\d+)?|[零〇一二两兩三四五六七八九十]+(?:[点點][零〇一二两兩三四五六七八九]+)?|一点|一點)(?P<unit>米|厘米|公分)?)?",
        s,
    )
    if zh_vert:
        tgt = (zh_vert.group("tgt") or "").strip()
        is_up = bool(zh_vert.group("up") or zh_vert.group("dir") == "上")
        amt_raw = (zh_vert.group("amt") or "").strip()
        unit = (zh_vert.group("unit") or "").strip()
        if not amt_raw or amt_raw in ("一点", "一點"):
            dist = 0.3 if amt_raw else 0.5
        else:
            val = _parse_number(amt_raw)
            if val is None or val <= 0 or val > 20:
                return None
            dist = val / 100.0 if unit in ("厘米", "公分") else val
        dy = dist if is_up else -dist
        return ToolStep("move_rel", {"delta": [0.0, round(dy, 4), 0.0]}, f"Move {'up' if is_up else 'down'} {dist:.2g}m", mutates=True), tgt

    # 2. Gaze-grounded placement ("move this here", "put that there", "把这个移到这里", "放到那里")
    en_place = re.fullmatch(
        r"(?:move|put|place|bring|shift)\s+(?P<tgt>.+?)\s+(?:over\s+|right\s+)?(?:to\s+)?(?:here|there)",
        low,
    )
    zh_place = re.fullmatch(
        r"(?:(?:把|将)?(?P<tgt>[^移放摆挪搬到]{0,16}?))?(?:移|移动|放|摆|挪|搬)到(?:这里|这儿|这边|那里|那儿|那边|這裡|那裡)",
        s,
    )
    tgt_phrase = ""
    if en_place:
        tgt_phrase = en_place.group("tgt").strip()
    elif zh_place:
        tgt_phrase = (zh_place.group("tgt") or "").strip()
    else:
        return None

    # Must have a resolved surface/work-plane gaze placement point (misses[0].point), NOT just an object hit.
    if gaze_mode != "on":
        return None
    gaze = (focus or {}).get("gaze") or {}
    place_pt = None
    place_on = ""
    for miss in gaze.get("misses") or []:
        pt = miss.get("point")
        if isinstance(pt, (list, tuple)) and len(pt) == 3 and all(isinstance(v, (int, float)) for v in pt):
            place_pt = [round(float(v), 4) for v in pt]
            place_on = str(miss.get("on") or miss.get("plane") or "")
            break
    if place_pt is None:
        return None
    return ToolStep("move_to_point", {"point": place_pt, "on": place_on}, f"Move to ({place_pt[0]:.2f}, {place_pt[1]:.2f}, {place_pt[2]:.2f})", mutates=True), tgt_phrase


def _parse_lifecycle(clause: str) -> tuple[ToolStep, str] | None:
    """Parse delete / duplicate / select commands (EN + 中文)."""
    s = _clean_lead_trail(clause)
    if not s:
        return None
    low = s.lower()

    en = re.fullmatch(r"(?P<op>delete|remove|erase|duplicate|copy|clone|select|pick)\s+(?P<tgt>.+)", low)
    if en:
        op, tgt = en.group("op"), en.group("tgt").strip()
        if op in ("delete", "remove", "erase"):
            return ToolStep("delete_object", {}, "Delete object", mutates=True), tgt
        if op in ("duplicate", "copy", "clone"):
            return ToolStep("duplicate_object", {}, "Duplicate object", mutates=True), tgt
        return ToolStep("select_object", {}, "Select object", mutates=False), tgt

    zh = re.fullmatch(
        r"(?:(?:把|将)?(?P<tgt1>[^删移复拷克选]{1,16}?))?(?P<op>删除|删掉|删了|移除|复制|拷贝|克隆|选中|选择)(?P<tgt2>[^删移复拷克选]{0,16}?)",
        s,
    )
    if zh:
        op = zh.group("op")
        tgt = (zh.group("tgt1") or zh.group("tgt2") or "").strip()
        if op in ("删除", "删掉", "删了", "移除"):
            return ToolStep("delete_object", {}, "Delete object", mutates=True), tgt
        if op in ("复制", "拷贝", "克隆"):
            return ToolStep("duplicate_object", {}, "Duplicate object", mutates=True), tgt
        return ToolStep("select_object", {}, "Select object", mutates=False), tgt

    return None


def _parse_single_object_clause(clause: str, focus: dict | None, gaze_mode: str) -> tuple[ToolStep, str] | None:
    for parser in (
        _parse_color,
        _parse_rotate,
        _parse_scale,
        lambda c: _parse_move(c, focus, gaze_mode),
        _parse_lifecycle,
    ):
        parsed = parser(clause)
        if parsed is not None:
            return parsed
    return None


def _resolve_clause_target(
    target_phrase: str,
    action_kind: str,
    heard: str,
    focus: dict | None,
    scene_names: Sequence[str],
    gaze_mode: str,
) -> tuple[int | None, str, str, bool, str | None]:
    """Resolve (uid, display_name, query_name, use_whole_object, escalation_reason)."""
    tp = (target_phrase or "").strip()
    is_pronoun = (
        not tp
        or bool(re.fullmatch(r"(?:this|that|it|this\s+one|that\s+one|the\s+whole\s+thing|this\s+object|that\s+object)", tp, re.I))
        or bool(_ZH_DEMONSTRATIVE_OBJ_RE.fullmatch(tp))
    )
    has_demonstrative = bool(_EN_DEMONSTRATIVE_OBJ_RE.search(tp) or _ZH_DEMONSTRATIVE_OBJ_RE.search(tp))

    # Explicit named object (not a bare pronoun): check unique scene name first!
    if not is_pronoun and not has_demonstrative:
        unique = _match_unique_scene_name(tp, scene_names)
        if unique and not SCENE_CONTAINER_RE.fullmatch(unique):
            return None, unique, unique, False, None
        return None, "", "", False, "unresolved_named_target"

    # Demonstrative ("this", "this vase", "这个", "这个花瓶") or bare omitted target ("改成红色")
    uid, name, query, whole, esc = _extract_gaze_target(
        focus, gaze_mode=gaze_mode, action_kind=action_kind, heard=heard, scene_names=scene_names
    )
    if esc:
        return None, "", "", whole, esc
    if uid is not None or query:
        # A demonstrative does not license ignoring the rest of a target.
        # "this left vase" must agree with the hit, and "this red and ..."
        # must never be accepted as "this". Unity decorates mesh names with
        # their parent, e.g. "default (in Sofa_Cushion_Left)".
        leaf, _, parent = name.partition(" (in ")
        semantic_name = parent.removesuffix(")") if parent and _GENERIC_MESH_NAME_RE.fullmatch(leaf) else leaf
        if SCENE_CONTAINER_RE.fullmatch(semantic_name) or SCENE_CONTAINER_RE.fullmatch(leaf):
            return None, "", "", whole, "scene_container"
        if not is_pronoun and not _match_unique_scene_name(tp, [semantic_name]):
            return None, "", "", whole, "target_mismatch"
        if not is_pronoun:
            # A part may contain its owner's name (Sofa_Cushion_Left under
            # ModularSofa). "This sofa" cannot be narrowed to that one cushion.
            targets = (((focus or {}).get("gaze") or {}).get("targets") or []) if gaze_mode == "on" else []
            if targets:
                path = str((targets[0].get("piece") or {}).get("path") or "").split("/")
                ancestors = path[:path.index(semantic_name)] if semantic_name in path else []
                if any(_match_unique_scene_name(tp, [ancestor]) for ancestor in ancestors):
                    return None, "", "", whole, "ambiguous_ancestor"
        return uid, name, query, whole, None

    # Demonstrative + noun ("this middle vase") when gaze is off: try unique scene name!
    if not is_pronoun:
        unique = _match_unique_scene_name(tp, scene_names)
        if unique and not SCENE_CONTAINER_RE.fullmatch(unique):
            return None, unique, unique, False, None

    return None, "", "", False, "no_target"


_COMPOUND_SPLIT_RE = re.compile(r"\s*(?:,?\s+and\s+(?:also\s+|then\s+)?|，|然后|並且|并且|同时|并(?=[把将放缩变拉旋改换涂]))\s*", re.IGNORECASE)


def plan_direct_unity_action(
    heard: str,
    focus: dict | None,
    scene_names: Sequence[str] = (),
    *,
    gaze_mode: str = "off",
    notice: str | None = None,
    laya_verdict: LayaVerdict | None = None,
) -> RouteDecision:
    """Tier-1 direct tool planner for Unity.

    When `laya_verdict` is provided, Laya's calibrated System 1 probabilities gate whether
    direct execution is allowed (vetoing nuanced/complex/ambiguous utterances before any
    regex slot extraction runs).

    Returns RouteDecision(tier="direct", steps=(...)) ONLY when the command is
    unambiguous, safe, and directly executable via fixed Unity bridge tools.
    Otherwise returns RouteDecision(tier="llm", reason=...) so the full LLM handles it.
    """
    raw = (heard or "").strip()
    if not raw:
        return RouteDecision("llm", "empty", 0.0)

    # Neural System 1 veto: if Laya classifies this as complex/ambiguous or low command certainty,
    # NEVER bypass the Editor LLM even if a surface regex might partially match.
    if laya_verdict is not None:
        action_probs = laya_verdict.action_probabilities or {}
        if action_probs:
            complex_prob = float(action_probs.get("complex_llm", 0.0))
            fast_prob = float(action_probs.get("simple_edit", 0.0)) + float(action_probs.get("walk", 0.0))
        else:
            complex_prob = float(laya_verdict.probabilities.get("complex_llm", 0.0))
            fast_prob = float(laya_verdict.probabilities.get("simple_edit", 0.0)) + float(
                laya_verdict.probabilities.get("walk", 0.0)
            )
        if laya_verdict.intent == "complex_llm" or complex_prob >= (0.50 if action_probs else 0.40):
            return RouteDecision("llm", "laya_escalate:complex_llm", round(max(complex_prob, laya_verdict.intent_confidence), 4))
        if laya_verdict.intent == "ignore":
            if not action_probs or fast_prob < 0.60:
                return RouteDecision("llm", "laya_escalate:uncertain_ignore", round(laya_verdict.intent_confidence, 4))
        elif fast_prob < 0.60 or (
            not action_probs and (laya_verdict.is_command < 0.60 or laya_verdict.intent_confidence < 0.60)
        ):
            return RouteDecision("llm", "laya_escalate:low_confidence", round(min(laya_verdict.is_command, laya_verdict.intent_confidence), 4))

    # Complex / creative / multi-object / scripting commands ALWAYS go to Tier 2 LLM.
    if _COMPLEX_EN_RE.search(raw) or _COMPLEX_ZH_RE.search(raw):
        return RouteDecision("llm", "complex_guard", 1.0)

    # 1. Navigation / walking (never modifies scene objects or Undo history).
    # If `_parse_walk` does not match (e.g. Laya tagged "move this up" or "move this over there"
    # as walk), fall through to single-object parsers below instead of prematurely escalating.
    walk = _parse_walk(raw, focus, scene_names, gaze_mode)
    if walk is not None:
        return walk

    # Do not mutate the scene directly while ML-Agents training has Unity in Play mode.
    if notice and "Unity is in Play mode" in notice:
        return RouteDecision("llm", "training_play_mode", 1.0)

    # 2. Clean 2-clause single-target combo (checked before single-clause so a conjunction isn't absorbed into a target name).
    # Keep conjunctions inside spoken numbers out of the clause splitter.
    raw = re.sub(r"\bone\s+(?:point\s+five|and\s+a\s+half)\b", "1.5", raw, flags=re.I)
    raw = re.sub(r"\bone hundred and eighty\b", "180", raw, flags=re.I)
    parts = _COMPOUND_SPLIT_RE.split(raw)
    if len(parts) == 2:
        first = _parse_single_object_clause(parts[0], focus, gaze_mode)
        second = _parse_single_object_clause(parts[1], focus, gaze_mode)
        if first is not None and second is not None:
            step1, tgt1 = first
            step2, tgt2 = second
            safe_combo_kinds = {"set_color", "rotate", "scale", "move_rel"}
            if step1.kind in safe_combo_kinds and step2.kind in safe_combo_kinds and step1.kind != step2.kind:
                # Second clause must refer to the same target (pronoun or omitted).
                t2_same = (
                    not tgt2
                    or tgt2.lower() in ("it", "它", "牠")
                    or tgt2.lower() == tgt1.lower()
                )
                if t2_same:
                    # Resolve target using the strictest whole-object rule across both steps.
                    primary_kind = step1.kind if step1.kind != "set_color" else step2.kind
                    uid, name, query, whole, esc = _resolve_clause_target(
                        tgt1, primary_kind, raw, focus, scene_names, gaze_mode
                    )
                    # Check set_color multi-submesh guard if either step is set_color.
                    if not esc and "set_color" in (step1.kind, step2.kind):
                        color_uid, _, color_query, _, esc = _resolve_clause_target(
                            tgt1, "set_color", raw, focus, scene_names, gaze_mode
                        )
                        if (color_uid, color_query) != (uid, query):
                            esc = "different_render_target"
                    if not esc:
                        title = f"{step1.description} & {step2.description}" + (f" ({name})" if name else "")
                        return RouteDecision(
                            tier="direct",
                            reason=f"direct:{step1.kind}+{step2.kind}",
                            confidence=0.94,
                            title=title,
                            steps=(step1, step2),
                            target_uid=uid,
                            target_name=name,
                            target_query=query,
                            needs_target=True,
                            use_whole_object=whole,
                        )

    if len(parts) != 1:
        return RouteDecision("llm", "unsupported_compound")

    # 3. Single-clause direct object command.
    single = _parse_single_object_clause(raw, focus, gaze_mode)
    if single is not None:
        step, target_phrase = single
        uid, name, query, whole, esc = _resolve_clause_target(
            target_phrase, step.kind, raw, focus, scene_names, gaze_mode
        )
        if esc:
            return RouteDecision("llm", f"escalate:{esc}", 0.8)
        title = f"{step.description}" + (f" ({name})" if name else "")
        return RouteDecision(
            tier="direct",
            reason=f"direct:{step.kind}",
            confidence=0.96,
            title=title,
            steps=(step,),
            target_uid=uid,
            target_name=name,
            target_query=query,
            needs_target=True,
            use_whole_object=whole,
        )

    return RouteDecision("llm", "unmatched", 0.5)
