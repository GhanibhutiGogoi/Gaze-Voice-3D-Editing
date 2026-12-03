#!/usr/bin/env python3
"""Build the simplified, high-impact 12-slide GazeVoice presentation with embedded Live VR Demo.

Sustains all user edits made to docs/GazeVoice_AIAA4435_Presentation.pptx:
- Clean HKUST(GZ) template geometry, Slide 1 layout (title + subtitle + authors + logo only)
- No bottom footer line on content slides
- User's Roman-numeral section headings (I. Motivation, II. Our Solution, III. System Architecture,
  IV. Evaluation, User Study: ..., V. Reflection)
- ~50/50 split: Chen Siqi (Slides 1-2 & 9-12) and Ghanibhuti Gogoi (Slides 3-8 incl. Live VR Demo)

Major upgrades:
- Replaces dense multi-panel paper figures with big-font, scannable presentation visuals
- Cuts on-slide text by >50% for effortless live readability
- Embeds the edited 37-second synchronized IRL + VR demo video (docs/GazeVoice_Live_VR_Demo.mp4)
- Cohesive, natural, humanized presenter notes timed to ~9.8 min total (including 37 s video playback)
"""
from __future__ import annotations

import copy
from pathlib import Path
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_PATH = ROOT / "docs/AIAA_4220_Paper_Presentation_Template_10min_Student_Copy.pptx"
OUT_PATH = ROOT / "docs/GazeVoice_AIAA4435_Presentation.pptx"

FIG_DIR = ROOT / "docs/report_figures"
AB_1244 = FIG_DIR / "live_ab_outputs/20261129-124425"
HERO_IMG = ROOT / "docs/gazevoice-vr-3d-editing.jpg"
DEMO_VIDEO = ROOT / "docs/GazeVoice_Live_VR_Demo.mp4"
DEMO_POSTER = FIG_DIR / "demo_video_poster.png"

# HKUST-harmonized palette matching template gradient (#114CB7 navy + #825D1C gold)
NAVY = RGBColor(0x11, 0x4C, 0xB7)
DARK_NAVY = RGBColor(0x0D, 0x33, 0x7A)
GOLD = RGBColor(0x82, 0x5D, 0x1C)
WARM_GOLD = RGBColor(0xB0, 0x7D, 0x2B)
GREEN = RGBColor(0x2E, 0x7D, 0x52)
DARK_GREEN = RGBColor(0x14, 0x53, 0x2D)
CRIMSON = RGBColor(0xB2, 0x3A, 0x3A)
TEAL = RGBColor(0x1B, 0x7A, 0x78)
CHARCOAL = RGBColor(0x1F, 0x29, 0x37)
SLATE = RGBColor(0x47, 0x55, 0x69)
MUTED = RGBColor(0x6B, 0x72, 0x80)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

BG_BLUE = RGBColor(0xEF, 0xF5, 0xFF)
BG_GOLD = RGBColor(0xFE, 0xF7, 0xE6)
BG_GREEN = RGBColor(0xEC, 0xFD, 0xF5)
BG_RED = RGBColor(0xFE, 0xF2, 0xF2)
BG_TEAL = RGBColor(0xF0, 0xFD, 0xFA)
BG_SLATE = RGBColor(0xF8, 0xFA, 0xFC)
BORDER_LIGHT = RGBColor(0xCB, 0xD5, 0xE1)

FONT_FAMILY = "Arial"


def delete_slide(prs: Presentation, index: int) -> None:
    sldIdLst = prs.slides._sldIdLst
    sldId = sldIdLst[index]
    prs.part.drop_rel(sldId.rId)
    sldIdLst.remove(sldId)


def clear_body_placeholder(slide) -> None:
    for sh in list(slide.shapes):
        if sh.is_placeholder and sh.placeholder_format.idx == 1:
            sh._element.getparent().remove(sh._element)


def set_slide_title(slide, title_text: str) -> None:
    title_ph = None
    for sh in slide.shapes:
        if sh.is_placeholder and sh.placeholder_format.idx == 0:
            title_ph = sh
            break
    if title_ph is None:
        title_ph = slide.shapes.add_textbox(Inches(0.36), Inches(0.36), Inches(9.28), Inches(0.58))
    else:
        title_ph.left = Inches(0.36)
        title_ph.top = Inches(0.36)
        title_ph.width = Inches(9.28)
        title_ph.height = Inches(0.58)
    tf = title_ph.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.BOTTOM
    tf.margin_left = Inches(0.04)
    tf.margin_bottom = Inches(0.04)
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    r = p.add_run()
    r.text = title_text
    r.font.name = FONT_FAMILY
    r.font.size = Pt(22)
    r.font.bold = True
    r.font.color.rgb = DARK_NAVY


def set_slide_number(slide, num: int) -> None:
    for sh in slide.shapes:
        if sh.is_placeholder and sh.placeholder_format.idx == 12:
            sh.left = Inches(9.27)
            sh.top = Inches(5.16)
            sh.width = Inches(0.60)
            sh.height = Inches(0.36)
            tf = sh.text_frame
            tf.clear()
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT
            r = p.add_run()
            r.text = str(num)
            r.font.name = FONT_FAMILY
            r.font.size = Pt(10)
            r.font.color.rgb = MUTED
            return
    tb = slide.shapes.add_textbox(Inches(9.27), Inches(5.16), Inches(0.60), Inches(0.36))
    tf = tb.text_frame
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT
    r = p.add_run()
    r.text = str(num)
    r.font.name = FONT_FAMILY
    r.font.size = Pt(10)
    r.font.color.rgb = MUTED


def set_notes(slide, script: str) -> None:
    tf = slide.notes_slide.notes_text_frame
    tf.clear()
    tf.text = script.strip()


def add_card(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    fill_rgb: RGBColor = BG_SLATE,
    border_rgb: RGBColor = BORDER_LIGHT,
    accent_rgb: RGBColor | None = None,
    border_pt: float = 0.9,
):
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(left),
        Inches(top),
        Inches(width),
        Inches(height),
    )
    card.adjustments[0] = 0.06
    card.fill.solid()
    card.fill.fore_color.rgb = fill_rgb
    card.line.color.rgb = border_rgb
    card.line.width = Pt(border_pt)
    if accent_rgb is not None:
        bar = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Inches(left),
            Inches(top + 0.06),
            Inches(0.07),
            Inches(height - 0.12),
        )
        bar.fill.solid()
        bar.fill.fore_color.rgb = accent_rgb
        bar.line.fill.background()
    return card


def add_textbox(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    paragraphs: list[tuple[str, float, bool, RGBColor, int]],
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.06)
    tf.margin_right = Inches(0.06)
    tf.margin_top = Inches(0.04)
    tf.margin_bottom = Inches(0.04)
    for idx, (txt, size, bold, color, sp_after) in enumerate(paragraphs):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(sp_after)
        r = p.add_run()
        r.text = txt
        r.font.name = FONT_FAMILY
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
    return tb


def add_picture_fit(
    slide,
    img_path: Path,
    box_left: float,
    box_top: float,
    box_w: float,
    box_h: float,
    center: bool = True,
) -> tuple[float, float, float, float]:
    with Image.open(img_path) as im:
        iw, ih = im.size
    ar = iw / ih
    box_ar = box_w / box_h
    if ar >= box_ar:
        w = box_w
        h = box_w / ar
    else:
        h = box_h
        w = box_h * ar
    x = box_left + (box_w - w) / 2 if center else box_left
    y = box_top + (box_h - h) / 2 if center else box_top
    slide.shapes.add_picture(str(img_path), Inches(x), Inches(y), Inches(w), Inches(h))
    return (x, y, w, h)


def clone_divider_to_slide(slide, divider_xml) -> None:
    slide.shapes._spTree.append(copy.deepcopy(divider_xml))


def build_deck() -> None:
    prs = Presentation(str(TEMPLATE_PATH))

    divider_xml = None
    for sh in prs.slides[2].shapes:
        if sh.shape_type == 1:
            divider_xml = copy.deepcopy(sh._element)
            break
    assert divider_xml is not None

    for idx in range(len(prs.slides) - 1, 0, -1):
        delete_slide(prs, idx)

    content_layout = prs.slide_layouts[2]

    def new_slide(title: str, slide_num: int):
        s = prs.slides.add_slide(content_layout)
        clear_body_placeholder(s)
        set_slide_title(s, title)
        clone_divider_to_slide(s, divider_xml)
        set_slide_number(s, slide_num)
        # Sustained user edit: no bottom footer text!
        return s

    # =========================================================================
    # SLIDE 1 — TITLE SLIDE (Sustains exact user edits)
    # =========================================================================
    s1 = prs.slides[0]
    for sh in s1.shapes:
        if sh.shape_type == 13:  # University logo picture — match user's clean top-right pos
            sh.left = Inches(6.56)
            sh.top = Inches(0.10)
            sh.width = Inches(3.30)
            sh.height = Inches(0.87)
        elif sh.is_placeholder and sh.placeholder_format.idx == 0:
            sh.left = Inches(0.42)
            sh.top = Inches(1.22)
            sh.width = Inches(9.16)
            sh.height = Inches(1.62)
            tf = sh.text_frame
            tf.clear()
            tf.word_wrap = True
            p1 = tf.paragraphs[0]
            p1.alignment = PP_ALIGN.LEFT
            p1.space_after = Pt(8)
            r1 = p1.add_run()
            r1.text = "GazeVoice"
            r1.font.name = FONT_FAMILY
            r1.font.size = Pt(42)
            r1.font.bold = True
            r1.font.color.rgb = DARK_NAVY

            p2 = tf.add_paragraph()
            p2.alignment = PP_ALIGN.LEFT
            r2 = p2.add_run()
            r2.text = "Multimodal Gaze- and Voice-Guided 3D Scene Editing"
            r2.font.name = FONT_FAMILY
            r2.font.size = Pt(21)
            r2.font.color.rgb = CHARCOAL

        elif sh.is_placeholder and sh.placeholder_format.idx == 1:
            sh.left = Inches(0.42)
            sh.top = Inches(3.16)
            sh.width = Inches(9.16)
            sh.height = Inches(0.65)
            tf = sh.text_frame
            tf.clear()
            tf.word_wrap = True
            p1 = tf.paragraphs[0]
            p1.alignment = PP_ALIGN.LEFT
            r1 = p1.add_run()
            r1.text = "Ghanibhuti Gogoi  &  Chen Siqi"
            r1.font.name = FONT_FAMILY
            r1.font.size = Pt(18)
            r1.font.bold = True
            r1.font.color.rgb = NAVY

    d1 = copy.deepcopy(divider_xml)
    for off in d1.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}off"):
        off.set("y", str(int(Inches(2.96))))
    s1.shapes._spTree.append(d1)
    set_slide_number(s1, 1)

    set_notes(
        s1,
        """[Speaker: Chen Siqi | ~22 seconds]

Hi everyone! I'm Chen Siqi, and with Ghanibhuti Gogoi, we're presenting GazeVoice — our gaze- and voice-guided 3D scene editor for AIAA4435.

Imagine editing a 3D scene just by looking at an object and saying what to change — across Blender, Unity Desktop, and VR. Let's start with why that's still hard today.""",
    )

    # =========================================================================
    # SLIDE 2 — I. MOTIVATION (Dramatically simplified + hero visual!)
    # =========================================================================
    s2 = new_slide("I. Motivation", 2)

    # Left: 3 crisp, ultra-scannable pain points
    pain_cards = [
        (
            "1. Spatial Ambiguity",
            "“Make this taller” fails when 3D objects share names.",
            CRIMSON,
            BG_RED,
        ),
        (
            "2. Silent Wrong Edits",
            "Stale selections quietly edit the wrong target (80% error).",
            GOLD,
            BG_GOLD,
        ),
        (
            "3. Broken VR Flow",
            "No keyboard in VR — and Play-mode edits vanish on exit.",
            NAVY,
            BG_BLUE,
        ),
    ]
    y_p = 1.28
    for head, sub, acc, fill in pain_cards:
        add_card(s2, 0.38, y_p, 4.45, 1.10, fill_rgb=fill, border_rgb=BORDER_LIGHT, accent_rgb=acc)
        add_textbox(
            s2,
            0.56,
            y_p + 0.14,
            4.16,
            0.84,
            [
                (head, 14, True, CHARCOAL, 4),
                (sub, 11.5, False, SLATE, 0),
            ],
        )
        y_p += 1.28

    # Right: Sleek hero photo + bold spoken quote callout
    add_card(s2, 5.08, 1.28, 4.54, 3.66, fill_rgb=WHITE, border_rgb=NAVY, border_pt=1.2)
    add_picture_fit(s2, HERO_IMG, 5.18, 1.38, 4.34, 2.52)
    add_card(s2, 5.26, 4.00, 4.18, 0.80, fill_rgb=BG_BLUE, border_rgb=NAVY, border_pt=0.9)
    add_textbox(
        s2,
        5.34,
        4.04,
        4.02,
        0.72,
        [
            ("“Make this taller and put a lamp here.”", 12.5, True, DARK_NAVY, 3),
            ("Text alone can’t see “this” or “here” — GazeVoice can.", 10.5, False, SLATE, 0),
        ],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s2,
        """[Speaker: Chen Siqi | ~42 seconds — Handoff to Ghanibhuti Gogoi]

Manual 3D editing in Blender or Unity means endless clicking and menu hunting. Text-only AI tools try to help, but hit three walls in 3D.

First, natural speech uses pointing words like "make this taller" or "put a lamp here," which fails when objects share names. Second, relying on stale clicks silently edits the wrong object. Third, typing breaks flow — especially in VR, where there's no keyboard and Unity normally erases Play-mode edits on exit.

Now Ghanibhuti will walk through our solution, design, and live VR demo.""",
    )

    # =========================================================================
    # SLIDE 3 — II. OUR SOLUTION (Sustained title + big-number clean cards)
    # =========================================================================
    s3 = new_slide("II. Our Solution", 3)

    # Sustained user banner text
    add_card(s3, 0.38, 1.24, 9.24, 0.46, fill_rgb=BG_BLUE, border_rgb=NAVY, border_pt=1.0)
    add_textbox(
        s3,
        0.50,
        1.27,
        9.00,
        0.40,
        [("Zero-Chat, Gaze-Grounded 3D Editing", 14, True, DARK_NAVY, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    # 3 airy big-KPI pillar cards (zero walls of text!)
    pillars = [
        (
            "100%",
            "Target Accuracy",
            "1. Deictic Gaze Grounding",
            ["• Syncs eyes + speech [-0.6, +0.2] s", "• Instance IDs & safe refusal", "• 80% → 0% wrong edits"],
            GREEN,
            BG_GREEN,
        ),
        (
            "3.0×",
            "Faster Unity Edits",
            "2. Refiner + Roslyn C#",
            ["• Refiner upgrades 3D geometry", "• Zero Unity domain reloads", "• Instant “stop” preemption"],
            NAVY,
            BG_BLUE,
        ),
        (
            "3 Hosts",
            "Blender • Unity • VR",
            "3. Unified Local Core",
            ["• One local 127.0.0.1 pipeline", "• VRKeep saves Play-mode edits", "• 4.55 / 5 user ease of use"],
            GOLD,
            BG_GOLD,
        ),
    ]
    x_c = 0.38
    w_c = 2.94
    for big, sub, title, pts, col, fill in pillars:
        add_card(s3, x_c, 1.88, w_c, 2.74, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, border_pt=1.0)
        add_card(s3, x_c + 0.14, 2.00, w_c - 0.28, 0.96, fill_rgb=fill, border_rgb=col, border_pt=1.0)
        add_textbox(
            s3,
            x_c + 0.18,
            2.04,
            w_c - 0.36,
            0.88,
            [
                (big, 24, True, col, 1),
                (sub, 10.5, True, CHARCOAL, 0),
            ],
            align=PP_ALIGN.CENTER,
            valign=MSO_ANCHOR.MIDDLE,
        )
        add_textbox(
            s3,
            x_c + 0.16,
            3.06,
            w_c - 0.32,
            1.46,
            [(title, 11.5, True, col, 6)] + [(pt, 10.5, False, SLATE, 5) for pt in pts],
        )
        x_c += w_c + 0.21

    # Ultra-clean single-line footprint strip
    add_card(s3, 0.38, 4.74, 9.24, 0.34, fill_rgb=BG_SLATE, border_rgb=BORDER_LIGHT, border_pt=0.8)
    add_textbox(
        s3,
        0.48,
        4.75,
        9.04,
        0.32,
        [("22,470 LOC   •   2,196 Automated Tests   •   132 Live Unity 6 A/B Trials   •   N = 12 VR User Study", 10, True, SLATE, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s3,
        """[Speaker: Ghanibhuti Gogoi | ~34 seconds]

Thanks, Siqi! So GazeVoice lets you look at what you mean, speak naturally, and edit live with zero chat windows.

Three pillars make it work: deictic gaze grounding lifts target accuracy to 100% and eliminates silent wrong edits; our Refiner improves 3D geometry while out-of-process Roslyn C# executes Unity edits three times faster than script reloads; and one local core drives Blender, Unity Desktop, and Quest Pro VR — keeping Play-mode edits saved.""",
    )

    # =========================================================================
    # SLIDE 4 — III. SYSTEM ARCHITECTURE (Brand-new ultra-simple 4-step flow!)
    # =========================================================================
    s4 = new_slide("III. System Architecture", 4)

    add_picture_fit(s4, FIG_DIR / "slide_fig_architecture.png", 0.34, 1.24, 9.32, 3.16)

    # 3 crisp 1-line highlight pills at bottom
    arch_pills = [
        ("Blender", "Modified-mesh hit accuracy: 8% → 100%", NAVY, BG_BLUE),
        ("Unity Desktop", "Roslyn C# (no reloads) + ML-Agents RL", GREEN, BG_GREEN),
        ("Unity VR", "Live HUD + VRKeep saves Play-mode edits", GOLD, BG_GOLD),
    ]
    x_a = 0.38
    w_a = 2.94
    for head, desc, col, fill in arch_pills:
        add_card(s4, x_a, 4.46, w_a, 0.62, fill_rgb=fill, border_rgb=col, accent_rgb=col, border_pt=0.9)
        add_textbox(
            s4,
            x_a + 0.14,
            4.48,
            w_a - 0.20,
            0.58,
            [
                (head, 11, True, col, 1),
                (desc, 9.8, False, CHARCOAL, 0),
            ],
            valign=MSO_ANCHOR.MIDDLE,
        )
        x_a += w_a + 0.21

    set_notes(
        s4,
        """[Speaker: Ghanibhuti Gogoi | ~36 seconds]

Here's the architecture in four steps, all running locally on your computer.

First, we capture speech locally with Whisper and gaze via webcam or Quest Pro VR. Second, we align gaze with pointing words and run a safety check. Third, our Stage-1 Refiner and Stage-2 Editor call typed 3D scene tools. Finally, that single core connects to Blender, Unity Desktop with Roslyn C#, and Unity VR with a live HUD and Play-mode persistence.""",
    )

    # =========================================================================
    # SLIDE 5 — HOW GAZE & VOICE WORK TOGETHER (Simple timeline + 2 safety badges)
    # =========================================================================
    s5 = new_slide("How Gaze & Voice Work Together", 5)

    add_picture_fit(s5, FIG_DIR / "slide_fig_grounding_simple.png", 0.36, 1.18, 9.28, 2.86)

    # Bottom 2 clean safety/control pills
    add_card(s5, 0.38, 4.14, 4.48, 0.92, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s5,
        0.56,
        4.20,
        4.20,
        0.80,
        [
            ("Uncertainty-Aware Safety Check", 12, True, DARK_GREEN, 3),
            ("24-ray clarity patch asks (1–3) or safely refuses — never guesses silently.", 10.5, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    add_card(s5, 5.14, 4.14, 4.48, 0.92, fill_rgb=BG_BLUE, border_rgb=NAVY, accent_rgb=NAVY, border_pt=0.9)
    add_textbox(
        s5,
        5.32,
        4.20,
        4.20,
        0.80,
        [
            ("Instant “Stop” & Atomic Undo", 12, True, DARK_NAVY, 3),
            ("Concurrent listening cancels active edits immediately; every edit = 1 Undo step.", 10.5, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s5,
        """[Speaker: Ghanibhuti Gogoi | ~34 seconds]

How do we actually sync eyes and voice? When you say "move this over there," your eyes arrive slightly before your words. So we sample a window from 0.6 seconds before to 0.2 seconds after each pointing word, letting one sentence bind multiple targets.

Our 24-ray clarity guard asks or refuses instead of guessing, while concurrent listening lets you say "stop" anytime and keeps every edit one Undo step. Let's watch it live in VR!""",
    )

    # =========================================================================
    # SLIDE 6 — LIVE DEMO VIDEO SLIDE (NEW! Embedded edited 37s IRL + VR video!)
    # =========================================================================
    s6 = new_slide("Live Demo: GazeVoice in Unity VR", 6)

    # Clean dark frame behind the 16:9 embedded video (7.10 x 3.99 in centered cleanly)
    vx, vy, vw, vh = 1.45, 1.18, 7.10, 3.99
    add_card(s6, vx - 0.05, vy - 0.04, vw + 0.10, vh + 0.08, fill_rgb=CHARCOAL, border_rgb=NAVY, border_pt=1.5)
    s6.shapes.add_movie(
        str(DEMO_VIDEO),
        Inches(vx),
        Inches(vy),
        Inches(vw),
        Inches(vh),
        poster_frame_image=str(DEMO_POSTER),
        mime_type="video/mp4",
    )

    # Compact vertical chapter markers cleanly on the left/right margins? Even cleaner:
    # Subtle side caption on left and right margins OR keep video huge with crisp 1-line bar?
    # Let's make video 6.60 x 3.71 in at y=1.18..4.89 — leaves zero crowding and fits bottom pills at y=4.94?
    # Better yet: video at (0.38, 1.24, 6.40 x 3.60) on the LEFT + 3 super clean step badges on the RIGHT!
    # Wait — let's check! Putting the 16:9 video at 6.60 x 3.71 in on the left (x=0.38, y=1.24) + 3 clean
    # numbered watch-for cards on the right (x=7.14, w=2.48) looks SO clean, executive, and balanced!
    # Let's remove the centered card/movie we just added and place left-video + right-guide cleanly!
    for sh in list(s6.shapes)[-2:]:
        sh._element.getparent().remove(sh._element)

    vx, vy, vw, vh = 0.38, 1.24, 6.56, 3.69
    add_card(s6, vx - 0.04, vy - 0.04, vw + 0.08, vh + 0.08, fill_rgb=CHARCOAL, border_rgb=NAVY, border_pt=1.4)
    s6.shapes.add_movie(
        str(DEMO_VIDEO),
        Inches(vx),
        Inches(vy),
        Inches(vw),
        Inches(vh),
        poster_frame_image=str(DEMO_POSTER),
        mime_type="video/mp4",
    )

    # Right sidebar: 3 super-short "What You'll See" highlights (zero clutter!)
    demo_steps = [
        ("1. Rotate Sofa", "Live voice capture + gaze binds “this” → Sofa Back (91%).", NAVY, BG_BLUE),
        ("2. 3 Targets, 1 Sentence", "Gaze sweeps 3 cushions: Cushion 3, 2 & 1 (98–100%).", GOLD, BG_GOLD),
        ("3. Live VR Execution", "Roslyn C# applies independent colors live in Play mode.", GREEN, BG_GREEN),
    ]
    y_d = 1.24
    for title, desc, col, fill in demo_steps:
        add_card(s6, 7.12, y_d, 2.50, 1.12, fill_rgb=fill, border_rgb=col, accent_rgb=col, border_pt=0.9)
        add_textbox(
            s6,
            7.26,
            y_d + 0.12,
            2.28,
            0.90,
            [
                (title, 11.5, True, col, 4),
                (desc, 10, False, CHARCOAL, 0),
            ],
        )
        y_d += 1.28

    set_notes(
        s6,
        """[Speaker: Ghanibhuti Gogoi | ~58 seconds total (~21 s speech + 37 s video playback)]

Here's a 37-second live demo showing real life and VR side by side: first rotating the sofa, then sweeping gaze across all three cushions in one sentence to recolor each part independently. Let's play it!

[PLAY EMBEDDED VIDEO — 37 seconds]

Every cushion was bound automatically in one sentence and updated live with zero script reloads. Now let's see how we evaluated GazeVoice.""",
    )

    # =========================================================================
    # SLIDE 7 — IV. EVALUATION (Sustained user title, half the text!)
    # =========================================================================
    s7 = new_slide("IV. Evaluation", 7)

    eval_cols = [
        (
            "132",
            "Live Unity 6 A/B Trials",
            "1. Controlled Benchmarks",
            ["• Automated, zero human retries", "• Focus Grounding (n = 22)", "• Roslyn Speed (n = 50)", "• Refiner Quality + Renders (n = 60)"],
            NAVY,
            BG_BLUE,
        ),
        (
            "63 + 509",
            "Logs & Gaze Frames",
            "2. Desktop Diagnostics",
            ["• 63 real desktop session logs", "• Isolates STT vs. LLM/MCP cost", "• 509-frame webcam gaze CV", "• Blender modified-mesh check"],
            TEAL,
            BG_TEAL,
        ),
        (
            "N = 12",
            "VR Study Participants",
            "3. Hands-On User Study",
            ["• 7 Unity users + 5 novices", "• Usability & comfort (0–5)", "• HUD clarity & manual compare", "• Open-ended UX interviews"],
            GOLD,
            BG_GOLD,
        ),
    ]
    x_e = 0.38
    w_e = 2.94
    for big, sub, head, pts, col, fill in eval_cols:
        add_card(s7, x_e, 1.28, w_e, 3.68, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, border_pt=1.0)
        add_card(s7, x_e + 0.14, 1.42, w_e - 0.28, 1.02, fill_rgb=fill, border_rgb=col, border_pt=1.0)
        add_textbox(
            s7,
            x_e + 0.18,
            1.46,
            w_e - 0.36,
            0.94,
            [
                (big, 23, True, col, 2),
                (sub, 10.5, True, CHARCOAL, 0),
            ],
            align=PP_ALIGN.CENTER,
            valign=MSO_ANCHOR.MIDDLE,
        )
        add_textbox(
            s7,
            x_e + 0.16,
            2.58,
            w_e - 0.32,
            2.26,
            [(head, 12, True, col, 8)] + [(pt, 10.8, False, SLATE, 6) for pt in pts],
        )
        x_e += w_e + 0.21

    set_notes(
        s7,
        """[Speaker: Ghanibhuti Gogoi | ~28 seconds]

We evaluated GazeVoice across three layers: 132 automated live Unity 6 A/B trials with zero retries; 63 real desktop logs plus 509 webcam calibration frames to pinpoint bottlenecks; and a hands-on VR user study with 12 participants — seven with Unity experience and five novices. Let's start with the engineering benchmarks.""",
    )

    # =========================================================================
    # SLIDE 8 — ENGINEERING RESULTS: ACCURACY & SPEED (Ultra-clean paired charts)
    # =========================================================================
    s8 = new_slide("Engineering Results: Grounding Safety & 3.0× Speedup", 8)

    # Left: Bold focus grounding bar chart
    add_picture_fit(s8, AB_1244 / "fig10_ab_focus_grounding.png", 0.36, 1.24, 4.46, 2.74)
    add_card(s8, 0.36, 4.10, 4.46, 0.92, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s8,
        0.54,
        4.16,
        4.18,
        0.80,
        [
            ("80% Silent Wrong Edits → 0%", 13, True, DARK_GREEN, 3),
            ("100% target accuracy on 3 duplicate Pillars; 100% safe refusal on empty gaze.", 10.2, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    # Right: Brand-new ultra-simple Roslyn vs Reload bar chart
    add_picture_fit(s8, FIG_DIR / "slide_fig_speed_simple.png", 5.02, 1.24, 4.60, 2.74)
    add_card(s8, 5.02, 4.10, 4.60, 0.92, fill_rgb=BG_BLUE, border_rgb=NAVY, accent_rgb=NAVY, border_pt=0.9)
    add_textbox(
        s8,
        5.20,
        4.16,
        4.32,
        0.80,
        [
            ("3.0× Faster Per Scene Edit", 13, True, DARK_NAVY, 3),
            ("Roslyn C# runs in 2.47 s vs. 7.51 s script reloads — saving ~27 s per 5 edits.", 10.2, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s8,
        """[Speaker: Ghanibhuti Gogoi | ~45 seconds — Handoff to Chen Siqi]

Here are two standout live Unity 6 results.

On the left, on three identically named pillars with stale selection, selection-only failed every trial and silently edited the wrong pillar 80% of the time. Gaze grounding lifted accuracy to 100% with zero wrong edits, and cleanly refused 100% of empty-gaze commands.

On the right, across 25 Unity edits, Roslyn C# runs in 2.47 seconds median versus 7.51 seconds for script reloads — 3 times faster, saving ~27 seconds every five edits. Now back to Siqi for Refiner quality and our user study.""",
    )

    # =========================================================================
    # SLIDE 9 — REFINER VISUAL PROOF & DIAGNOSTICS (Zoomed 4-pair renders + clean stats!)
    # =========================================================================
    s9 = new_slide("Refiner Visual Proof & System Bottlenecks", 9)

    # Left: Big zoomed 2x2 live Unity render gallery!
    add_picture_fit(s9, FIG_DIR / "slide_fig_refiner_4pairs.png", 0.34, 1.22, 5.82, 3.82)

    # Right top: Refiner quality summary card
    add_card(s9, 6.32, 1.24, 3.30, 1.78, fill_rgb=BG_BLUE, border_rgb=NAVY, accent_rgb=NAVY, border_pt=1.0)
    add_textbox(
        s9,
        6.48,
        1.32,
        3.04,
        1.62,
        [
            ("Two-Stage Refiner Gains", 12, True, DARK_NAVY, 6),
            ("• Quality:  91.3 → 94.1 / 100", 11, True, CHARCOAL, 4),
            ("• Geometry:  +3.8 / 20  (+69% tris)", 10.5, False, SLATE, 4),
            ("• Stage-1 Cost:  only +3.0 s", 10.5, False, SLATE, 4),
            ("• Fixes spatial bugs (floor → desk)", 10.5, True, DARK_GREEN, 0),
        ],
    )

    # Right bottom: Distilled Desktop Diagnostics card (replaces cramped 6-subplot Slide 10!)
    add_card(s9, 6.32, 3.16, 3.30, 1.86, fill_rgb=BG_GOLD, border_rgb=WARM_GOLD, accent_rgb=GOLD, border_pt=1.0)
    add_textbox(
        s9,
        6.48,
        3.24,
        3.04,
        1.70,
        [
            ("Desktop Diagnostics (63 Logs)", 12, True, GOLD, 6),
            ("• Local Whisper STT:  1.2 s (fast)", 10.5, False, CHARCOAL, 4),
            ("• LLM + MCP Rounds:  10.6 s / tool", 10.8, True, CRIMSON, 4),
            ("• Webcam Gaze:  30% → 16% error", 10.5, False, CHARCOAL, 4),
            ("  (Fine VR targeting uses OpenXR)", 9.8, False, SLATE, 0),
        ],
    )

    set_notes(
        s9,
        """[Speaker: Chen Siqi | ~45 seconds]

Thanks, Ghanibhuti! Looking at these live Unity renders on the left, our Stage-1 Refiner clearly earns its three-second cost: on the Computer Desk, omitting it dropped the monitor on the floor, while with it both monitor and keyboard sit cleanly on top — alongside armrests on the armchair, contoured wood on the table, and a curved street lamp, raising quality from 91.3 to 94.1.

On the bottom right, desktop logs show Whisper takes just 1.2 seconds while LLM tool calls dominate wait time at 10.6 seconds per tool, and webcam gaze reaches 16% error while VR uses OpenXR.""",
    )

    # =========================================================================
    # SLIDE 10 — USER STUDY: HIGH USABILITY & LOW VR BURDEN (Sustained user title!)
    # =========================================================================
    s10 = new_slide("User Study: High Usability & Low VR Burden", 10)

    add_picture_fit(s10, FIG_DIR / "fig12_user_survey_ratings.png", 0.42, 1.18, 9.16, 3.24)

    # 3 super-clean, 2-line KPI pills
    user_pills = [
        ("4.55 / 5  Easy to Use", "100% rated ≥ 4.0  •  0.57 learning curve", NAVY, BG_BLUE),
        ("0.92 vs. 1.61  Discomfort", "43% lower than past VR  •  0.95 burden", GREEN, BG_GREEN),
        ("Novices Match Experts", "Ease: 4.48 vs. 4.60 (n = 5 vs. n = 7)", GOLD, BG_GOLD),
    ]
    x_u = 0.38
    w_u = 2.94
    for head, sub, col, fill in user_pills:
        add_card(s10, x_u, 4.48, w_u, 0.58, fill_rgb=fill, border_rgb=col, accent_rgb=col, border_pt=0.9)
        add_textbox(
            s10,
            x_u + 0.14,
            4.50,
            w_u - 0.20,
            0.54,
            [
                (head, 11, True, col, 1),
                (sub, 9.5, False, CHARCOAL, 0),
            ],
            valign=MSO_ANCHOR.MIDDLE,
        )
        x_u += w_u + 0.21

    set_notes(
        s10,
        """[Speaker: Chen Siqi | ~40 seconds]

Next, let's see how 12 real users rated GazeVoice in VR — seven with Unity experience and five novices.

On the left, ease of use averaged 4.55 out of 5 with everyone rating 4.0 or higher, and learning curve stayed tiny at 0.57 — with novices matching experts on ease and integration.

On the right, overall burden averaged 0.95, and current VR discomfort dropped to 0.92 — 43% lower than participants' past VR baseline of 1.61, with one motion-sensitive outlier, P4, shown transparently.""",
    )

    # =========================================================================
    # SLIDE 11 — USER STUDY: WHAT WORKED & WHERE USERS STRUGGLED (Sustained title!)
    # =========================================================================
    s11 = new_slide("User Study: What Worked & Where Users Struggled", 11)

    add_picture_fit(s11, FIG_DIR / "fig13_user_qualitative_themes.png", 0.46, 1.18, 9.08, 2.92)

    # 2 clean single-quote cards (half the previous text!)
    add_card(s11, 0.38, 4.18, 4.52, 0.88, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s11,
        0.54,
        4.22,
        4.28,
        0.80,
        [
            ("What Users Loved  (12/12 HUD  •  7/7 Prefer VR)", 10.8, True, DARK_GREEN, 3),
            ("“Better than manual scene making as you can experience the scene in real time.” (P1)", 10, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    add_card(s11, 5.10, 4.18, 4.52, 0.88, fill_rgb=BG_GOLD, border_rgb=WARM_GOLD, accent_rgb=CRIMSON, border_pt=0.9)
    add_textbox(
        s11,
        5.26,
        4.22,
        4.28,
        0.80,
        [
            ("Top Requests  (50% Wait UI  •  50% Prompts)", 10.8, True, CRIMSON, 3),
            ("“Add a progress bar while waiting, plus example prompts for size & RGB.” (P5, P7)", 10, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s11,
        """[Speaker: Chen Siqi | ~36 seconds]

Open-ended comments reinforced this. All 12 participants found the HUD status cues clear, and all seven Unity users preferred GazeVoice over manual editing for live VR prototyping.

Two clear improvement requests stood out: half of users asked for a progress bar during LLM waits, and half suggested prompt hints for dimensions and colors to avoid vague edits, plus fixing occasional STT slips like green versus grey.""",
    )

    # =========================================================================
    # SLIDE 12 — V. REFLECTION (Sustained user title, crisp & scannable!)
    # =========================================================================
    s12 = new_slide("V. Reflection", 12)

    # Left: 3 crisp next-step cards
    add_card(s12, 0.38, 1.24, 4.46, 3.80, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, accent_rgb=CRIMSON, border_pt=1.0)
    add_textbox(
        s12,
        0.56,
        1.34,
        4.14,
        0.34,
        [("Limitations & Next Steps", 13.5, True, CRIMSON, 0)],
    )
    limits = [
        ("1. Cut Wait Anxiety (10.6 s/tool)", "Add streaming progress HUD + faster local/edge models."),
        ("2. Smarter Prompts & STT", "On-HUD size/color hints + 3D vocabulary bias for Whisper."),
        ("3. Larger Controlled Study", "Expand beyond N = 12 to timed Voice+Gaze vs. Manual trials."),
    ]
    y_l = 1.80
    for head, body in limits:
        add_card(s12, 0.58, y_l, 4.08, 0.94, fill_rgb=BG_SLATE, border_rgb=BORDER_LIGHT, border_pt=0.7)
        add_textbox(
            s12,
            0.70,
            y_l + 0.10,
            3.84,
            0.76,
            [
                (head, 11.5, True, CHARCOAL, 3),
                (body, 10.2, False, SLATE, 0),
            ],
            valign=MSO_ANCHOR.MIDDLE,
        )
        y_l += 1.06

    # Right: Three Takeaways
    add_card(s12, 5.04, 1.24, 4.58, 3.80, fill_rgb=BG_BLUE, border_rgb=NAVY, border_pt=1.2)
    add_textbox(
        s12,
        5.22,
        1.34,
        4.22,
        0.34,
        [("Three Takeaways", 13.5, True, DARK_NAVY, 0)],
    )
    takeaways = [
        ("1", "Gaze solves “this” and “here”.", "Silent wrong edits dropped 80% → 0% (100% accuracy).", GREEN),
        ("2", "Engineering makes AI live.", "3.0× faster Roslyn C#, Refiner (+3.8), and VRKeep.", NAVY),
        ("3", "Users want natural 3D editing.", "4.55 / 5 ease of use, 0.95 burden, 7/7 Unity users prefer VR.", GOLD),
    ]
    y_tk = 1.80
    for num, head, body, col in takeaways:
        add_card(s12, 5.20, y_tk, 4.26, 0.94, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, border_pt=0.8)
        badge = s12.shapes.add_shape(MSO_SHAPE.OVAL, Inches(5.32), Inches(y_tk + 0.27), Inches(0.40), Inches(0.40))
        badge.fill.solid()
        badge.fill.fore_color.rgb = col
        badge.line.fill.background()
        btf = badge.text_frame
        btf.vertical_anchor = MSO_ANCHOR.MIDDLE
        btf.margin_left = btf.margin_right = btf.margin_top = btf.margin_bottom = 0
        bp = btf.paragraphs[0]
        bp.alignment = PP_ALIGN.CENTER
        br = bp.add_run()
        br.text = num
        br.font.name = FONT_FAMILY
        br.font.size = Pt(12.5)
        br.font.bold = True
        br.font.color.rgb = WHITE

        add_textbox(
            s12,
            5.82,
            y_tk + 0.10,
            3.56,
            0.76,
            [
                (head, 11.5, True, col, 3),
                (body, 10.2, False, SLATE, 0),
            ],
            valign=MSO_ANCHOR.MIDDLE,
        )
        y_tk += 1.06

    set_notes(
        s12,
        """[Speaker: Chen Siqi | ~40 seconds]

To wrap up, our top next steps are adding a streaming progress HUD with faster models, on-HUD prompt hints with 3D speech biasing, and a larger timed study comparing Voice+Gaze against manual editing.

Three takeaways to leave you with: gaze solves "this and here," cutting silent wrong edits from 80% to zero; Roslyn C#, our Refiner, and VRKeep make AI feel truly live; and users rated ease of use at 4.55 out of 5. Thank you — we'd love to take your questions!""",
    )

    prs.save(str(OUT_PATH))

    # Print exact word-count & per-speaker timing audit (accounting for 37 s embedded demo video!)
    total_words = 0
    speaker_words: dict[str, int] = {"Ghanibhuti Gogoi": 0, "Chen Siqi": 0}
    print(f"Saved: {OUT_PATH} ({len(prs.slides)} slides)")
    for idx, sl in enumerate(prs.slides, 1):
        txt = sl.notes_slide.notes_text_frame.text.strip()
        first_line = txt.splitlines()[0] if txt else ""
        speaker = "Ghanibhuti Gogoi" if first_line.startswith("[Speaker: Ghanibhuti") else "Chen Siqi"
        lines = [ln for ln in txt.splitlines() if not ln.startswith("[Speaker:") and not ln.startswith("[PLAY")]
        words = len(" ".join(lines).split())
        total_words += words
        speaker_words[speaker] += words
        extra = 37 if idx == 6 else 0
        est_sec = round(words / 140 * 60) + extra
        tag = " (+37s video)" if extra else ""
        print(f"  Slide {idx:2d} [{speaker:16s}]: {words:3d} spoken words (~{est_sec:2d} s{tag})")
    total_min = total_words / 140.0 + 37.0 / 60.0
    print(f"Total spoken words: {total_words} (~{total_words/140:.1f} min speech + 0.6 min video = {total_min:.1f} min total)")
    ghani_min = speaker_words["Ghanibhuti Gogoi"] / 140.0 + 37.0 / 60.0
    siqi_min = speaker_words["Chen Siqi"] / 140.0
    print(f"  Ghanibhuti Gogoi: {speaker_words['Ghanibhuti Gogoi']:4d} words + 37s video (~{ghani_min:.1f} min, {ghani_min/total_min*100:.1f}%)")
    print(f"  Chen Siqi       : {speaker_words['Chen Siqi']:4d} words (~{siqi_min:.1f} min, {siqi_min/total_min*100:.1f}%)")


if __name__ == "__main__":
    build_deck()
