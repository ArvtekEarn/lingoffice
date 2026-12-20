"""Offline demo of --check-layout on demo/deck.en.pptx -> German, with REAL LibreOffice rendering and a SCRIPTED model.

What is real: the translation is written into the .pptx by lingoffice, LibreOffice renders the slides, lingoffice maps
each flagged snippet to its text box, computes the box's character budget, rewrites only those boxes and renders again.
What is scripted (no key, no network): the "text model" answers come from the German texts below (written by us), and
the "vision model" answers are canned: they list the boxes that visibly overflow in the LibreOffice render of the
first translation (checked by eye on the PNGs, 20 Dec 2026). With a real Nebius key, run instead:
  lingoffice demo/deck.en.pptx --to de --provider nebius --check-layout --layout-images demo/out

  python demo/run_demo.py            # writes demo/deck.de.pptx, demo/layout-report.json, demo/slide*-before/after.png
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from lingoffice import cli, fake, layout  # noqa: E402

DE = {
    'Greenway Cycle Co-op': 'Greenway Fahrradgenossenschaft',
    "Annual members' meeting, spring 2027": 'Jährliche Mitgliederversammlung, Frühjahr 2027',
    'Our year in numbers': 'Unser Jahr in Zahlen',
    'Bikes repaired': 'Reparierte Fahrräder',
    'Volunteer hours': 'Stunden ehrenamtlicher Arbeit',
    'New members': 'Neue Mitglieder',
    'Every repair was done by members teaching members.':
        'Jede Reparatur wurde von Mitgliedern gemacht, die ihr Wissen an andere Mitglieder weitergeben.',
    'What we changed this year': 'Was wir in diesem Jahr verändert haben',
    '• Longer opening hours on Saturdays': '• Längere Öffnungszeiten an Samstagen',
    '• Free tool library for members': '• Kostenlose Werkzeugbibliothek für Mitglieder',
    '• Repair lessons for beginners': '• Reparaturkurse für Anfängerinnen und Anfänger',
    'Members asked for it: 72% voted yes.': 'Die Mitglieder wollten es: 72 % stimmten mit Ja.',
    'Next steps': 'Die nächsten Schritte',
    'Book a repair slot online': 'Online einen Termin für die Reparaturwerkstatt buchen',
    'Join the Saturday volunteer team': 'Werden Sie Teil des ehrenamtlichen Samstagsteams',
    'We want every member to fix a flat tyre on their own by the end of the year.':
        'Wir möchten, dass bis zum Jahresende jedes Mitglied einen platten Reifen selbst reparieren kann.',
    'Ask at the front desk for the next free lesson.': 'Fragen Sie am Empfang nach dem nächsten kostenlosen Kurs.',
    'Thank you!': 'Vielen Dank!',
    'Questions? Ask any board member after the meeting.':
        'Haben Sie Fragen? Sprechen Sie nach der Versammlung gerne jedes Mitglied des Vorstands an.',
}
SHORT = {
    'Jährliche Mitgliederversammlung, Frühjahr 2027': 'Mitgliederversammlung 2027',
    'Stunden ehrenamtlicher Arbeit': 'Ehrenamtsstunden',
    'Online einen Termin für die Reparaturwerkstatt buchen': 'Reparaturtermin online buchen',
    'Werden Sie Teil des ehrenamtlichen Samstagsteams': 'Ins Samstagsteam einsteigen',
    'Haben Sie Fragen? Sprechen Sie nach der Versammlung gerne jedes Mitglied des Vorstands an.':
        'Fragen? Gerne an den Vorstand.',
}
# what the vision model is scripted to answer on the first check (the overflowing boxes, as seen in the render);
# 'New members' is left in English by the scripted translator on purpose, to show an "untranslated" flag
FIRST = {
    1: [('overflow', 'Jährliche Mitgliederversammlung, Frühjahr')],
    2: [('overflow', 'Stunden ehrenamtlicher Arbeit'), ('untranslated', 'New members')],
    4: [('overflow', 'Online einen Termin für die'), ('overflow', 'Werden Sie Teil des ehrenamtlichen')],
    5: [('overflow', 'Haben Sie Fragen? Sprechen Sie')],
}


def answers(check, page):
    if check == 0 and page in FIRST:
        issues = [{'page': page, 'kind': k, 'text_snippet': s} for k, s in FIRST[page]]
        return '```json\n' + json.dumps({'issues': issues}, ensure_ascii=False) + '\n```'
    return '{"issues": []}'


seen = set()


def translate(v):
    if v == 'New members' and v not in seen:
        seen.add(v)
        return v  # the scripted translator "forgets" this one
    return DE.get(v, v)


def shorten(v, limit):
    return SHORT.get(v) or fake.fake_shorten(v, limit)


def main():
    src = os.path.join(HERE, 'deck.en.pptx')
    out = os.path.join(HERE, 'deck.de.pptx')
    imgs = tempfile.mkdtemp(prefix='lingoffice-demo-')
    os.environ.setdefault('LINGOFFICE_DEMO_KEY', 'demo-not-a-real-key')
    tr = fake.FakeLayoutTransport(answers, shorten=shorten, translate=translate)
    try:
        rc = cli.main([src, '--to', 'de', '--from', 'en', '--provider', 'nebius', '--key-env', 'LINGOFFICE_DEMO_KEY',
                       '--out', out, '--check-layout', '--layout-dpi', '110', '--layout-images', imgs,
                       '--layout-report', os.path.join(HERE, 'layout-report.json')], transport=tr,
                      renderer=layout.Renderer(dpi=110))
        for n in (2, 4):
            shutil.copyfile(os.path.join(imgs, f'before-{n}.png'), os.path.join(HERE, f'slide{n}-before.de.png'))
            shutil.copyfile(os.path.join(imgs, f'after-{n}.png'), os.path.join(HERE, f'slide{n}-after.de.png'))
        shutil.copyfile(os.path.join(imgs, 'original-4.png'), os.path.join(HERE, 'slide4-original.en.png'))
    finally:
        shutil.rmtree(imgs, ignore_errors=True)
    print(f'vision calls: {len(tr.vision_calls)}, text calls: {tr.text_calls.count("translate")} translate + '
          f'{tr.text_calls.count("shorten")} shorten')
    return rc


if __name__ == '__main__':
    sys.exit(main())
