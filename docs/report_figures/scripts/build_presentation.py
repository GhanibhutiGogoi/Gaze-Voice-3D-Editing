#!/usr/bin/env python3
"""Build the AIAA4435 GazeVoice 10-minute presentation from the course template.

Preserves the template's exact theme, 16:9 slide geometry, Slide 1 university logo,
and HKUST blue-gold gradient accent divider bar on every content slide.
Writes natural, humanized presenter notes on every slide (~1,380 words ≈ 9.5–10 min).

Output:
  docs/GazeVoice_AIAA4435_Presentation.pptx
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
from lxml import etree

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_PATH = ROOT / "docs/AIAA_4220_Paper_Presentation_Template_10min_Student_Copy.pptx"
OUT_PATH = ROOT / "docs/GazeVoice_AIAA4435_Presentation.pptx"

FIG_DIR = ROOT / "docs/report_figures"
AB_1244 = FIG_DIR / "live_ab_outputs/20261129-124425"
AB_1413 = FIG_DIR / "live_ab_outputs/20261129-141329"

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
SLATE = RGBColor(0x37, 0x41, 0x51)
MUTED = RGBColor(0x6B, 0x72, 0x80)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

BG_BLUE = RGBColor(0xEF, 0xF5, 0xFF)
BG_GOLD = RGBColor(0xFE, 0xF7, 0xE6)
BG_GREEN = RGBColor(0xEC, 0xFD, 0xF5)
BG_RED = RGBColor(0xFE, 0xF2, 0xF2)
BG_SLATE = RGBColor(0xF8, 0xFA, 0xFC)
BORDER_LIGHT = RGBColor(0xCB, 0xD5, 0xE1)

FONT_FAMILY = "Arial"


def delete_slide(prs: Presentation, index: int) -> None:
    """Safely remove slide at index from a python-pptx Presentation."""
    sldIdLst = prs.slides._sldIdLst
    sldId = sldIdLst[index]
    rId = sldId.rId
    prs.part.drop_rel(rId)
    sldIdLst.remove(sldId)


def clear_body_placeholder(slide) -> None:
    """Remove unused default body placeholder so custom clean layouts never collide."""
    for sh in list(slide.shapes):
        if sh.is_placeholder and sh.placeholder_format.idx == 1:
            sp = sh._element
            sp.getparent().remove(sp)


def set_slide_title(slide, title_text: str) -> None:
    """Style the slide title consistently with the template."""
    title_ph = None
    for sh in slide.shapes:
        if sh.is_placeholder and sh.placeholder_format.idx == 0:
            title_ph = sh
            break
    if title_ph is None:
        title_ph = slide.shapes.add_textbox(Inches(0.36), Inches(0.38), Inches(9.28), Inches(0.58))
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
    """Update slide number placeholder or create one in the exact template corner."""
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


def add_footer(slide, text: str = "GazeVoice  •  AIAA4435 (L01) Interactive AI Systems") -> None:
    tb = slide.shapes.add_textbox(Inches(0.38), Inches(5.20), Inches(6.5), Inches(0.28))
    tf = tb.text_frame
    tf.margin_left = 0
    tf.margin_top = 0
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = text
    r.font.name = FONT_FAMILY
    r.font.size = Pt(9)
    r.font.color.rgb = MUTED


def set_notes(slide, script: str) -> None:
    notes_slide = slide.notes_slide
    tf = notes_slide.notes_text_frame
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
) -> object:
    """Add a clean rounded card with optional crisp left accent stripe."""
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
    paragraphs: list[tuple[str, int, bool, RGBColor, int]] | None = None,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
) -> object:
    """Add a text box with styled paragraphs: (text, pt, bold, color, space_after_pt)."""
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.06)
    tf.margin_right = Inches(0.06)
    tf.margin_top = Inches(0.04)
    tf.margin_bottom = Inches(0.04)
    if paragraphs:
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


def add_rich_bullets(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    items: list[tuple[str, str]],
    lead_color: RGBColor = DARK_NAVY,
    body_color: RGBColor = SLATE,
    size: int = 11,
    space_after: int = 5,
    bullet_char: str = "• ",
) -> object:
    """Add bullets with a bold lead phrase followed by regular explanatory text."""
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    for idx, (lead, body) in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after)
        r0 = p.add_run()
        r0.text = bullet_char + lead
        r0.font.name = FONT_FAMILY
        r0.font.size = Pt(size)
        r0.font.bold = True
        r0.font.color.rgb = lead_color
        if body:
            r1 = p.add_run()
            r1.text = body
            r1.font.name = FONT_FAMILY
            r1.font.size = Pt(size)
            r1.font.bold = False
            r1.font.color.rgb = body_color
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
    """Place an image inside (box_left, box_top, box_w, box_h) preserving exact aspect ratio."""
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


def add_kpi_badge(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    big_num: str,
    label: str,
    fill_rgb: RGBColor,
    border_rgb: RGBColor,
    num_rgb: RGBColor,
) -> None:
    add_card(slide, left, top, width, height, fill_rgb=fill_rgb, border_rgb=border_rgb, border_pt=1.1)
    add_textbox(
        slide,
        left + 0.05,
        top + 0.04,
        width - 0.10,
        height - 0.08,
        [
            (big_num, 15.5, True, num_rgb, 2),
            (label, 8.8, False, SLATE, 0),
        ],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )


def clone_divider_to_slide(slide, divider_xml) -> None:
    """Append a deep copy of the template's HKUST blue-gold gradient divider bar."""
    new_el = copy.deepcopy(divider_xml)
    slide.shapes._spTree.append(new_el)


def build_deck() -> None:
    prs = Presentation(str(TEMPLATE_PATH))

    # Capture the template's HKUST blue-gold gradient divider bar from Slide 3 (index 2)
    divider_xml = None
    for sh in prs.slides[2].shapes:
        if sh.shape_type == 1:  # AUTO_SHAPE
            divider_xml = copy.deepcopy(sh._element)
            break
    assert divider_xml is not None, "Could not find gradient divider bar in template!"

    # Remove template Slides 2..10 (indices 9 down to 1), keeping Slide 1 with university logo
    for idx in range(len(prs.slides) - 1, 0, -1):
        delete_slide(prs, idx)

    content_layout = prs.slide_layouts[2]  # TITLE_AND_BODY

    def new_content_slide(title: str, slide_num: int):
        s = prs.slides.add_slide(content_layout)
        clear_body_placeholder(s)
        set_slide_title(s, title)
        clone_divider_to_slide(s, divider_xml)
        set_slide_number(s, slide_num)
        add_footer(s)
        return s

    # =========================================================================
    # SLIDE 1 — TITLE SLIDE
    # =========================================================================
    s1 = prs.slides[0]
    for sh in s1.shapes:
        if sh.is_placeholder and sh.placeholder_format.idx == 0:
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
            r2.font.bold = False
            r2.font.color.rgb = CHARCOAL

        elif sh.is_placeholder and sh.placeholder_format.idx == 1:
            sh.left = Inches(0.42)
            sh.top = Inches(3.22)
            sh.width = Inches(9.16)
            sh.height = Inches(1.55)
            tf = sh.text_frame
            tf.clear()
            tf.word_wrap = True

            p1 = tf.paragraphs[0]
            p1.alignment = PP_ALIGN.LEFT
            p1.space_after = Pt(6)
            r1 = p1.add_run()
            r1.text = "Ghanibhuti Gogoi  &  Chen Siqi"
            r1.font.name = FONT_FAMILY
            r1.font.size = Pt(17)
            r1.font.bold = True
            r1.font.color.rgb = NAVY

            p2 = tf.add_paragraph()
            p2.alignment = PP_ALIGN.LEFT
            p2.space_after = Pt(6)
            r2 = p2.add_run()
            r2.text = "AIAA4435 (L01) — Interactive AI Systems: Design & Implementation"
            r2.font.name = FONT_FAMILY
            r2.font.size = Pt(13)
            r2.font.color.rgb = SLATE

            p3 = tf.add_paragraph()
            p3.alignment = PP_ALIGN.LEFT
            r3 = p3.add_run()
            r3.text = "Cross-Host System: Blender Desktop  •  Unity Desktop  •  Unity VR (Meta Quest Pro)"
            r3.font.name = FONT_FAMILY
            r3.font.size = Pt(11.5)
            r3.font.color.rgb = GOLD

    # Add HKUST gradient divider on Slide 1 cleanly between title and subtitle
    d1 = copy.deepcopy(divider_xml)
    for off in d1.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}off"):
        off.set("y", str(int(Inches(2.96))))
    s1.shapes._spTree.append(d1)
    set_slide_number(s1, 1)

    set_notes(
        s1,
        """[Speaker: Chen Siqi | ~30 seconds]

Hi everyone! I'm Chen Siqi, and together with Ghanibhuti Gogoi, we're excited to present GazeVoice — our multimodal gaze- and voice-guided 3D scene editing system for AIAA4435.

Our goal is simple: what if editing a 3D scene felt as natural as looking at an object and telling a teammate what to change — across Blender, Unity Desktop, and VR? Let's start with why that's still surprisingly hard today.""",
    )

    # =========================================================================
    # SLIDE 2 — PROBLEM & MOTIVATION
    # =========================================================================
    s2 = new_content_slide("Why Pure Text Prompts Break Down in 3D Editing", 2)

    # Left side: 3 crisp problem cards
    problems = [
        (
            "1. Spatial Ambiguity (\"this\", \"here\", \"that pillar\")",
            "3D scenes have dozens of unnamed or identically named objects. Text-only LLMs guess blindly or force you to read hierarchy paths.",
            CRIMSON,
            BG_RED,
        ),
        (
            "2. Stale Selections Cause Silent Mistakes",
            "Even if you click one object and glance at another, selection-only agents silently edit the wrong object without warning.",
            GOLD,
            BG_GOLD,
        ),
        (
            "3. Broken Flow in Desktop & VR",
            "Switching out of the viewport to type in a chat box breaks immersion — and in Unity VR, Play-mode edits vanish when you stop playing.",
            NAVY,
            BG_BLUE,
        ),
    ]
    y_cur = 1.24
    for heading, desc, acc, fill in problems:
        add_card(s2, 0.38, y_cur, 5.25, 1.15, fill_rgb=fill, border_rgb=BORDER_LIGHT, accent_rgb=acc)
        add_textbox(
            s2,
            0.54,
            y_cur + 0.08,
            4.98,
            1.00,
            [
                (heading, 12.5, True, CHARCOAL, 3),
                (desc, 10.5, False, SLATE, 0),
            ],
        )
        y_cur += 1.28

    # Right side: Concrete motivating scenario card
    add_card(s2, 5.86, 1.24, 3.76, 3.71, fill_rgb=WHITE, border_rgb=NAVY, border_pt=1.3)
    add_card(s2, 5.86, 1.24, 3.76, 0.46, fill_rgb=DARK_NAVY, border_rgb=DARK_NAVY, border_pt=0.5)
    add_textbox(
        s2,
        5.96,
        1.27,
        3.56,
        0.38,
        [("A Real 3D Editing Moment", 12, True, WHITE, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )
    add_card(s2, 6.06, 1.84, 3.36, 0.64, fill_rgb=BG_BLUE, border_rgb=NAVY, border_pt=0.8)
    add_textbox(
        s2,
        6.14,
        1.88,
        3.20,
        0.56,
        [
            ("User speaks while looking at the scene:", 9.5, False, MUTED, 2),
            ("\"Make this taller and put a lamp here.\"", 12, True, DARK_NAVY, 0),
        ],
        align=PP_ALIGN.CENTER,
    )
    add_rich_bullets(
        s2,
        6.04,
        2.62,
        3.40,
        2.22,
        [
            ("Without Gaze: ", "Which object is \"this\"? Where in 3D space is \"here\"?"),
            ("With Stale Click: ", "Edits the previously selected pillar instead (80% wrong edits in our A/B test)."),
            ("With GazeVoice: ", "Captures gaze targets during \"this\" and \"here\", disambiguates by Instance ID + 3D world point, and executes live."),
        ],
        lead_color=CHARCOAL,
        body_color=SLATE,
        size=10.5,
        space_after=8,
    )

    set_notes(
        s2,
        """[Speaker: Chen Siqi | ~45 seconds — Handoff to Ghanibhuti Gogoi]

Anyone who has edited a scene in Blender or Unity knows how slow manual clicking and menu hunting can be. Text-only AI tools try to help, but they hit three walls in 3D space.

First, natural speech relies on pointing words like "make this taller" or "put a lamp here" — without gaze, a text model can't tell which identical pillar you mean. Second, falling back to stale selections silently edits the wrong object. Third, typing in a chat box breaks immersion, especially in VR where Unity normally erases Play-mode edits on exit.

Now I'll hand it over to Ghanibhuti to walk through our solution, architecture, and core engineering benchmarks.""",
    )

    # =========================================================================
    # SLIDE 3 — OUR SOLUTION & THREE CONTRIBUTIONS
    # =========================================================================
    s3 = new_content_slide("Our Solution: Zero-Chat, Gaze-Grounded 3D Editing", 3)

    # Top value prop banner
    add_card(s3, 0.38, 1.22, 9.24, 0.50, fill_rgb=BG_BLUE, border_rgb=NAVY, border_pt=1.0)
    add_textbox(
        s3,
        0.50,
        1.26,
        9.00,
        0.42,
        [("Look at what you mean. Speak what you want. Edit live inside the scene — no chat typing required.", 12.5, True, DARK_NAVY, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    # Three contribution pillar cards
    pillars = [
        (
            "1. Deictic Gaze Grounding",
            "100% Accuracy",
            GREEN,
            BG_GREEN,
            [
                ("Speech-Gaze Sync: ", "Aligns gaze targets in a [-0.6, +0.2] s window around \"this\" / \"here\"."),
                ("Safe Disambiguation: ", "Uses unique Instance IDs + 3D coordinates; refuses cleanly when gaze is missing."),
                ("Impact: ", "Cuts silent wrong-object edits from 80% down to 0%."),
            ],
        ),
        (
            "2. Fast Refiner + Roslyn C#",
            "3.0× Faster Edits",
            NAVY,
            BG_BLUE,
            [
                ("Two-Stage Brain: ", "Stage-1 Refiner turns casual speech into clean 3D specs (+3.8/20 geometry)."),
                ("No Domain Reloads: ", "Out-of-process Roslyn C# executes edits in 2.47 s vs. 7.51 s script reloads."),
                ("Instant Control: ", "Dedicated speech thread supports live \"stop\" preemption."),
            ],
        ),
        (
            "3. Three Live 3D Hosts",
            "Blender • Unity • VR",
            GOLD,
            BG_GOLD,
            [
                ("Shared Local Core: ", "One Python control plane powers Blender, Unity Desktop, and Quest Pro VR."),
                ("VR Play Persistence: ", "GazeVoiceVRKeep snapshots Play-mode edits so nothing is lost on exit."),
                ("Low Friction UX: ", "Rated 4.55/5 easy to use with 0.95/5 burden (N = 12 users)."),
            ],
        ),
    ]

    x_pos = 0.38
    card_w = 2.94
    for title, badge, col, fill, bullets in pillars:
        add_card(s3, x_pos, 1.84, card_w, 2.72, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, border_pt=1.0)
        # Header badge inside card
        add_card(s3, x_pos + 0.12, 1.94, card_w - 0.24, 0.56, fill_rgb=fill, border_rgb=col, border_pt=0.9)
        add_textbox(
            s3,
            x_pos + 0.16,
            1.96,
            card_w - 0.32,
            0.52,
            [
                (title, 11, True, CHARCOAL, 1),
                (badge, 10.5, True, col, 0),
            ],
            align=PP_ALIGN.CENTER,
            valign=MSO_ANCHOR.MIDDLE,
        )
        add_rich_bullets(
            s3,
            x_pos + 0.10,
            2.58,
            card_w - 0.20,
            1.92,
            bullets,
            lead_color=CHARCOAL,
            body_color=SLATE,
            size=9.5,
            space_after=5,
        )
        x_pos += card_w + 0.21

    # Bottom engineering scale strip
    add_card(s3, 0.38, 4.68, 9.24, 0.38, fill_rgb=BG_SLATE, border_rgb=BORDER_LIGHT, border_pt=0.8)
    add_textbox(
        s3,
        0.44,
        4.70,
        9.12,
        0.34,
        [("System Scale:  22,470 LOC  •  2,196 Tests (52 Modules)  •  132 Live Unity 6 A/B Trials  •  N = 12 User Study", 9.6, True, SLATE, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s3,
        """[Speaker: Ghanibhuti Gogoi | ~46 seconds]

Thanks, Siqi! So that's what led us to build GazeVoice: look at what you mean, say what you want, and watch the 3D scene update live without ever opening a chat window.

Our system centers on three contributions. First, deictic gaze grounding synchronizes your eyes with your spoken words, lifting target accuracy to 100% and cutting silent wrong-object edits down to zero. Second, our two-stage Refiner improves 3D geometry while an out-of-process Roslyn C# runner executes Unity edits three times faster than normal script reloads. Third, one unified local core powers Blender, Unity Desktop, and Quest Pro VR — complete with Play-mode persistence so VR edits stay saved.""",
    )

    # =========================================================================
    # SLIDE 4 — SYSTEM ARCHITECTURE
    # =========================================================================
    s4 = new_content_slide("System Architecture: Shared Core, Three Host Bridges", 4)

    # Left: fig01_system_architecture.png
    add_picture_fit(s4, FIG_DIR / "fig01_system_architecture.png", 0.34, 1.24, 6.45, 3.74)

    # Right: 3 stacked architectural callouts
    arch_cards = [
        (
            "1. Multimodal Capture",
            "Local faster-whisper STT + webcam Ridge gaze (desktop) or OpenXR eye rays (VR) — all running locally on 127.0.0.1.",
            NAVY,
            BG_BLUE,
        ),
        (
            "2. Two-Stage Agent Core",
            "Focus-aware prompt assembly → Stage-1 Refiner (optional) → Stage-2 Editor LLM executing typed MCP scene tools.",
            GOLD,
            BG_GOLD,
        ),
        (
            "3. Host-Specific Bridges",
            "Thin, pluggable TCP/HTTP bridges translate edits cleanly into Blender Python, Unity Roslyn C#, or Quest Pro VR.",
            GREEN,
            BG_GREEN,
        ),
    ]
    y_c = 1.26
    for h, b, col, fill in arch_cards:
        add_card(s4, 6.94, y_c, 2.68, 1.15, fill_rgb=fill, border_rgb=BORDER_LIGHT, accent_rgb=col)
        add_textbox(
            s4,
            7.08,
            y_c + 0.08,
            2.46,
            1.00,
            [
                (h, 11, True, CHARCOAL, 3),
                (b, 9.5, False, SLATE, 0),
            ],
        )
        y_c += 1.27

    set_notes(
        s4,
        """[Speaker: Ghanibhuti Gogoi | ~46 seconds]

Here's how everything is wired together under the hood. We structured GazeVoice into three modular tiers running locally on 127.0.0.1 so sensor streaming has zero extra network hops.

At the top, the multimodal capture layer runs local faster-whisper speech-to-text alongside calibrated webcam gaze on desktop or native OpenXR eye rays in VR. In the middle, our shared agent core pairs your speech with the grounded 3D target, optionally expands casual phrasing through a fast Stage-1 Refiner, and executes typed MCP scene tools via the Stage-2 Editor. At the bottom, thin host bridges connect cleanly to Blender, Unity Desktop, and Quest Pro VR.""",
    )

    # =========================================================================
    # SLIDE 5 — THREE HOSTS: BLENDER, UNITY DESKTOP & UNITY VR
    # =========================================================================
    s5 = new_content_slide("One Core, Three 3D Modalities: Blender, Unity & VR", 5)

    # Top: fig02_three_host_pipelines.png
    add_picture_fit(s5, FIG_DIR / "fig02_three_host_pipelines.png", 0.55, 1.16, 8.90, 2.95)

    # Bottom: 3 crisp host takeaway cards
    host_cards = [
        (
            "Blender Desktop",
            "Zero-disk Pictures staging + evaluated depsgraph raycasting (100% modified-mesh hit attribution).",
            NAVY,
            BG_BLUE,
        ),
        (
            "Unity Desktop",
            "Out-of-process Roslyn C# avoids domain reloads (3.0× faster) + ML-Agents RL integration.",
            TEAL,
            BG_SLATE,
        ),
        (
            "Unity VR (Quest Pro)",
            "Native OpenXR eye rays, in-headset status HUD, and GazeVoiceVRKeep Play-mode persistence.",
            GOLD,
            BG_GOLD,
        ),
    ]
    x_h = 0.38
    w_h = 2.94
    for title, desc, col, fill in host_cards:
        add_card(s5, x_h, 4.18, w_h, 0.88, fill_rgb=fill, border_rgb=col, accent_rgb=col, border_pt=0.9)
        add_textbox(
            s5,
            x_h + 0.14,
            4.22,
            w_h - 0.20,
            0.80,
            [
                (title, 10.8, True, col, 2),
                (desc, 9.2, False, SLATE, 0),
            ],
        )
        x_h += w_h + 0.21

    set_notes(
        s5,
        """[Speaker: Ghanibhuti Gogoi | ~48 seconds]

Even though all three hosts share the same voice and AI core, each 3D engine has different constraints, so we tailored grounding and execution to fit each host.

In Blender, evaluated dependency-graph raycasting attributes hits on modified meshes accurately — jumping from 8% raw attribution to 100% — alongside zero-disk Pictures staging. In Unity Desktop, our out-of-process Roslyn C# runner avoids slow script domain reloads and pairs with an ML-Agents bridge for reinforcement learning scenes. And in Unity VR on the Quest Pro, native OpenXR eye tracking drives an in-headset HUD while our VRKeep system replays Play-mode edits into the Editor so nothing disappears on exit.""",
    )

    # =========================================================================
    # SLIDE 6 — KEY TECHNICAL IDEA: MULTIMODAL GROUNDING & CONCURRENCY
    # =========================================================================
    s6 = new_content_slide("Key Technical Idea: Gaze–Speech Alignment & Concurrency", 6)

    # Left: fig03_signal_chain_timing.png
    add_picture_fit(s6, FIG_DIR / "fig03_signal_chain_timing.png", 0.34, 1.24, 6.28, 3.74)

    # Right: 3 crisp technical mechanism cards
    tech_cards = [
        (
            "Deictic Alignment Window",
            "Links each pointing word (\"this\", \"here\") to gaze samples inside [-0.6 s, +0.2 s] — supporting multi-target commands in one sentence.",
            NAVY,
            BG_BLUE,
        ),
        (
            "24-Ray Clarity Guard",
            "Casts a golden-angle ray patch around gaze. Only locks onto a target when winner margin ≥ 0.15; otherwise asks or safely refuses.",
            GREEN,
            BG_GREEN,
        ),
        (
            "3-Thread Preemption",
            "Speech, gaze polling, and LLM execution run concurrently — saying \"stop\" immediately aborts an edit without freezing the 3D UI.",
            GOLD,
            BG_GOLD,
        ),
    ]
    y_t = 1.26
    for title, desc, col, fill in tech_cards:
        add_card(s6, 6.78, y_t, 2.84, 1.15, fill_rgb=fill, border_rgb=BORDER_LIGHT, accent_rgb=col)
        add_textbox(
            s6,
            6.92,
            y_t + 0.08,
            2.62,
            1.00,
            [
                (title, 11, True, CHARCOAL, 3),
                (desc, 9.5, False, SLATE, 0),
            ],
        )
        y_t += 1.27

    set_notes(
        s6,
        """[Speaker: Ghanibhuti Gogoi | ~48 seconds]

The key technical idea behind GazeVoice is how we align eyes, speech, and execution in time.

When you say "move this over there," your eyes actually arrive at the target slightly before your voice speaks the word. So we continuously buffer timestamped gaze hits and sample the window from 0.6 seconds before to 0.2 seconds after each deictic word, handling multiple references in a single sentence.

On desktop, a 24-ray golden-angle patch checks whether one object clearly wins; if it's ambiguous, the system asks or refuses instead of guessing. And with three concurrent threads, saying "stop" cancels an active edit instantly. Now let's look at how we tested all of this.""",
    )

    # =========================================================================
    # SLIDE 7 — EVALUATION DESIGN
    # =========================================================================
    s7 = new_content_slide("Evaluation Design: Engineering Benchmarks & User Study", 7)

    eval_cols = [
        (
            "Layer 1: Live Unity 6 A/B",
            "132 Automated Trials",
            NAVY,
            BG_BLUE,
            [
                ("Controlled Setup: ", "Unity 6000.4.5f1, Bridge 0.3.5, DeepSeek Editor + Claude Haiku Refiner."),
                ("Zero Human Bias: ", "One-command scripted harness — no cherry-picking or manual retries."),
                ("3 Controlled Tests: ", "Focus Grounding (n=22), Roslyn C# vs. Reload (n=50), Refiner Quality + Renders (n=60)."),
            ],
        ),
        (
            "Layer 2: Telemetry & Ablation",
            "63 Logs  •  509 Frames",
            TEAL,
            BG_SLATE,
            [
                ("Pipeline Timing: ", "N = 63 real desktop runs (n = 44 full 3-stage spoken traces) isolating STT vs. LLM/MCP cost."),
                ("Gaze Ablation: ", "Strict leak-free Leave-One-Dot-Out CV on 509 calibration frames."),
                ("Mesh Grounding: ", "Modified-mesh raycast attribution benchmark in Blender."),
            ],
        ),
        (
            "Layer 3: VR User Study",
            "N = 12 Participants",
            GOLD,
            BG_GOLD,
            [
                ("Mixed Background: ", "7 Unity-experienced (≥20h / course) and 5 Unity novices; 100% had prior VR exposure."),
                ("Quantitative Scales: ", "Usability, learning curve, technical support, workload, and VR comfort (0–5 sliders)."),
                ("Qualitative UX: ", "Open-ended feedback on HUD clarity, pain points, and manual Unity comparison."),
            ],
        ),
    ]

    x_e = 0.38
    w_e = 2.94
    for title, sub, col, fill, bullets in eval_cols:
        add_card(s7, x_e, 1.24, w_e, 3.24, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, border_pt=1.0)
        add_card(s7, x_e + 0.10, 1.34, w_e - 0.20, 0.58, fill_rgb=fill, border_rgb=col, border_pt=0.9)
        add_textbox(
            s7,
            x_e + 0.14,
            1.36,
            w_e - 0.28,
            0.54,
            [
                (title, 11.2, True, CHARCOAL, 1),
                (sub, 10, True, col, 0),
            ],
            align=PP_ALIGN.CENTER,
            valign=MSO_ANCHOR.MIDDLE,
        )
        add_rich_bullets(
            s7,
            x_e + 0.10,
            2.02,
            w_e - 0.20,
            2.38,
            bullets,
            lead_color=CHARCOAL,
            body_color=SLATE,
            size=9.8,
            space_after=6,
        )
        x_e += w_e + 0.21

    add_card(s7, 0.38, 4.62, 9.24, 0.42, fill_rgb=BG_GREEN, border_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s7,
        0.44,
        4.65,
        9.12,
        0.36,
        [("Evaluation Principle: Pair reproducible live A/B benchmarks with honest feedback from both Unity experts and novices.", 9.8, True, DARK_GREEN, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s7,
        """[Speaker: Ghanibhuti Gogoi | ~40 seconds]

To test GazeVoice rigorously without relying on cherry-picked demos, we evaluated the system across three complementary layers.

First, we built a one-command automated A/B suite inside live Unity 6 — running 132 controlled trials with zero manual retries to test grounding, Roslyn C# speed, and our two-stage Refiner. Second, we analyzed 63 real desktop logs and 509 gaze calibration frames to pinpoint latency and tracking limits. Third, we ran a VR user study with 12 participants — seven with Unity experience and five novices — combining quantitative ratings with open-ended interviews. Let's start with the core engineering benchmarks.""",
    )

    # =========================================================================
    # SLIDE 8 — LIVE A/B RESULT 1: GROUNDING & ROSLYN C# SPEED
    # =========================================================================
    s8 = new_content_slide("Live Unity 6 A/B: Grounding Safety & 3.0× Execution Speedup", 8)

    # Left half: fig10_ab_focus_grounding.png + summary card
    add_picture_fit(s8, AB_1244 / "fig10_ab_focus_grounding.png", 0.36, 1.18, 4.42, 2.48)
    add_card(s8, 0.36, 3.74, 4.42, 1.32, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s8,
        0.52,
        3.80,
        4.18,
        1.20,
        [
            ("Exp 3: Duplicate-Name Grounding (3 \"Pillar\" Objects)", 10.5, True, DARK_GREEN, 3),
            ("• Selection Only (stale focus): 0% correct, 80% silent wrong-object edits.", 9.5, False, CHARCOAL, 2),
            ("• Gaze-Grounded (ID + Coords): 100% correct, 0% wrong edits.", 9.5, True, DARK_GREEN, 2),
            ("• Empty Gaze Safety Guard: 100% clean refusal (zero accidental edits).", 9.5, False, CHARCOAL, 0),
        ],
    )

    # Right half: fig09_ab_csharp_vs_reload.png + summary card
    add_picture_fit(s8, AB_1244 / "fig09_ab_csharp_vs_reload.png", 4.96, 1.24, 4.68, 2.36)
    add_card(s8, 4.96, 3.74, 4.68, 1.32, fill_rgb=BG_BLUE, border_rgb=NAVY, accent_rgb=NAVY, border_pt=0.9)
    add_textbox(
        s8,
        5.12,
        3.80,
        4.44,
        1.20,
        [
            ("Exp 2: Roslyn execute_csharp vs. Script Reload (n = 25 each)", 10.5, True, DARK_NAVY, 3),
            ("• Roslyn C# median: 2.47 s (p95: 3.49 s) — zero domain reload.", 9.5, True, DARK_NAVY, 2),
            ("• Script Reload median: 7.51 s (p95: 8.46 s, cold outlier 25.3 s).", 9.5, False, CHARCOAL, 2),
            ("• 3.0× faster per edit → saves ~26.7 s per 5-edit workflow.", 9.5, True, CHARCOAL, 0),
        ],
    )

    set_notes(
        s8,
        """[Speaker: Ghanibhuti Gogoi | ~60 seconds — Handoff to Chen Siqi]

Here are two standout results from our live Unity 6 A/B benchmarks.

On the left, we tested an ambiguous scene with three identically named "Pillar" objects where the wrong one is stale-selected. Selection-only failed every trial and silently edited the wrong pillar 80% of the time. With GazeVoice's Instance ID and coordinate grounding, accuracy jumped to 100% with zero wrong edits — and when gaze was absent, our safety guard refused cleanly 100% of the time.

On the right, across 25 sequential edits with no LLM calls, traditional script reloads took 7.51 seconds median with a 25-second cold spike. Our Roslyn C# executor dropped that to 2.47 seconds — 3× faster, saving about 27 seconds per five-edit workflow.

With those core systems benchmarks covered, I'll pass it back to Siqi for the Refiner visual proof, desktop diagnostics, and our VR user study.""",
    )

    # =========================================================================
    # SLIDE 9 — LIVE A/B RESULT 2: REFINER QUALITY & VISUAL GALLERY
    # =========================================================================
    s9 = new_content_slide("Live Unity 6 A/B: Two-Stage Refiner Quality & Visual Proof", 9)

    # Left: fig08b_refiner_visual_gallery.png (huge and legible!)
    add_picture_fit(s9, AB_1413 / "fig08b_refiner_visual_gallery.png", 0.34, 1.18, 5.62, 3.90)

    # Right top: 2x2 KPI grid
    add_kpi_badge(s9, 6.12, 1.22, 1.68, 0.80, "91.3 → 94.1", "Composite Quality\n(0–100 score)", BG_BLUE, NAVY, DARK_NAVY)
    add_kpi_badge(s9, 7.92, 1.22, 1.68, 0.80, "+3.8 / 20", "Geometry & Detail\n(main gain)", BG_GREEN, GREEN, DARK_GREEN)
    add_kpi_badge(s9, 6.12, 2.12, 1.68, 0.80, "+69% Tris", "966 → 1,636 median\nmesh richness", BG_GOLD, WARM_GOLD, GOLD)
    add_kpi_badge(s9, 7.92, 2.12, 1.68, 0.80, "+3.0 s", "Stage-1 Refiner\nMedian Overhead", BG_SLATE, BORDER_LIGHT, CHARCOAL)

    # Right bottom: Visual proof callout box
    add_card(s9, 6.12, 3.04, 3.48, 2.02, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, accent_rgb=NAVY, border_pt=0.9)
    add_textbox(
        s9,
        6.26,
        3.10,
        3.26,
        0.28,
        [("What Changes Visually in Unity:", 10.8, True, DARK_NAVY, 0)],
    )
    add_rich_bullets(
        s9,
        6.24,
        3.40,
        3.28,
        1.62,
        [
            ("Computer Desk: ", "Without Refiner drops the monitor on the floor; With Refiner mounts monitor + keyboard cleanly on the desk."),
            ("Cozy Armchair: ", "Gains armrests + fitted cushion (88.3 → 93.8)."),
            ("Table & Street Lamp: ", "Contoured wood grain (108 → 8,064 tris) & curved iron gooseneck (99.8/100)."),
        ],
        lead_color=CHARCOAL,
        body_color=SLATE,
        size=9.3,
        space_after=4,
    )

    set_notes(
        s9,
        """[Speaker: Chen Siqi | ~46 seconds]

Thanks, Ghanibhuti! Beyond speed and accuracy, we tested whether our Stage-1 Refiner is worth three extra seconds of wait time. Across six build prompts rendered live in Unity, overall quality rose from 91.3 to 94.1, driven by +3.8 points in Geometry and Detail and 69% more triangles.

Look at the renders on the left: on the bottom-right Computer Desk, without the Refiner the monitor landed on the floor beside the desk; with it, monitor and keyboard sit cleanly on top. The armchair also gains armrests and a cushion, and the street lamp gets a curved gooseneck.""",
    )

    # =========================================================================
    # SLIDE 10 — DESKTOP TELEMETRY & WEBCAM GAZE ABLATION
    # =========================================================================
    s10 = new_content_slide("Desktop Diagnostics: Latency & Webcam Gaze Ablation", 10)

    # Left: fig04_pipeline_latency_telemetry.png
    add_picture_fit(s10, FIG_DIR / "fig04_pipeline_latency_telemetry.png", 0.34, 1.18, 4.62, 2.48)
    add_card(s10, 0.34, 3.74, 4.62, 1.32, fill_rgb=BG_BLUE, border_rgb=NAVY, accent_rgb=NAVY, border_pt=0.9)
    add_textbox(
        s10,
        0.50,
        3.80,
        4.38,
        1.20,
        [
            ("Pipeline Latency Breakdown (N = 63 Local Logs)", 10.5, True, DARK_NAVY, 3),
            ("• Local Whisper STT is fast: ~1.2 s median overhead.", 9.5, False, CHARCOAL, 2),
            ("• True bottleneck is LLM + MCP rounds: 10.6 s per tool call (r = 0.89).", 9.5, True, DARK_NAVY, 2),
            ("• Directly explains user feedback about waiting on complex builds.", 9.5, False, SLATE, 0),
        ],
    )

    # Right: fig05_gaze_calibration_ablation.png
    add_picture_fit(s10, FIG_DIR / "fig05_gaze_calibration_ablation.png", 5.14, 1.18, 4.50, 2.48)
    add_card(s10, 5.14, 3.74, 4.50, 1.32, fill_rgb=BG_GOLD, border_rgb=WARM_GOLD, accent_rgb=GOLD, border_pt=0.9)
    add_textbox(
        s10,
        5.30,
        3.80,
        4.26,
        1.20,
        [
            ("Webcam Gaze Ablation (LODO-CV, 509 Frames)", 10.5, True, GOLD, 3),
            ("• Center baseline: 30.0% error; Iris-only Ridge: 18.3%.", 9.5, False, CHARCOAL, 2),
            ("• Adding eyelids + head yaw cuts error to 16.0% (−47% vs. baseline).", 9.5, True, GOLD, 2),
            ("• Enough for coarse desktop selection; VR uses OpenXR eye rays.", 9.5, False, SLATE, 0),
        ],
    )

    set_notes(
        s10,
        """[Speaker: Chen Siqi | ~40 seconds]

We also diagnosed where remaining friction comes from on desktop.

On the left, across 63 local logs, Whisper STT is super quick at 1.2 seconds; nearly all waiting comes from LLM and MCP tool rounds at 10.6 seconds per tool (r = 0.89).

On the right, leak-free cross-validation on 509 webcam frames cuts error from a 30% center baseline to 18.3% with iris features, and down to 16.0% after adding eyelids and head yaw — good for coarse desktop targets, while Quest Pro OpenXR handles fine VR tracking.""",
    )

    # =========================================================================
    # SLIDE 11 — USER STUDY QUANTITATIVE RESULTS (N = 12)
    # =========================================================================
    s11 = new_content_slide("User Study (N = 12): High Usability & Low VR Burden", 11)

    # Top: fig12_user_survey_ratings.png
    add_picture_fit(s11, FIG_DIR / "fig12_user_survey_ratings.png", 0.42, 1.16, 9.16, 3.22)

    # Bottom: 3 metric highlight cards
    user_cards = [
        (
            "4.55 / 5  Easy to Use",
            "100% rated ≥ 4.0; minimal learning curve (0.57/5) and low tech-support need (1.43/5).",
            NAVY,
            BG_BLUE,
        ),
        (
            "0.92 vs. 1.61  VR Discomfort",
            "Current discomfort dropped 43% below users' past VR baseline; overall burden 0.95/5.",
            GREEN,
            BG_GREEN,
        ),
        (
            "Novices Match Experts",
            "Unity novices (n=5) rated ease (4.48 vs 4.60) & integration (4.00 vs 3.84) on par with pros.",
            GOLD,
            BG_GOLD,
        ),
    ]
    x_u = 0.38
    w_u = 2.94
    for title, desc, col, fill in user_cards:
        add_card(s11, x_u, 4.44, w_u, 0.66, fill_rgb=fill, border_rgb=col, accent_rgb=col, border_pt=0.9)
        add_textbox(
            s11,
            x_u + 0.14,
            4.46,
            w_u - 0.20,
            0.62,
            [
                (title, 10.2, True, col, 1),
                (desc, 8.6, False, SLATE, 0),
            ],
        )
        x_u += w_u + 0.21

    set_notes(
        s11,
        """[Speaker: Chen Siqi | ~44 seconds]

Now let's see what happened when 12 real users tried GazeVoice in VR — seven with Unity experience and five complete novices.

On the left, ease of use averaged 4.55 out of 5, with every participant rating 4.0 or higher, and learning curve stayed tiny at 0.57. Notably, novices matched Unity experts on ease of use and integration, only needing slightly more onboarding support.

On the right, overall burden averaged 0.95, and current VR discomfort was 0.92 — 43% lower than participants' past VR baseline of 1.61, with one motion-sensitive outlier, P4, shown transparently.""",
    )

    # =========================================================================
    # SLIDE 12 — USER STUDY QUALITATIVE THEMES & QUOTES
    # =========================================================================
    s12 = new_content_slide("User Study (N = 12): What Worked & Where Users Struggled", 12)

    # Top: fig13_user_qualitative_themes.png
    add_picture_fit(s12, FIG_DIR / "fig13_user_qualitative_themes.png", 0.48, 1.16, 9.04, 2.86)

    # Bottom: Two balanced quote cards
    # Left: Positive voices
    add_card(s12, 0.38, 4.10, 4.52, 0.98, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s12,
        0.52,
        4.14,
        4.30,
        0.92,
        [
            ("What Users Loved (12/12 Clear HUD  •  7/7 Prefer VR Flow)", 10.2, True, DARK_GREEN, 3),
            ("“Better than manual scene making as you can experience the scene in real time.” (P1)", 9.2, False, CHARCOAL, 2),
            ("“Very convenient — can edit directly inside the VR headset.” (P7)", 9.2, False, CHARCOAL, 0),
        ],
    )

    # Right: Honest pain points
    add_card(s12, 5.10, 4.10, 4.52, 0.98, fill_rgb=BG_GOLD, border_rgb=WARM_GOLD, accent_rgb=CRIMSON, border_pt=0.9)
    add_textbox(
        s12,
        5.24,
        4.14,
        4.30,
        0.92,
        [
            ("Top Requests (50% Wait/Progress  •  50% Prompt Guidance)", 10.2, True, CRIMSON, 3),
            ("“Waiting without knowing if the result is right feels stressful — add a progress bar.” (P4, P5)", 9.2, False, CHARCOAL, 2),
            ("“Give example prompts for dimensions and RGB colors.” (P7)  •  “green vs. grey STT slips.” (P11)", 9.2, False, CHARCOAL, 0),
        ],
    )

    set_notes(
        s12,
        """[Speaker: Chen Siqi | ~44 seconds]

Open-ended feedback sharpened the picture. All 12 participants — 100% — found the in-headset HUD status cues easy to follow, and all seven experienced Unity users preferred GazeVoice over manual editing for real-time VR prototyping.

Two clear pain points stood out for our next iteration: half of users flagged LLM wait time and asked for an animated progress bar, and half noted vague prompts sometimes resize an entire object instead of a sub-part — requesting prompt examples for dimensions and RGB colors alongside fixing occasional STT slips like green versus grey.""",
    )

    # =========================================================================
    # SLIDE 13 — LIMITATIONS, NEXT STEPS & THREE TAKEAWAYS
    # =========================================================================
    s13 = new_content_slide("Critical Reflection, Next Steps & Three Takeaways", 13)

    # Left column: Honest Limitations & Concrete Next Steps
    add_card(s13, 0.38, 1.24, 4.46, 3.82, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, accent_rgb=CRIMSON, border_pt=1.0)
    add_textbox(
        s13,
        0.54,
        1.32,
        4.18,
        0.32,
        [("Honest Limitations & Roadmap", 12.5, True, CRIMSON, 0)],
    )
    add_rich_bullets(
        s13,
        0.52,
        1.70,
        4.22,
        3.26,
        [
            ("LLM Latency (10.6 s/tool): ", "Add streaming HUD progress bar + faster reasoning/local models to cut wait anxiety."),
            ("Prompting & STT Precision: ", "Provide quick on-HUD dimension/RGB prompt hints and 3D-vocabulary bias for Whisper."),
            ("Gaze Precision Gap: ", "Desktop webcam (~16% error) & VR head-fallback mismatch (P9) → tune sensitivity & prioritize native eye tracking."),
            ("Study Scope (N = 12): ", "All participants had prior VR exposure; next step is a controlled Head-vs-Eye & Voice-vs-Manual task-time study."),
        ],
        lead_color=CHARCOAL,
        body_color=SLATE,
        size=10,
        space_after=8,
    )

    # Right column: Three Takeaways
    add_card(s13, 5.04, 1.24, 4.58, 3.82, fill_rgb=BG_BLUE, border_rgb=NAVY, border_pt=1.2)
    add_textbox(
        s13,
        5.20,
        1.32,
        4.26,
        0.34,
        [("Three Takeaways", 13, True, DARK_NAVY, 0)],
    )

    takeaways = [
        (
            "1",
            "Gaze solves 3D reference ambiguity.",
            "Syncing gaze with speech eliminated silent wrong-object edits (80% → 0%) and hit 100% target accuracy.",
            GREEN,
        ),
        (
            "2",
            "Systems engineering makes AI interactive.",
            "Roslyn C# (3.0× faster), Two-Stage Refiner (+3.8 geometry), and VR Play-mode persistence turn LLM tools into a live editor.",
            NAVY,
        ),
        (
            "3",
            "Users want natural 3D creation.",
            "4.55/5 ease of use, 0.95/5 burden, and 7/7 Unity users preferred live VR editing — our clearest next win is faster feedback.",
            GOLD,
        ),
    ]
    y_tk = 1.74
    for num, head, body, col in takeaways:
        add_card(s13, 5.20, y_tk, 4.26, 0.98, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, border_pt=0.8)
        # Number circle badge
        badge = s13.shapes.add_shape(
            MSO_SHAPE.OVAL,
            Inches(5.30),
            Inches(y_tk + 0.28),
            Inches(0.38),
            Inches(0.38),
        )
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
        br.font.size = Pt(12)
        br.font.bold = True
        br.font.color.rgb = WHITE

        add_textbox(
            s13,
            5.76,
            y_tk + 0.08,
            3.62,
            0.84,
            [
                (head, 10.5, True, col, 2),
                (body, 9.2, False, SLATE, 0),
            ],
        )
        y_tk += 1.08

    set_notes(
        s13,
        """[Speaker: Chen Siqi | ~48 seconds]

To wrap up, we want to be upfront about our limitations: LLM latency at 10.6 seconds per tool call, occasional STT and prompt slips, and a 12-user VR sample where everyone had prior VR experience. Next, we'll add a streaming progress HUD, faster models, prompt hints, and a larger timed comparison study.

Still, three takeaways stand out: gaze solves the "this and here" problem, cutting silent wrong edits from 80% to zero; systems engineering like Roslyn C#, our Refiner, and VRKeep makes AI truly interactive; and users rated ease of use at 4.55 out of 5. Thank you — we're happy to take questions!""",
    )

    prs.save(str(OUT_PATH))

    # Print word-count & per-speaker timing audit
    total_words = 0
    speaker_words: dict[str, int] = {"Ghanibhuti Gogoi": 0, "Chen Siqi": 0}
    print(f"Saved: {OUT_PATH} ({len(prs.slides)} slides)")
    for idx, sl in enumerate(prs.slides, 1):
        txt = sl.notes_slide.notes_text_frame.text.strip()
        first_line = txt.splitlines()[0] if txt else ""
        speaker = "Ghanibhuti Gogoi" if first_line.startswith("[Speaker: Ghanibhuti") else "Chen Siqi"
        lines = [ln for ln in txt.splitlines() if not ln.startswith("[Speaker:")]
        words = len(" ".join(lines).split())
        total_words += words
        speaker_words[speaker] += words
        est_sec = round(words / 140 * 60)
        print(f"  Slide {idx:2d} [{speaker:16s}]: {words:3d} spoken words (~{est_sec:2d} s)")
    print(f"Total spoken words: {total_words} (~{total_words/140:.1f} min at 140 WPM)")
    for sp, w in speaker_words.items():
        print(f"  {sp:16s}: {w:4d} words ({w/total_words*100:.1f}%, ~{w/140:.1f} min)")


if __name__ == "__main__":
    build_deck()
