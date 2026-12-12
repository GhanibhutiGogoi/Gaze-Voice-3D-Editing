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

Hi everyone! I'm Chen Siqi, and together with Ghanibhuti Gogoi, we're presenting GazeVoice — a tool that lets you edit 3D scenes just by looking and speaking.

Instead of clicking through endless menus, you simply look at an object and say what you want to change — whether you're in Blender, Unity on desktop, or inside VR. Let's start with why 3D editing still feels so hard today.""",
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
        """[Speaker: Chen Siqi | ~38 seconds — Handoff to Ghanibhuti Gogoi]

Manual 3D editing in Blender or Unity means endless clicking and menu hunting. Text-only AI tools try to help, but hit three problems in 3D.

First, people naturally say "make this taller" or "put a lamp here," which confuses text AI when objects share names. Second, relying on whatever you clicked earlier quietly edits the wrong object. Third, typing breaks focus — especially in VR, where there's no keyboard and Unity normally erases edits when you stop Play mode.

Now Ghanibhuti will show our solution, how it works, and a live VR demo.""",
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

    # 3 airy big-KPI pillar cards (plain language, zero jargon!)
    pillars = [
        (
            "100%",
            "Target Accuracy",
            "1. Gaze + Voice Matching",
            ["• Links where you look + say", "• Uses exact object IDs", "• 80% → 0% wrong edits"],
            GREEN,
            BG_GREEN,
        ),
        (
            "3.0×",
            "Faster Unity Edits",
            "2. Smart Refiner + Direct C#",
            ["• Cleans speech into 3D specs", "• Runs C# without reloads", "• Say “stop” to cancel anytime"],
            NAVY,
            BG_BLUE,
        ),
        (
            "3 Hosts",
            "Blender • Unity • VR",
            "3. One Shared Core",
            ["• Runs locally on your PC", "• Auto-saves VR Play edits", "• 4.55 / 5 user ease of use"],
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
        [("22,470 Lines of Code   •   2,196 Automated Tests   •   132 Live Unity Tests   •   12-Person VR Study", 10, True, SLATE, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s3,
        """[Speaker: Ghanibhuti Gogoi | ~34 seconds]

Thanks, Siqi! GazeVoice lets you look at what you mean, speak naturally, and see the 3D scene update live — with zero chat boxes.

Three ideas make it work: matching where you look with what you say lifts accuracy to 100%; running C# directly makes Unity edits three times faster without reloading; and one local system powers Blender, Unity on desktop, and VR while auto-saving VR edits.""",
    )

    # =========================================================================
    # SLIDE 4 — III. SYSTEM ARCHITECTURE (Brand-new ultra-simple 4-step flow!)
    # =========================================================================
    s4 = new_slide("III. System Architecture", 4)

    add_picture_fit(s4, FIG_DIR / "slide_fig_architecture.png", 0.34, 1.24, 9.32, 3.16)

    # 3 crisp 1-line highlight pills at bottom
    arch_pills = [
        ("Blender", "Accurate object picking: 8% → 100%", NAVY, BG_BLUE),
        ("Unity Desktop", "Direct C# (no reloads) + ML-Agents", GREEN, BG_GREEN),
        ("Unity VR", "Live on-screen HUD + auto-saves VR edits", GOLD, BG_GOLD),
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

Here is how the whole system works in four simple steps, all running right on your computer.

First, we capture your voice locally and track where you're looking using a webcam on desktop or the VR headset. Second, we match your gaze to pointing words like "this" or "here" and run a quick safety check. Third, our AI refines casual speech into clear instructions and edits the scene. Finally, that single system plugs into Blender, Unity on desktop, and Meta Quest Pro VR.""",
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
            ("Built-In Safety Check", 12, True, DARK_GREEN, 3),
            ("If two objects are too close to call, it asks (1–3) or stops — never guesses.", 10.5, False, CHARCOAL, 0),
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
            ("Instant “Stop” & One-Click Undo", 12, True, DARK_NAVY, 3),
            ("Always listening in the background — say “stop” anytime, or undo any edit in one step.", 10.5, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s5,
        """[Speaker: Ghanibhuti Gogoi | ~33 seconds]

How do we line up your eyes and voice? When you say "move this over there," your eyes look at the target just before you speak. So we check where you looked slightly before and right after each pointing word, letting one sentence pick multiple targets.

If two objects are too close to tell apart, it asks or stops instead of guessing. You can also say "stop" anytime, and every edit undoes in one click. Let's watch it live in VR!""",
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

    # Right sidebar: 3 super-short "What You'll See" highlights (plain language!)
    demo_steps = [
        ("1. Rotate Sofa", "Captures voice accurately + picks “this” → Sofa Back (91%).", NAVY, BG_BLUE),
        ("2. 3 Targets, 1 Sentence", "Gaze sweeps 3 cushions: Cushion 3, 2 & 1 (98–100%).", GOLD, BG_GOLD),
        ("3. Live VR Update", "Direct C# colors every part live right inside VR.", GREEN, BG_GREEN),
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

Here's a 37-second live demo showing real life and VR side by side. First, Siqi asks to rotate the sofa, and then in just one sentence she looks across all three cushions to color each one separately. Let's play the video!

[PLAY EMBEDDED VIDEO — 37 seconds]

As you saw, it picked up every single cushion in one sentence and updated the sofa live right inside VR. Now let's look at how we tested the whole system.""",
    )

    # =========================================================================
    # SLIDE 7 — IV. EVALUATION (Sustained user title, plain language!)
    # =========================================================================
    s7 = new_slide("IV. Evaluation", 7)

    eval_cols = [
        (
            "132",
            "Live Unity 6 Tests",
            "1. Automated Benchmarks",
            ["• Scripted, zero manual retries", "• Target Accuracy (n = 22)", "• Edit Speed (n = 50)", "• 3D Model Quality (n = 60)"],
            NAVY,
            BG_BLUE,
        ),
        (
            "63 + 509",
            "Logs & Gaze Frames",
            "2. Desktop Speed & Gaze",
            ["• 63 real desktop commands", "• Measures voice vs. AI time", "• 509 webcam gaze test frames", "• Blender object picking test"],
            TEAL,
            BG_TEAL,
        ),
        (
            "N = 12",
            "VR Study Participants",
            "3. Hands-On User Study",
            ["• 7 Unity users + 5 beginners", "• Ease of use & comfort (0–5)", "• On-screen HUD clarity", "• Open-ended user feedback"],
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

To test GazeVoice properly, we checked it in three ways: 132 automated tests inside Unity 6 with zero manual retries; 63 real desktop logs plus 509 webcam gaze frames to see where delays happen; and a hands-on VR user study with 12 people — seven who knew Unity and five complete beginners. Let's look at the engineering results first.""",
    )

    # =========================================================================
    # SLIDE 8 — ENGINEERING RESULTS: ACCURACY & SPEED (Ultra-clean paired charts)
    # =========================================================================
    s8 = new_slide("Engineering Results: Target Accuracy & 3.0× Speedup", 8)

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
            ("100% accurate on 3 identical Pillars; safely stops when gaze is empty.", 10.2, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    # Right: Brand-new ultra-simple Direct C# vs Reload bar chart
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
            ("Direct C# runs in 2.47 s vs. 7.51 s script reloads — saving ~27 s per 5 edits.", 10.2, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s8,
        """[Speaker: Ghanibhuti Gogoi | ~40 seconds — Handoff to Chen Siqi]

Here are two big wins from our live Unity tests.

On the left, with three identical pillars and an old selection, without gaze the AI quietly edited the wrong pillar 80% of the time. With gaze on, accuracy hit 100% with zero wrong edits, and it stopped safely whenever gaze was empty.

On the right, running C# directly took 2.5 seconds versus 7.5 seconds for script reloads — three times faster, saving ~27 seconds every five edits. Now back to Siqi for 3D quality and our user study.""",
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
            ("Prompt Refiner Gains", 12, True, DARK_NAVY, 6),
            ("• Quality:  91.3 → 94.1 / 100", 11, True, CHARCOAL, 4),
            ("• Detail:  +3.8 / 20  (+69% detail)", 10.5, False, SLATE, 4),
            ("• Extra Time:  only +3.0 s", 10.5, False, SLATE, 4),
            ("• Fixes layout bugs (floor → desk)", 10.5, True, DARK_GREEN, 0),
        ],
    )

    # Right bottom: Distilled Desktop Diagnostics card
    add_card(s9, 6.32, 3.16, 3.30, 1.86, fill_rgb=BG_GOLD, border_rgb=WARM_GOLD, accent_rgb=GOLD, border_pt=1.0)
    add_textbox(
        s9,
        6.48,
        3.24,
        3.04,
        1.70,
        [
            ("Where Delays Happen (63 Logs)", 12, True, GOLD, 6),
            ("• Local Voice-to-Text:  1.2 s (fast)", 10.5, False, CHARCOAL, 4),
            ("• AI Thinking & Tools:  10.6 s / step", 10.8, True, CRIMSON, 4),
            ("• Webcam Gaze:  30% → 16% error", 10.5, False, CHARCOAL, 4),
            ("  (VR uses built-in headset tracking)", 9.8, False, SLATE, 0),
        ],
    )

    set_notes(
        s9,
        """[Speaker: Chen Siqi | ~40 seconds]

Thanks, Ghanibhuti! On the left, our quick prompt cleanup step really pays off for just three extra seconds. On the Computer Desk, without it the monitor landed on the floor — with it, both monitor and keyboard sit cleanly on top, alongside armrests on the chair and wood grain on the table, lifting quality from 91 to 94.

On the bottom right, desktop logs show voice-to-text takes just 1.2 seconds while AI thinking takes about 10.6 seconds per step, and webcam gaze reaches 16% error while VR uses built-in tracking.""",
    )

    # =========================================================================
    # SLIDE 10 — USER STUDY: HIGH USABILITY & LOW VR BURDEN (Sustained user title!)
    # =========================================================================
    s10 = new_slide("User Study: High Usability & Low VR Burden", 10)

    add_picture_fit(s10, FIG_DIR / "fig12_user_survey_ratings.png", 0.42, 1.18, 9.16, 3.24)

    # 3 super-clean, plain-language KPI pills
    user_pills = [
        ("4.55 / 5  Easy to Use", "Everyone rated ≥ 4.0  •  0.57 learning effort", NAVY, BG_BLUE),
        ("0.92 vs. 1.61  Discomfort", "43% less than past VR  •  0.95 burden", GREEN, BG_GREEN),
        ("Beginners Match Experts", "Ease: 4.48 vs. 4.60 (5 vs. 7 users)", GOLD, BG_GOLD),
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
        """[Speaker: Chen Siqi | ~36 seconds]

Next, let's see how 12 real users rated GazeVoice in VR — seven Unity users and five complete beginners.

On the left, ease of use scored 4.55 out of 5 with everyone giving at least a 4, and learning effort stayed low at 0.57 — with beginners matching experienced users.

On the right, overall effort averaged just 0.95, and VR discomfort dropped 43% below their past VR experience, with one person who gets strong motion sickness shown clearly.""",
    )

    # =========================================================================
    # SLIDE 11 — USER STUDY: WHAT WORKED & WHERE USERS STRUGGLED (Sustained title!)
    # =========================================================================
    s11 = new_slide("User Study: What Worked & Where Users Struggled", 11)

    add_picture_fit(s11, FIG_DIR / "fig13_user_qualitative_themes.png", 0.46, 1.18, 9.08, 2.92)

    # 2 clean single-quote cards
    add_card(s11, 0.38, 4.18, 4.52, 0.88, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=0.9)
    add_textbox(
        s11,
        0.54,
        4.22,
        4.28,
        0.80,
        [
            ("What Users Loved  (12/12 Clear HUD  •  7/7 Prefer VR)", 10.8, True, DARK_GREEN, 3),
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
            ("Top Requests  (50% Wait Bar  •  50% Prompt Tips)", 10.8, True, CRIMSON, 3),
            ("“Add a progress bar while waiting, plus example prompts for size & color.” (P5, P7)", 10, False, CHARCOAL, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s11,
        """[Speaker: Chen Siqi | ~36 seconds]

Their open feedback backed this up. All 12 users said the on-screen status prompts were clear and easy to follow, and all seven Unity users preferred editing live inside VR over doing it manually on a desktop.

At the same time, two clear wishes came up: half of the users wanted a progress bar while waiting for the AI, and half asked for example prompts for size and color so their commands are more exact, along with fixing small voice mix-ups like green versus grey.""",
    )

    # =========================================================================
    # SLIDE 12 — V. REFLECTION (Restored intact: Limitations + Next Steps + Conclusion)
    # =========================================================================
    s12 = new_slide("V. Reflection", 12)

    # Left: Limitations (3 crisp cards)
    add_card(s12, 0.38, 1.24, 4.48, 3.16, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, accent_rgb=CRIMSON, border_pt=1.0)
    add_textbox(
        s12,
        0.56,
        1.32,
        4.16,
        0.32,
        [("Current Limitations", 13.5, True, CRIMSON, 0)],
    )
    limits = [
        ("AI Wait Time (~10.6 s / step)", "Multi-step edits still make users wait without a progress bar."),
        ("Prompt & Voice Slips", "Vague wording can resize whole objects; similar words (green/grey) slip."),
        ("Small Study Group (N = 12)", "Everyone had tried VR before; no timed head-to-head vs. manual yet."),
    ]
    y_l = 1.72
    for head, body in limits:
        add_card(s12, 0.56, y_l, 4.12, 0.80, fill_rgb=BG_SLATE, border_rgb=BORDER_LIGHT, border_pt=0.7)
        add_textbox(
            s12,
            0.68,
            y_l + 0.06,
            3.88,
            0.68,
            [
                (head, 11, True, CHARCOAL, 2),
                (body, 9.8, False, SLATE, 0),
            ],
            valign=MSO_ANCHOR.MIDDLE,
        )
        y_l += 0.88

    # Right: Next Steps (3 crisp cards)
    add_card(s12, 5.14, 1.24, 4.48, 3.16, fill_rgb=WHITE, border_rgb=BORDER_LIGHT, accent_rgb=NAVY, border_pt=1.0)
    add_textbox(
        s12,
        5.32,
        1.32,
        4.16,
        0.32,
        [("Next Steps", 13.5, True, DARK_NAVY, 0)],
    )
    next_steps = [
        ("Live Progress Bar & Faster AI", "Show clear step-by-step progress in VR and adopt faster models."),
        ("Quick Prompt Tips & 3D Words", "Show sample size/color prompts and tune voice recognition for 3D terms."),
        ("Larger Timed User Study", "Test with first-time VR beginners and directly time against manual editing."),
    ]
    y_n = 1.72
    for head, body in next_steps:
        add_card(s12, 5.32, y_n, 4.12, 0.80, fill_rgb=BG_BLUE, border_rgb=BORDER_LIGHT, border_pt=0.7)
        add_textbox(
            s12,
            5.44,
            y_n + 0.06,
            3.88,
            0.68,
            [
                (head, 11, True, DARK_NAVY, 2),
                (body, 9.8, False, CHARCOAL, 0),
            ],
            valign=MSO_ANCHOR.MIDDLE,
        )
        y_n += 0.88

    # Bottom clean Conclusion bar
    add_card(s12, 0.38, 4.52, 9.24, 0.56, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=1.0)
    add_textbox(
        s12,
        0.56,
        4.54,
        8.96,
        0.52,
        [
            ("Conclusion:  Combining gaze and voice turns 3D editing into a natural, accurate, and beginner-friendly experience across desktop and VR.", 11, True, DARK_GREEN, 0),
        ],
        valign=MSO_ANCHOR.MIDDLE,
    )

    set_notes(
        s12,
        """[Speaker: Chen Siqi | ~38 seconds]

To wrap up, we also want to be honest about what still needs work. Multi-step AI edits can still feel slow, vague wording or similar words like green and grey can slip, and our 12-person study was still fairly small.

Next, we plan to add a live progress bar with faster models, show simple size and color prompt tips on screen, and run a larger timed study with first-time VR beginners.

Overall, GazeVoice shows that pairing gaze with voice makes 3D editing feel natural, accurate, and easy even for beginners. Thank you so much — we're happy to answer any questions!""",
    )

    # =========================================================================
    # SLIDE 13 — TEAM CONTRIBUTIONS & Q&A (Display slide only — no script!)
    # =========================================================================
    s13 = new_slide("Team Contributions & Q&A", 13)

    # Left Card: Ghanibhuti Gogoi
    add_card(s13, 0.38, 1.28, 4.46, 2.38, fill_rgb=WHITE, border_rgb=NAVY, accent_rgb=NAVY, border_pt=1.1)
    add_textbox(
        s13,
        0.58,
        1.38,
        4.14,
        2.18,
        [
            ("Ghanibhuti Gogoi", 15, True, DARK_NAVY, 8),
            ("• Core system coding & backend testing", 11.5, False, CHARCOAL, 6),
            ("• Technical experiments & benchmarks", 11.5, False, CHARCOAL, 6),
            ("• User-study data analysis & interview support", 11.5, False, CHARCOAL, 6),
            ("• Presentation & paper report drafts", 11.5, False, CHARCOAL, 0),
        ],
    )

    # Right Card: Chen Siqi
    add_card(s13, 5.16, 1.28, 4.46, 2.38, fill_rgb=WHITE, border_rgb=WARM_GOLD, accent_rgb=GOLD, border_pt=1.1)
    add_textbox(
        s13,
        5.36,
        1.38,
        4.14,
        2.18,
        [
            ("Chen Siqi", 15, True, GOLD, 8),
            ("• Unity desktop support (non-VR)", 11.5, False, CHARCOAL, 6),
            ("• Participant recruitment for user study", 11.5, False, CHARCOAL, 6),
            ("• User feedback survey design", 11.5, False, CHARCOAL, 6),
            ("• Refined slides & report with Ghanibhuti", 11.5, False, CHARCOAL, 0),
        ],
    )

    # Shared Joint Work Bar
    add_card(s13, 0.38, 3.82, 9.24, 0.54, fill_rgb=BG_GREEN, border_rgb=GREEN, accent_rgb=GREEN, border_pt=1.0)
    add_textbox(
        s13,
        0.56,
        3.84,
        8.96,
        0.50,
        [("Joint Work:   Actual surveying and testing of all 12 user-study participants conducted together", 12, True, DARK_GREEN, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    # Clean Q&A Closing Banner
    add_card(s13, 0.38, 4.48, 9.24, 0.60, fill_rgb=DARK_NAVY, border_rgb=DARK_NAVY, border_pt=0.5)
    add_textbox(
        s13,
        0.56,
        4.50,
        8.96,
        0.56,
        [("Thank You!   —   Questions & Discussion (2 min Q&A)", 15, True, WHITE, 0)],
        align=PP_ALIGN.CENTER,
        valign=MSO_ANCHOR.MIDDLE,
    )

    # No speaking script needed — just show during Q&A
    set_notes(s13, "")

    prs.save(str(OUT_PATH))

    # Print exact word-count & per-speaker timing audit (accounting for 37 s embedded demo video!)
    total_words = 0
    speaker_words: dict[str, int] = {"Ghanibhuti Gogoi": 0, "Chen Siqi": 0}
    print(f"Saved: {OUT_PATH} ({len(prs.slides)} slides)")
    for idx, sl in enumerate(prs.slides, 1):
        txt = sl.notes_slide.notes_text_frame.text.strip()
        if not txt:
            print(f"  Slide {idx:2d} [Display / Q&A   ]:   0 spoken words (show during Q&A)")
            continue
        first_line = txt.splitlines()[0]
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
