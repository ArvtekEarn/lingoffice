"""--check-layout: render the original and the translation, let a vision model find overflowing, cut or untranslated
text, shorten (or translate) only the flagged text boxes, render again and check again (at most 2 repair rounds).

Rendering uses LibreOffice (`soffice --headless --convert-to pdf`) and then `pdftoppm` (poppler) to turn each page or
slide into a PNG; if pdftoppm is missing, PyMuPDF is used when it is installed. Nothing here is imported unless
--check-layout is used, and lingoffice itself still needs only the standard library.

The vision model gets the original page and the translated page as two images and must answer
  {"issues": [{"page": 2, "kind": "overflow|cut|untranslated|other", "text_snippet": "..."}]}
Replies are parsed defensively (code fences, chatter, broken JSON, nothing at all).

A flagged snippet is matched (fuzzy) to the text box it comes from: in PowerPoint the shape (p:sp) on that slide, in
Word the paragraph. The box's character budget comes from its size and font size when the XML gives them
(PowerPoint a:xfrm/a:ext, bodyPr insets, a:rPr sz); otherwise from the length of the original text (Word, or a
placeholder that inherits its size from the layout). Only the flagged boxes are rewritten.
"""
import difflib
import glob
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from . import engine
from .document import Document
from .model import A, MARK, W, q

DEFAULT_VL_MODEL = 'nvidia/Nemotron-3.5-Super-VL'
KINDS = ('overflow', 'cut', 'untranslated', 'other')
FIXABLE = {'overflow', 'cut', 'untranslated'}
MAX_ROUNDS = 2

P_NS = 'http://schemas.openxmlformats.org/presentationml/2006/main'
R_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'

EMU_PER_PT = 12700
DEFAULT_INSET_LR = 91440   # EMU, DrawingML default left/right inset (0.1 inch)
DEFAULT_INSET_TB = 45720   # EMU, top/bottom (0.05 inch)
DEFAULT_SZ = 1800          # hundredths of a point (18 pt), PowerPoint's default body size
CHAR_WIDTH_EM = 0.5        # average Latin character width, in ems (a deliberate, slightly generous estimate)
LINE_HEIGHT_EM = 1.2
FALLBACK_RATIO = 1.1       # no geometry: allow the original's length + 10 %
SHRINK = 0.85              # the model says it overflows although the estimate says it fits: trust the model


class LayoutError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------- rendering
def find_soffice():
    cands = [os.environ.get('LINGOFFICE_SOFFICE'), shutil.which('soffice'), shutil.which('libreoffice'),
             '/Applications/LibreOffice.app/Contents/MacOS/soffice',
             r'C:\Program Files\LibreOffice\program\soffice.exe']
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def find_rasterizer():
    if shutil.which('pdftoppm'):
        return 'pdftoppm'
    for mod in ('pymupdf', 'fitz'):
        try:
            __import__(mod)
            return mod
        except ImportError:
            continue
    return None


class Renderer:
    """Office file -> one PNG per page or slide (paths, in page order)."""

    def __init__(self, dpi=80, timeout=240):
        self.soffice = find_soffice()
        self.raster = find_rasterizer()
        missing = []
        if not self.soffice:
            missing.append('LibreOffice (the `soffice` command; or set LINGOFFICE_SOFFICE to its path)')
        if not self.raster:
            missing.append('poppler (`pdftoppm`: apt install poppler-utils / brew install poppler) or PyMuPDF')
        if missing:
            raise LayoutError('--check-layout renders pages to images and needs ' + ' and '.join(missing) +
                              '. Install it, or run without --check-layout.')
        self.dpi, self.timeout = dpi, timeout
        self.renders = 0

    def render(self, path, workdir):
        self.renders += 1
        out = os.path.join(workdir, f'r{self.renders}')
        os.makedirs(out)
        profile = pathlib.Path(workdir, 'lo-profile').absolute().as_uri()  # own profile: works next to a running LO
        cmd = [self.soffice, f'-env:UserInstallation={profile}', '--headless', '--norestore',
               '--convert-to', 'pdf', '--outdir', out, os.path.abspath(path)]
        try:
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=self.timeout, check=False)
        except subprocess.TimeoutExpired:
            raise LayoutError(f'LibreOffice took more than {self.timeout}s to render {os.path.basename(path)}')
        pdfs = glob.glob(os.path.join(out, '*.pdf'))
        if not pdfs:
            raise LayoutError(f'LibreOffice could not render {os.path.basename(path)} to PDF')
        return self._raster(pdfs[0], out)

    def _raster(self, pdf, out):
        if self.raster == 'pdftoppm':
            subprocess.run(['pdftoppm', '-png', '-r', str(self.dpi), pdf, os.path.join(out, 'page')],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=self.timeout, check=True)
            pngs = glob.glob(os.path.join(out, 'page-*.png'))
            return sorted(pngs, key=lambda p: int(re.search(r'-(\d+)\.png$', p).group(1)))
        fitz = __import__(self.raster)
        paths = []
        with fitz.open(pdf) as d:
            for i, page in enumerate(d, 1):
                p = os.path.join(out, f'page-{i}.png')
                page.get_pixmap(dpi=self.dpi).save(p)
                paths.append(p)
        return paths


# -------------------------------------------------------------------------------------------- vision model
VL_SYSTEM = (
    'You check translated office documents for layout problems. You get two images of the same page or slide: '
    'first the ORIGINAL, then the TRANSLATION into {dst}. Look only at the TRANSLATION and list:\n'
    '- "overflow": text that runs outside its box, over other content or off the page;\n'
    '- "cut": text that is clipped or hidden (missing words compared with the original);\n'
    '- "untranslated": text still in the original language although it should be in {dst} (names, codes, '
    'numbers and product names are fine);\n'
    '- "other": any other clear layout break caused by the translation.\n'
    'For each problem copy a short, exact piece (3 to 8 words) of the text as it appears in the TRANSLATION into '
    '"text_snippet". Answer with JSON only, no comments: '
    '{{"issues": [{{"page": {page}, "kind": "overflow", "text_snippet": "..."}}]}}. '
    'If the translated page looks right, answer {{"issues": []}}.')


def parse_issues(text, page):
    """Issues from a vision model reply; returns (issues, readable). Never raises."""
    if not isinstance(text, str):
        return [], False
    t = re.sub(r'^\s*```(?:json)?\s*|\s*```\s*$', '', text.strip())
    dec = json.JSONDecoder(strict=False)
    found = None
    for i, ch in enumerate(t):
        if ch not in '{[':
            continue
        try:
            v, _ = dec.raw_decode(t, i)
        except ValueError:
            continue
        if isinstance(v, dict) and isinstance(v.get('issues'), list):
            found = v['issues']
            break
        if isinstance(v, list) and all(isinstance(x, dict) for x in v):
            found = v
            break
    if found is None:
        return [], False
    out = []
    for it in found:
        if not isinstance(it, dict):
            continue
        snip = it.get('text_snippet') or it.get('text') or it.get('snippet') or ''
        if not isinstance(snip, str):
            snip = str(snip)
        kind = str(it.get('kind') or it.get('type') or 'other').strip().lower()
        if kind not in KINDS:
            kind = 'other'
        out.append({'page': page, 'kind': kind, 'text_snippet': snip.strip()[:300]})
    return out, True


def inspect(vl, src_pngs, out_pngs, dst_name):
    """Ask the vision model about every translated page. Returns (issues, unreadable_replies)."""
    issues, unreadable = [], 0
    for i, op in enumerate(out_pngs):
        sp = src_pngs[min(i, len(src_pngs) - 1)] if src_pngs else None
        imgs = ([('image/png', _read(sp))] if sp else []) + [('image/png', _read(op))]
        page = i + 1
        system = VL_SYSTEM.format(dst=dst_name, page=page)
        user = (f'Page {page}. Image 1: original. Image 2: translation into {dst_name}.' if sp else
                f'Page {page}: translation into {dst_name} (no original page to compare).')
        text, _usage = vl.chat_images(system, user, imgs)
        got, ok = parse_issues(text, page)
        unreadable += not ok
        issues += got
    return issues, unreadable


def _read(p):
    with open(p, 'rb') as f:
        return f.read()


# ---------------------------------------------------------------------------------------------- text boxes
def _norm(s):
    return re.sub(r'\s+', ' ', MARK.sub(' ', s)).strip().lower()


def match_score(snippet, text):
    """How well a snippet matches a box's text: 1.0 if contained, else the share of the snippet found in order."""
    a, b = _norm(snippet), _norm(text)
    if not a or not b:
        return 0.0
    if a in b:
        return 1.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / len(a)


class Box:
    """A text box: its paragraphs (lingoffice Para objects) and what is known about its size."""

    def __init__(self, part, index, page, paras, geom=None):
        self.part, self.index, self.page, self.paras, self.geom = part, index, page, paras, geom

    @property
    def key(self):
        return (self.part, self.index)

    def text(self):
        return '\n'.join(p.text() for p in self.paras if p.translatable)

    def plain_len(self):
        return sum(len(p.text()) for p in self.paras if p.translatable)


def slide_order(z):
    """Slide part names in presentation order, hidden slides left out (LibreOffice skips them in the PDF)."""
    try:
        pres = ET.fromstring(z.read('ppt/presentation.xml'))
        rels = ET.fromstring(z.read('ppt/_rels/presentation.xml.rels'))
    except KeyError:
        return sorted((n for n in z.namelist() if re.match(r'^ppt/slides/slide\d+\.xml$', n)),
                      key=lambda n: int(re.findall(r'\d+', n)[-1]))
    target = {r.get('Id'): r.get('Target') for r in rels.iter(q(PKG_REL, 'Relationship'))}
    order = []
    for sid in pres.iter(q(P_NS, 'sldId')):
        t = target.get(sid.get(q(R_NS, 'id')), '')
        name = os.path.normpath(os.path.join('ppt', t)).replace('\\', '/') if not t.startswith('/') else t[1:]
        try:
            hidden = ET.fromstring(z.read(name)).get('show') == '0'
        except KeyError:
            continue
        if not hidden:
            order.append(name)
    return order


def pptx_geometry(sp):
    """(width_pt, height_pt, font_pt) of a shape's text area, or None when the shape has no a:xfrm of its own."""
    xfrm = sp.find(f'{{{P_NS}}}spPr/{{{A}}}xfrm')
    ext = xfrm.find(q(A, 'ext')) if xfrm is not None else None
    if ext is None:
        return None
    try:
        cx, cy = int(ext.get('cx')), int(ext.get('cy'))
    except (TypeError, ValueError):
        return None
    body = sp.find(f'{{{P_NS}}}txBody/{{{A}}}bodyPr')
    ins = {}
    for k, d in (('lIns', DEFAULT_INSET_LR), ('rIns', DEFAULT_INSET_LR), ('tIns', DEFAULT_INSET_TB),
                 ('bIns', DEFAULT_INSET_TB)):
        try:
            ins[k] = int(body.get(k)) if body is not None and body.get(k) is not None else d
        except ValueError:
            ins[k] = d
    sizes = []
    for tag in ('rPr', 'endParaRPr', 'defRPr'):
        for el in sp.iter(q(A, tag)):
            if el.get('sz', '').isdigit():
                sizes.append(int(el.get('sz')))
    sz = max(sizes) if sizes else DEFAULT_SZ
    scale = 1.0
    fit = body.find(q(A, 'normAutofit')) if body is not None else None
    if fit is not None and fit.get('fontScale', '').isdigit():
        scale = int(fit.get('fontScale')) / 100000
    w = (cx - ins['lIns'] - ins['rIns']) / EMU_PER_PT
    h = (cy - ins['tIns'] - ins['bIns']) / EMU_PER_PT
    return (max(w, 1.0), max(h, 1.0), sz / 100 * scale)


def char_budget(geom, n_paras=1):
    """Characters that fit in a box of (width_pt, height_pt, font_pt), counting each extra paragraph as a lost
    half line."""
    w, h, font = geom
    per_line = max(1, int(w / (CHAR_WIDTH_EM * font)))
    lines = max(1, int(h / (LINE_HEIGHT_EM * font)))
    return max(1, int(per_line * (lines - 0.5 * max(0, n_paras - 1))))


def boxes_of(doc):
    """Every text box of an opened Document: list of Box (page = slide number for .pptx, None for .docx)."""
    out = []
    if doc.kind == 'pptx':
        order = {n: i + 1 for i, n in enumerate(slide_order(doc.zip))}
        for part, (root, _ctx, paras) in doc.parts.items():
            if part not in order:
                continue  # notes pages are not rendered
            by_p = dict(zip(root.iter(q(A, 'p')), paras))
            for i, sp in enumerate(root.iter(q(P_NS, 'sp'))):
                tb = sp.find(q(P_NS, 'txBody'))
                if tb is None:
                    continue
                ps = [by_p[p] for p in tb.iter(q(A, 'p')) if p in by_p]
                if any(p.translatable for p in ps):
                    out.append(Box(part, i, order[part], ps, pptx_geometry(sp)))
    elif doc.kind == 'docx':
        for part, (root, _ctx, paras) in doc.parts.items():
            for i, p in enumerate(paras):
                if p.translatable:
                    out.append(Box(part, i, None, [p]))
    return out


def locate(issue, boxes, threshold=0.6):
    """The box an issue's snippet comes from (best fuzzy match, the issue's slide first), or None."""
    snip = issue.get('text_snippet') or ''
    if len(_norm(snip)) < 3:
        return None
    best, best_s = None, 0.0
    for pass_boxes in ([b for b in boxes if b.page == issue.get('page')], boxes):
        for b in pass_boxes:
            s = match_score(snip, b.text())
            if s > best_s:
                best, best_s = b, s
        if best_s >= threshold:
            return best
    return None


def budget_for(box, src_box):
    """Characters the box may hold: from geometry when known, else from the original text; always below the
    current length (the model saw it overflow)."""
    cur = box.plain_len()
    if box.geom:
        b = char_budget(box.geom, sum(p.translatable for p in box.paras))
        how = 'geometry'
    else:
        ref = src_box.plain_len() if src_box is not None else cur
        b = int(ref * FALLBACK_RATIO)
        how = 'ratio'
    if b >= cur:
        b, how = int(cur * SHRINK), how + '+shrink'
    return max(1, b), how


# -------------------------------------------------------------------------------------------- rewriting
def shorten_prompt(dst, limits):
    s = (f'You edit {dst} text so that it fits its text box on a slide or page. For each value of the JSON object, '
         f'write a shorter version in {dst} that keeps the meaning, names and numbers. Each value must have at most '
         'the number of characters listed below (tags not counted). Use shorter words, drop filler words, use common '
         'abbreviations only if natural.\n'
         '- Tags like <g1>...</g1> wrap text with its own formatting: keep every tag pair exactly once, never nest them.\n'
         '- Keep <x1/>, <x2/>... and <br/> placeholders in the same order.\n'
         '- Answer with one JSON object only, with exactly the same keys.\nLimits:\n')
    return s + ''.join(f'- "{k}": at most {n} characters\n' for k, n in limits.items())


def _plain(s):
    return MARK.sub('', s)


def rewrite_box(box, kind, budget, text_provider, src_name, dst_name, keep_spaces=True):
    """Shorten (overflow, cut) or translate (untranslated) the paragraphs of one box in place.
    Returns the number of paragraphs changed."""
    ps = [p for p in box.paras if p.translatable]
    if not ps:
        return 0
    payload = {str(i + 1): p.source for i, p in enumerate(ps)}
    if kind == 'untranslated':
        system = engine.system_prompt(None, dst_name, [])
    else:
        total = sum(len(_plain(v)) for v in payload.values()) or 1
        limits = {k: max(1, int(budget * len(_plain(v)) / total)) for k, v in payload.items()}
        system = shorten_prompt(dst_name, limits)
    user = json.dumps(payload, ensure_ascii=False)
    text, _usage = text_provider.chat(system, user, min(8000, int(len(user) / 2.5) + 500))
    got = engine.parse_reply(text)
    changed = 0
    for i, p in enumerate(ps):
        new = got.get(str(i + 1))
        if not isinstance(new, str) or not _plain(new).strip():
            continue
        if kind != 'untranslated' and len(_plain(new)) >= len(_plain(p.source)):
            continue  # not shorter: keep what we have
        if new == p.source:
            continue
        p.apply(new, keep_spaces=keep_spaces)
        changed += 1
    return changed


# -------------------------------------------------------------------------------------------- the loop
def _new_text(box):
    """A box's text after rewrite_box() (slots hold their new text until the document is saved)."""
    return '\n'.join(''.join(sl.text if sl.new is None else sl.new for g in p.groups for sl in g.slots)
                     for p in box.paras if p.translatable)


def _counts(issues):
    c = {k: 0 for k in KINDS}
    for it in issues:
        c[it['kind']] += 1
    c['total'] = len(issues)
    return c


def check_layout(src, out, to, text_provider, vl_provider, source_lang=None, rounds=MAX_ROUNDS, renderer=None,
                 progress=None, keep_dir=None, keep_spaces=True):
    """Check out (the translation of src) and repair it in place. Returns a JSON-able report."""
    say = progress or (lambda *a: None)
    rounds = max(0, min(int(rounds), MAX_ROUNDS))
    dst_name = engine.lang_name(to) or to
    src_name = engine.lang_name(source_lang)
    r = renderer or Renderer()
    work = tempfile.mkdtemp(prefix='lingoffice-layout-')
    report = {'file': os.path.basename(out), 'vision_model': vl_provider.model, 'text_model': text_provider.model,
              'checks': [], 'rewrites': [], 'unmapped': [], 'unreadable_replies': 0, 'rounds_run': 0}
    try:
        sdoc = Document(src)
        try:
            if sdoc.kind not in ('pptx', 'docx'):
                raise LayoutError('--check-layout works on .pptx and .docx files (Excel sheets have no fixed pages)')
            src_boxes = {b.key: b for b in boxes_of(sdoc)}
        finally:
            sdoc.close()
        src_pngs = r.render(src, work)
        out_pngs = r.render(out, work)
        report['pages'] = {'original': len(src_pngs), 'translation': len(out_pngs)}
        images = {'original': src_pngs, 'before': list(out_pngs)}
        issues, bad = inspect(vl_provider, src_pngs, out_pngs, dst_name)
        report['unreadable_replies'] += bad
        report['checks'].append({'round': 0, **_counts(issues), 'issues': issues})
        say(f'layout check: {len(issues)} issue(s) on {len(out_pngs)} page(s)' +
            (f', {bad} unreadable answer(s)' if bad else ''))
        for rnd in range(1, rounds + 1):
            todo = [it for it in issues if it['kind'] in FIXABLE]
            if not todo:
                break
            doc = Document(out)
            try:
                boxes = boxes_of(doc)
                chosen = {}  # box key -> (box, kind); untranslated wins (translating also fixes length)
                for it in todo:
                    b = locate(it, boxes)
                    if b is None:
                        report['unmapped'].append({'round': rnd, **it})
                        continue
                    prev = chosen.get(b.key)
                    if prev is None or it['kind'] == 'untranslated':
                        chosen[b.key] = (b, it['kind'], it['text_snippet'])
                changed_boxes = 0
                for b, k, snip in chosen.values():
                    budget, how = budget_for(b, src_boxes.get(b.key)) if k != 'untranslated' else (None, 'n/a')
                    before = b.text()
                    n = rewrite_box(b, k, budget, text_provider, src_name, dst_name, keep_spaces)
                    after = _new_text(b)
                    report['rewrites'].append({'round': rnd, 'page': b.page, 'part': b.part, 'box': b.index,
                                               'kind': k, 'snippet': snip, 'budget': budget, 'budget_from': how,
                                               'chars_before': len(before), 'chars_after': len(after),
                                               'paragraphs_changed': n, 'before': before, 'after': after})
                    changed_boxes += n > 0
                if not changed_boxes:
                    say(f'  round {rnd}: nothing could be rewritten')
                    break
                tmp = out + '.layout.tmp'
                doc.save(tmp)
            finally:
                doc.close()
            os.replace(tmp, out)
            report['rounds_run'] = rnd
            out_pngs = r.render(out, work)
            issues, bad = inspect(vl_provider, src_pngs, out_pngs, dst_name)
            report['unreadable_replies'] += bad
            report['checks'].append({'round': rnd, **_counts(issues), 'issues': issues})
            say(f'  round {rnd}: rewrote {changed_boxes} box(es); {len(issues)} issue(s) left')
        images['after'] = list(out_pngs)
        report['before'] = {k: v for k, v in report['checks'][0].items() if k not in ('round', 'issues')}
        report['after'] = {k: v for k, v in report['checks'][-1].items() if k not in ('round', 'issues')}
        if keep_dir:
            os.makedirs(keep_dir, exist_ok=True)
            report['images'] = {}
            for label, paths in images.items():
                report['images'][label] = []
                for i, p in enumerate(paths, 1):
                    dst = os.path.join(keep_dir, f'{label}-{i}.png')
                    shutil.copyfile(p, dst)
                    report['images'][label].append(os.path.basename(dst))  # names only: no local paths
        return report
    finally:
        shutil.rmtree(work, ignore_errors=True)
