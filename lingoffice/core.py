"""translate_file(): the whole job for one document, used by the CLI and the tests."""
import hashlib
import os
import re

from . import engine, pricing
from .document import Document
from .model import MARK

NO_SPACE_LANGS = {'zh', 'ja', 'th', 'lo', 'km', 'my'}
NO_SPACE_NAMES = {'Chinese', 'Japanese', 'Thai', 'Simplified Chinese', 'Traditional Chinese'}


def plain(encoded, unsafe=False):
    """The text a person should see: markers removed, PowerPoint line breaks as line breaks."""
    if unsafe:
        return encoded
    return MARK.sub(lambda m: '\n' if m.group(0).startswith('<br') else '', encoded)


def where(part):
    """A human name for an OOXML part: 'Body', 'Header 2', 'Slide 3', 'Notes 3', 'Cells', 'Sheet 2'."""
    m = re.match(r'^word/(document|header|footer|footnotes|endnotes)(\d*)\.xml$', part)
    if m:
        name = {'document': 'Body', 'header': 'Header', 'footer': 'Footer', 'footnotes': 'Footnotes',
                'endnotes': 'Endnotes'}[m.group(1)]
        return f'{name} {m.group(2)}'.strip()
    m = re.match(r'^ppt/slides/slide(\d+)\.xml$', part)
    if m:
        return f'Slide {m.group(1)}'
    m = re.match(r'^ppt/notesSlides/notesSlide(\d+)\.xml$', part)
    if m:
        return f'Notes {m.group(1)}'
    if part == 'xl/sharedStrings.xml':
        return 'Cells'
    m = re.match(r'^xl/worksheets/sheet(\d+)\.xml$', part)
    if m:
        return f'Sheet {m.group(1)}'
    return part


def plan(doc, batch_chars=4000):
    """What would be sent: unique segments, characters, requests, marker stats."""
    paras = [p for _n, p in doc.paragraphs()]
    tr = [p for p in paras if p.translatable]
    segs = list(dict.fromkeys(p.source for p in tr))
    chars = sum(len(s) for s in segs)
    reqs = sum(1 for _ in engine.batches(segs, batch_chars))
    return {
        'paragraphs': len(paras), 'translatable': len(tr), 'unique_segments': len(segs), 'chars': chars,
        'requests': reqs, 'with_markers': sum(1 for p in tr if p.has_markers),
        'mixed_format': sum(1 for p in tr if p.tagged),
    }, segs


def translate_file(src, dst, to, provider=None, source_lang=None, glossary=(), batch_chars=4000,
                   cache_path=None, keep_cache=False, progress=None, rows=None):
    """Translate src into dst.

    rows: an optional list, filled with one dict per unique translatable paragraph in document order (id, where,
    source, translation, status, count, locs = [(part, paragraph index)]), for callers that build their own report."""
    doc = Document(src)
    try:
        info, segs = plan(doc, batch_chars)
        to_name = engine.lang_name(to)
        src_name = engine.lang_name(source_lang)
        salt = hashlib.sha256(repr((provider.name, provider.model, to_name, src_name, list(glossary))).encode()).hexdigest()
        cache = engine.Cache(cache_path if cache_path is not None else dst + '.lingoffice-partial.json', salt)
        by_src = {}
        for _n, p in doc.paragraphs():
            if p.translatable:
                by_src.setdefault(p.source, p)
        eng = engine.Engine(provider, to_name, src_name, glossary, cache, batch_chars, progress)
        result = eng.run(segs, lambda s, o: by_src[s].check(o))
        keep_spaces = (to or '').lower().split('-')[0] not in NO_SPACE_LANGS and (to_name or '') not in NO_SPACE_NAMES
        counts = {'ok': 0, 'reordered': 0, 'fallback': 0, 'untranslated': 0}
        marker_paras = {'total': 0, 'fallback': 0}
        by_row = {}  # source -> row, first occurrence in document order
        for name, (_r, _c, paras) in doc.parts.items():
            for idx, p in enumerate(paras):
                if not p.translatable:
                    continue
                out = result.get(p.source)
                st = 'untranslated' if out is None else p.apply(out, keep_spaces=keep_spaces)
                counts[st] += 1
                if rows is not None:
                    if p.source in by_row:
                        by_row[p.source]['count'] += 1
                        by_row[p.source]['locs'].append((name, idx))
                    else:
                        by_row[p.source] = {'id': len(by_row) + 1, 'where': where(name),
                                            'source': plain(p.source, p.unsafe),
                                            'translation': None if out is None else plain(out, p.unsafe),
                                            'status': st, 'count': 1, 'locs': [(name, idx)]}
                if out is None:
                    continue
                if p.has_markers:
                    marker_paras['total'] += 1
                    marker_paras['fallback'] += st == 'fallback'
        if rows is not None:
            rows.extend(by_row.values())
        tmp = dst + '.tmp'
        doc.save(tmp)
        os.replace(tmp, dst)
        if not keep_cache and counts['untranslated'] == 0:
            cache.remove()
        info.update(eng.stats)
        info.update(counts)
        info['marker_paragraphs'] = marker_paras['total']
        info['marker_fallbacks'] = marker_paras['fallback']
        info['fallback_pct_of_paragraphs'] = round(100 * counts['fallback'] / max(1, info['translatable']), 2)
        info['resumed_from_cache'] = cache.resumed
        pr = pricing.price_of(provider.name, provider.model)
        if pr and (eng.stats['tokens_in'] or eng.stats['tokens_out']):
            info['cost_eur'] = round((eng.stats['tokens_in'] * pr[0] + eng.stats['tokens_out'] * pr[1]) / 1e6
                                     / pricing.USD_PER_EUR, 4)
        return info
    finally:
        doc.close()
