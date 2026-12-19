"""Paragraph model: turn an OOXML paragraph into one string for the model, and put the translation back.

A paragraph is a sequence of *slots* (text inside a run) and *atoms* (things that are not text and must stay where
they are: a footnote reference, a picture, a field such as PAGE, a page break, a slide-number field, a PowerPoint
line break). Consecutive slots with the same formatting are merged into one *group*; Word splits text into many
runs for spell-check and revision marks, so after merging most paragraphs are one group and go to the model as plain
text, with no markers to lose.

Only when a paragraph really mixes formats are groups wrapped in <g1>..</g1>; atoms between text become <x1/>, and a
PowerPoint line break becomes <br/>. If the markers come back broken, the whole translation goes into the first group
(its formatting) and the other groups are emptied: text is never lost, only inline formatting.
"""
import re
import xml.etree.ElementTree as ET

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
MC = 'http://schemas.openxmlformats.org/markup-compatibility/2006'
XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'


def q(ns, tag):
    return f'{{{ns}}}{tag}'


class Slot:
    __slots__ = ('run', 'elems', 'text', 'key', 'new')

    def __init__(self, run, elems, text, key):
        self.run, self.elems, self.text, self.key, self.new = run, elems, text, key, None


class Atom:
    __slots__ = ('el', 'soft')

    def __init__(self, el, soft=False):
        self.el, self.soft = el, soft


class Group:
    __slots__ = ('slots', 'key')

    def __init__(self, slot):
        self.slots, self.key = [slot], slot.key

    @property
    def text(self):
        return ''.join(s.text for s in self.slots)


MARK = re.compile(r'<(/?)g(\d+)>|<x(\d+)\s*/>|<br\s*/?>')
# HTML a model invents ("available.</br></br>", qwen2.5:1.5b on 19 Dec 2026); removed unless the source has it
STRAY = re.compile(r'</br\s*/?>|</?(?:p|b|i|u|em|strong|span|div|font)(?:\s[^<>]*)?/?>', re.I)


class Para:
    """One paragraph ready to be sent: .source is the string for the model ('' = nothing to translate)."""

    def __init__(self, dialect, items):
        self.dialect = dialect
        # trim leading/trailing atoms: they stay where they are and need no marker
        while items and isinstance(items[0], Atom):
            items.pop(0)
        while items and isinstance(items[-1], Atom):
            items.pop()
        seq = []  # Group | Atom
        for it in items:
            if isinstance(it, Slot):
                if seq and isinstance(seq[-1], Group) and seq[-1].key == it.key:
                    seq[-1].slots.append(it)
                else:
                    seq.append(Group(it))
            else:
                seq.append(it)
        # absorb whitespace-only groups into the previous group (a bold space must not force markers)
        out = []
        self.absorbed = []
        for x in seq:
            if isinstance(x, Group) and not x.text.strip() and out and isinstance(out[-1], Group):
                out[-1].slots.extend(x.slots)
                continue
            out.append(x)
        # merge groups that became adjacent with equal keys
        seq = []
        for x in out:
            if isinstance(x, Group) and seq and isinstance(seq[-1], Group) and seq[-1].key == x.key:
                seq[-1].slots.extend(x.slots)
            else:
                seq.append(x)
        # adjacent atoms (a field = begin, code, separator, result, end) become one marker: fewer tags to lose, and
        # no empty gaps between markers for the model to fill
        out = []
        for x in seq:
            if isinstance(x, Atom) and out and isinstance(out[-1], Atom):
                if not x.soft:
                    out[-1] = Atom(out[-1].el, soft=False)
                continue
            out.append(x)
        seq = out
        self.seq = seq
        self.groups = [x for x in seq if isinstance(x, Group)]
        self.atoms = [x for x in seq if isinstance(x, Atom)]
        text = ''.join(g.text for g in self.groups)
        self.translatable = any(ch.isalpha() for ch in text)
        self.tagged = len({g.key for g in self.groups}) > 1
        if self.translatable and MARK.search(text):
            # source text itself looks like our markup: send it plain, formatting goes to the first group
            self.tagged = False
            self.unsafe = True
        else:
            self.unsafe = False
        self.source = self._encode() if self.translatable else ''

    # --- encoding -------------------------------------------------------------------------------------------
    def _encode(self):
        if self.unsafe:
            return ''.join(g.text for g in self.groups)
        parts, gi, xi = [], 0, 0
        for x in self.seq:
            if isinstance(x, Group):
                gi += 1
                parts.append(f'<g{gi}>{x.text}</g{gi}>' if self.tagged else x.text)
            elif x.soft:
                parts.append('<br/>')
            else:
                xi += 1
                parts.append(f'<x{xi}/>')
        return ''.join(parts)

    @property
    def has_markers(self):
        return bool(self.translatable and (self.tagged or self.atoms) and not self.unsafe)

    def expected_tokens(self):
        toks, gi, xi = [], 0, 0
        for x in self.seq:
            if isinstance(x, Group):
                gi += 1
                if self.tagged:
                    toks += [f'g{gi}', f'/g{gi}']
            elif x.soft:
                toks.append('br')
            else:
                xi += 1
                toks.append(f'x{xi}')
        return toks

    # --- decoding -------------------------------------------------------------------------------------------
    def check(self, out):
        """True if the translation's markers can be applied exactly (possibly with reordered groups)."""
        return self._plan(out) is not None

    def _clean(self, out):
        src = self.text()
        return STRAY.sub(lambda m: m.group(0) if m.group(0) in src else '', out)

    def _plan(self, out):
        """Return a list of (group_index, text) in output order, or None when markers are broken."""
        out = self._clean(out)
        if self.unsafe:
            return [(0, out)]
        if not self.has_markers:
            return [(0, MARK.sub(lambda m: ' ' if m.group(0).startswith('<br') else '', out))]  # invented markup
        toks = []  # (kind, value) kind: text|tok
        pos = 0
        for m in MARK.finditer(out):
            if m.start() > pos:
                toks.append(('text', out[pos:m.start()]))
            if m.group(2):
                toks.append(('tok', ('/g' if m.group(1) else 'g') + m.group(2)))
            elif m.group(3):
                toks.append(('tok', 'x' + m.group(3)))
            else:
                toks.append(('tok', 'br'))
            pos = m.end()
        if pos < len(out):
            toks.append(('text', out[pos:]))
        got = [v for k, v in toks if k == 'tok']
        exp = self.expected_tokens()
        if sorted(got) != sorted(exp):
            return None
        n = len(self.groups)
        if not self.tagged:
            if got != exp:
                return None
            # texts between atoms map onto groups in order; positions with no group give their text to the previous
            slots_at = []  # for each gap between atoms: group index or None
            gi = 0
            cur = None
            for x in self.seq:
                if isinstance(x, Group):
                    cur = gi
                    gi += 1
                else:
                    slots_at.append(cur)
                    cur = None
            slots_at.append(cur)
            texts = [''] * (len(exp) + 1)
            k = 0
            for kind, v in toks:
                if kind == 'tok':
                    k += 1
                else:
                    texts[k] += v
            res = [''] * n
            last = 0
            for gap, txt in enumerate(texts):
                g = slots_at[gap]
                if g is None:
                    g = last
                res[g] += txt
                last = g
            return list(enumerate(res))
        # tagged: groups must open/close properly, no nesting; atoms keep their order relative to each other
        plan, cur, buf, loose = [], None, '', ''
        atoms_got = []
        for kind, v in toks:
            if kind == 'text':
                if cur is None:
                    loose += v
                else:
                    buf += v
            elif v.startswith('g'):
                if cur is not None:
                    return None
                cur, buf = int(v[1:]) - 1, ''
                if loose:
                    if plan:
                        plan[-1] = (plan[-1][0], plan[-1][1] + loose)
                    else:
                        buf = loose
                    loose = ''
            elif v.startswith('/g'):
                if cur is None or int(v[2:]) - 1 != cur:
                    return None
                plan.append((cur, buf))
                cur = None
            else:
                if cur is not None:
                    return None  # an atom inside a group: we cannot place it
                atoms_got.append(v)
        if cur is not None:
            return None
        if loose:
            if not plan:
                return None
            plan[-1] = (plan[-1][0], plan[-1][1] + loose)
        if atoms_got != [t for t in exp if not t.startswith(('g', '/g'))]:
            return None
        order = [g for g, _ in plan]
        if order != list(range(n)):
            # groups and atoms must interleave as in the source unless we may move runs
            if not self._can_reorder():
                return None
        else:
            # same group order: atoms must also sit between the same groups
            if [v for k, v in toks if k == 'tok'] != exp:
                if not self._can_reorder():
                    return None
        return plan

    def _can_reorder(self):
        if self.atoms or self.dialect.name == 'sheet-plain':
            return False
        carriers = [g.slots[0].run for g in self.groups]
        parents = set()
        for g in self.groups:
            for s in g.slots:
                if s.run is not g.slots[0].run:
                    return False  # a group spread over several runs: keep it simple
        for r in carriers:
            parents.add(self.dialect.parent_of(r))
            if self.dialect.run_has_atoms(r):
                return False
        return len(parents) == 1 and None not in parents and len(set(map(id, carriers))) == len(carriers)

    def apply(self, out, keep_spaces=True):
        """Write a translation back. Returns 'ok', 'reordered' or 'fallback'.

        keep_spaces: give each group the leading/trailing whitespace of its source (models often drop the space
        before or after a tag: "Ceci est<g2>important</g2>et"). Off for languages written without spaces."""
        out = self._clean(out)
        plan = self._plan(out)
        status = 'ok'
        if plan is None:
            status = 'fallback'
            flat = MARK.sub(lambda m: ' ' if m.group(0).startswith('<br') else '', out)
            plan = [(0, re.sub(r'  +', ' ', flat) if '<br' in out else flat)]
        if keep_spaces and status != 'fallback':
            # restore a space the model dropped at a tag edge, only where the source had one at that edge
            fixed = [list(x) for x in plan]
            nonempty = [x for x in fixed if x[1]]
            for a, b in zip(nonempty, nonempty[1:]):
                if a[1][-1].isspace() or b[1][0].isspace() or not (b[1][0].isalnum() or b[1][0] in '("\'\u00ab\u201c'):
                    continue
                if not a[1][-1].isalnum() and a[1][-1] not in '.,;:!?)\u00bb\u201d"\'':
                    continue
                src_a, src_b = self.groups[a[0]].text, self.groups[b[0]].text
                if src_b[:1].isspace():
                    b[1] = ' ' + b[1]
                elif src_a[-1:].isspace():
                    a[1] = a[1] + ' '
            plan = [tuple(x) for x in fixed]
        for g in self.groups:
            for s in g.slots:
                s.new = ''
        for gi, txt in plan:
            self.groups[gi].slots[0].new = txt
        order = [g for g, _ in plan]
        if status == 'ok' and len(order) == len(self.groups) > 1 and order != list(range(len(self.groups))):
            status = 'reordered'
            self.dialect.reorder([self.groups[g].slots[0].run for g, _ in plan])
        return status

    def text(self):
        return ''.join(g.text for g in self.groups)


# ---------------------------------------------------------------------------------------------------------------
# Dialects: how each XML vocabulary stores paragraphs, runs and text

class Word:
    name = 'word'
    P = q(W, 'p')
    CONTAINERS = {q(W, t) for t in ('hyperlink', 'smartTag', 'ins', 'customXml', 'moveTo', 'dir', 'bdo', 'fldSimple')}
    IGNORE = {q(W, t) for t in ('pPr', 'proofErr', 'bookmarkStart', 'bookmarkEnd', 'commentRangeStart',
                                 'commentRangeEnd', 'permStart', 'permEnd', 'del', 'moveFrom', 'moveFromRangeStart',
                                 'moveFromRangeEnd', 'moveToRangeStart', 'moveToRangeEnd', 'sdtPr', 'sdtEndPr',
                                 'customXmlPr', 'smartTagPr', 'rsid')}
    # differences that do not change how Latin text looks: language tag, spell-check flags, complex-script variants
    KEY_DROP = {q(W, t) for t in ('lang', 'noProof', 'proofErr', 'rsid', 'webHidden', 'bCs', 'iCs', 'szCs')}
    RFONTS_DROP = {q(W, t) for t in ('cs', 'cstheme', 'eastAsia', 'eastAsiaTheme', 'hint')}

    def __init__(self):
        self.fields = []  # stack of [instr, phase]
        self.parents = {}

    def paragraphs(self, root):
        for p in list(root.iter(self.P)):
            items = []
            self._walk(p, (), items, frozen=False)
            yield p, items

    def _frozen(self):
        for instr, phase in self.fields:
            if phase == 'instr':
                return True
            if not instr.strip().upper().startswith('HYPERLINK'):
                return True
        return False

    def _walk(self, parent, chain, items, frozen):
        for el in parent:
            tag = el.tag
            if tag == q(W, 'r'):
                self.parents[el] = parent
                self._run(el, chain, items, frozen)
            elif tag == q(W, 'sdt'):
                c = el.find(q(W, 'sdtContent'))
                if c is not None:
                    self._walk(c, chain + (id(el),), items, frozen)
            elif tag in self.CONTAINERS:
                fz = frozen
                if tag == q(W, 'fldSimple'):
                    instr = el.get(q(W, 'instr'), '')
                    fz = frozen or not instr.strip().upper().startswith('HYPERLINK')
                self._walk(el, chain + (id(el),), items, fz)
            elif tag in self.IGNORE or not isinstance(tag, str):
                continue
            else:
                items.append(Atom(el))  # math, unknown markup: keep in place

    def _key(self, run, chain):
        rpr = run.find(q(W, 'rPr'))
        if rpr is None:
            return chain
        parts = []
        for c in rpr:
            if c.tag in self.KEY_DROP:
                continue
            attrs = sorted((k, v) for k, v in c.attrib.items()
                           if 'rsid' not in k and not (c.tag == q(W, 'rFonts') and k in self.RFONTS_DROP))
            if c.tag == q(W, 'rFonts') and not attrs:
                continue
            parts.append((c.tag, tuple(attrs)))
        return chain + tuple(parts)

    def _run(self, run, chain, items, frozen):
        key = self._key(run, chain)
        cur_elems, cur_text = [], []

        def flush():
            if cur_elems:
                items.append(Slot(run, list(cur_elems), ''.join(cur_text), key))
                cur_elems.clear()
                cur_text.clear()

        for c in run:
            tag = c.tag
            if tag == q(W, 'rPr'):
                continue
            if tag == q(W, 'fldChar'):
                flush()
                t = c.get(q(W, 'fldCharType'))
                if t == 'begin':
                    self.fields.append(['', 'instr'])
                elif t == 'separate' and self.fields:
                    self.fields[-1][1] = 'result'
                elif t == 'end' and self.fields:
                    self.fields.pop()
                items.append(Atom(c))
                continue
            if tag == q(W, 'instrText'):
                flush()
                if self.fields:
                    self.fields[-1][0] += c.text or ''
                items.append(Atom(c))
                continue
            if frozen or self._frozen():
                flush()
                items.append(Atom(c))
                continue
            if tag == q(W, 't'):
                cur_elems.append(c)
                cur_text.append(c.text or '')
            elif tag == q(W, 'tab'):
                cur_elems.append(c)
                cur_text.append('\t')
            elif tag == q(W, 'br') and c.get(q(W, 'type'), 'textWrapping') == 'textWrapping':
                cur_elems.append(c)
                cur_text.append('\n')
            elif tag == q(W, 'cr'):
                cur_elems.append(c)
                cur_text.append('\n')
            elif tag == q(W, 'lastRenderedPageBreak'):
                continue  # layout hint, harmless anywhere
            else:
                flush()
                items.append(Atom(c))
        flush()

    def parent_of(self, run):
        return self.parents.get(run)

    def run_has_atoms(self, run):
        ok = {q(W, 'rPr'), q(W, 't'), q(W, 'tab'), q(W, 'br'), q(W, 'cr'), q(W, 'lastRenderedPageBreak')}
        return any(c.tag not in ok for c in run)

    def reorder(self, runs):
        parent = self.parents[runs[0]]
        idx = sorted(list(parent).index(r) for r in runs)
        for r in runs:
            parent.remove(r)
        for i, r in zip(idx, runs):
            parent.insert(i, r)

    def rebuild(self, run, slots):
        first = {id(s.elems[0]): s for s in slots}
        drop = {id(e) for s in slots for e in s.elems[1:]}
        new = []
        for c in list(run):
            if id(c) in first:
                new += self._make(first[id(c)].new)
            elif id(c) in drop:
                continue
            else:
                new.append(c)
        run[:] = new

    @staticmethod
    def _make(text):
        out = []
        for piece in re.split(r'(\t|\r\n|\n|\r)', text):
            if piece == '\t':
                out.append(ET.Element(q(W, 'tab')))
            elif piece in ('\n', '\r\n', '\r'):
                out.append(ET.Element(q(W, 'br')))
            elif piece:
                t = ET.Element(q(W, 't'))
                t.text = piece
                if piece != piece.strip() or '  ' in piece:
                    t.set(XML_SPACE, 'preserve')
                out.append(t)
        return out


class Drawing:
    """DrawingML text (PowerPoint slides and notes, also text in charts and shapes)."""
    name = 'drawing'
    P = q(A, 'p')
    KEY_DROP_ATTR = {'lang', 'altLang', 'dirty', 'err', 'noProof', 'smtClean', 'smtId', 'bmk'}

    def __init__(self):
        self.parents = {}

    def paragraphs(self, root):
        for p in list(root.iter(self.P)):
            items = []
            for el in p:
                if el.tag == q(A, 'r'):
                    t = el.find(q(A, 't'))
                    if t is None:
                        items.append(Atom(el))
                        continue
                    self.parents[el] = p
                    items.append(Slot(el, [t], t.text or '', self._key(el)))
                elif el.tag == q(A, 'br'):
                    items.append(Atom(el, soft=True))
                elif el.tag in (q(A, 'pPr'), q(A, 'endParaRPr')):
                    continue
                else:
                    items.append(Atom(el))  # a:fld (slide number, date), math
            yield p, items

    def _key(self, run):
        rpr = run.find(q(A, 'rPr'))
        if rpr is None:
            return ()
        attrs = tuple(sorted((k, v) for k, v in rpr.attrib.items() if k not in self.KEY_DROP_ATTR))
        kids = tuple(ET.tostring(c) for c in rpr)
        return (attrs, kids)

    def parent_of(self, run):
        return self.parents.get(run)

    def run_has_atoms(self, run):
        return False

    def reorder(self, runs):
        Word.reorder(self, runs)

    def rebuild(self, run, slots):
        for s in slots:
            s.elems[0].text = (s.new or '').replace('\r\n', ' ').replace('\n', ' ').replace('\r', ' ')


class Sheet:
    """Excel shared strings (<si>) and inline strings (<is>): plain <t> or rich-text runs <r><rPr/><t/></r>."""
    name = 'sheet'

    def __init__(self):
        self.parents = {}

    def paragraphs(self, root):
        tags = (q(S, 'si'), q(S, 'is'))
        for el in list(root.iter()):
            if el.tag not in tags:
                continue
            items = []
            for c in el:
                if c.tag == q(S, 't'):
                    items.append(Slot(el, [c], c.text or '', ('plain',)))
                elif c.tag == q(S, 'r'):
                    t = c.find(q(S, 't'))
                    if t is None:
                        continue
                    self.parents[c] = el
                    rpr = c.find(q(S, 'rPr'))
                    key = (ET.tostring(rpr),) if rpr is not None else ()
                    items.append(Slot(c, [t], t.text or '', key))
            yield el, items

    def parent_of(self, run):
        return self.parents.get(run)

    def run_has_atoms(self, run):
        return False

    def reorder(self, runs):
        Word.reorder(self, runs)

    def rebuild(self, run, slots):
        for s in slots:
            t = s.elems[0]
            t.text = s.new or ''
            if t.text != t.text.strip() or '\n' in t.text:
                t.set(XML_SPACE, 'preserve')


def extract(root, dialect):
    """All paragraphs of a parsed part as Para objects (also the untranslatable ones)."""
    paras = []
    for _p, items in dialect.paragraphs(root):
        paras.append(Para(dialect, items))
    return paras


def commit(paras):
    """After apply() on paragraphs: rewrite every run whose slots changed."""
    by_run = {}
    dialects = {}
    for p in paras:
        for g in p.groups:
            for s in g.slots:
                if s.new is not None:
                    by_run.setdefault(id(s.run), (s.run, []))[1].append(s)
                    dialects[id(s.run)] = p.dialect
    for rid, (run, slots) in by_run.items():
        dialects[rid].rebuild(run, slots)
