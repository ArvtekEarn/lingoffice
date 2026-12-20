"""Build demo/deck.en.pptx: a 5-slide English deck with tight, outlined text boxes that overflow once translated into
German or French. Content written by us for lingoffice (MIT, see tests/fixtures/SOURCES.md); a fictional cycling
co-op, no real names, logos or pictures.

Dev-only: needs `pip install python-pptx`. lingoffice itself uses the standard library.
  python tools/make_demo_deck.py
"""
import os

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Emu, Pt

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'demo', 'deck.en.pptx')

INK = RGBColor(0x1F, 0x2A, 0x37)
ACCENT = RGBColor(0x0F, 0x76, 0x6E)
CARD = RGBColor(0xE6, 0xF4, 0xF1)


def inch(x):
    return Emu(int(x * 914400))


def box(slide, x, y, w, h, lines, size, bold=False, fill=None, color=INK, align=PP_ALIGN.LEFT, outline=True):
    s = slide.shapes.add_textbox(inch(x), inch(y), inch(w), inch(h))
    tf = s.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE  # fixed box: translated text that is too long spills out, as in real decks
    if fill:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if outline:
        s.line.color.rgb = ACCENT
        s.line.width = Pt(1.5)
    for i, text in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = text
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = 'Liberation Sans'
    return s


def title(slide, text):
    box(slide, 0.6, 0.4, 12.1, 0.9, [text], 32, bold=True, color=ACCENT, outline=False)


def main():
    prs = Presentation()
    prs.slide_width, prs.slide_height = inch(13.333), inch(7.5)
    blank = prs.slide_layouts[6]

    s = prs.slides.add_slide(blank)
    box(s, 1.0, 2.2, 11.3, 1.3, ['Greenway Cycle Co-op'], 48, bold=True, color=ACCENT, outline=False,
        align=PP_ALIGN.CENTER)
    box(s, 3.4, 3.8, 6.5, 0.7, ["Annual members' meeting, spring 2027"], 24, align=PP_ALIGN.CENTER)

    s = prs.slides.add_slide(blank)
    title(s, 'Our year in numbers')
    for i, (num, label) in enumerate([('1,240', 'Bikes repaired'), ('3,100', 'Volunteer hours'),
                                      ('186', 'New members')]):
        x = 0.8 + i * 4.0
        box(s, x, 2.0, 3.4, 1.3, [num], 44, bold=True, color=ACCENT, fill=CARD, align=PP_ALIGN.CENTER)
        box(s, x, 3.5, 3.4, 0.6, [label], 22, align=PP_ALIGN.CENTER)
    box(s, 0.8, 4.8, 11.4, 0.9, ['Every repair was done by members teaching members.'], 22)

    s = prs.slides.add_slide(blank)
    title(s, 'What we changed this year')
    box(s, 0.8, 1.7, 7.0, 2.6, ['• Longer opening hours on Saturdays', '• Free tool library for members',
                                '• Repair lessons for beginners'], 24, fill=CARD)
    box(s, 8.3, 1.7, 4.2, 2.6, ['Members asked for it: 72% voted yes.'], 26, bold=True, color=ACCENT)

    s = prs.slides.add_slide(blank)
    title(s, 'Next steps')
    box(s, 0.8, 2.0, 5.5, 0.8, ['Book a repair slot online'], 24, bold=True, fill=CARD, align=PP_ALIGN.CENTER)
    box(s, 7.0, 2.0, 5.5, 0.8, ['Join the Saturday volunteer team'], 24, bold=True, fill=CARD, align=PP_ALIGN.CENTER)
    box(s, 0.8, 3.4, 11.7, 1.6, ['We want every member to fix a flat tyre on their own by the end of the year.',
                                 'Ask at the front desk for the next free lesson.'], 22)

    s = prs.slides.add_slide(blank)
    box(s, 1.0, 2.4, 11.3, 1.2, ['Thank you!'], 54, bold=True, color=ACCENT, outline=False, align=PP_ALIGN.CENTER)
    box(s, 3.2, 4.0, 6.9, 0.7, ['Questions? Ask any board member after the meeting.'], 22, align=PP_ALIGN.CENTER)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    prs.save(OUT)
    print(OUT)


if __name__ == '__main__':
    main()
