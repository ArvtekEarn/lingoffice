"""Batching, prompts, retries of broken items, glossary, resume cache."""
import hashlib
import json
import os
import re
import time

LANGS = {
    'bg': 'Bulgarian', 'cs': 'Czech', 'da': 'Danish', 'de': 'German', 'el': 'Greek', 'en': 'English',
    'en-gb': 'British English', 'en-us': 'American English', 'es': 'Spanish', 'et': 'Estonian', 'fi': 'Finnish',
    'fr': 'French', 'ga': 'Irish', 'hr': 'Croatian', 'hu': 'Hungarian', 'it': 'Italian', 'lt': 'Lithuanian',
    'lv': 'Latvian', 'mt': 'Maltese', 'nl': 'Dutch', 'nl-be': 'Flemish (Belgian Dutch)', 'pl': 'Polish',
    'pt': 'Portuguese', 'pt-br': 'Brazilian Portuguese', 'ro': 'Romanian', 'sk': 'Slovak', 'sl': 'Slovenian',
    'sv': 'Swedish', 'no': 'Norwegian', 'is': 'Icelandic', 'tr': 'Turkish', 'uk': 'Ukrainian', 'ru': 'Russian',
    'ar': 'Arabic', 'zh': 'Simplified Chinese', 'zh-tw': 'Traditional Chinese', 'ja': 'Japanese', 'ko': 'Korean',
    'ca': 'Catalan', 'eu': 'Basque', 'gl': 'Galician', 'sq': 'Albanian', 'sr': 'Serbian', 'mk': 'Macedonian',
    'bs': 'Bosnian', 'he': 'Hebrew', 'hi': 'Hindi', 'id': 'Indonesian', 'vi': 'Vietnamese', 'th': 'Thai',
}


def lang_name(code):
    if not code or code.lower() == 'auto':
        return None
    return LANGS.get(code.lower(), code)


def load_glossary(path):
    """Lines 'term=translation'; '#' starts a comment; 'term=' or 'term=term' keeps a term untranslated."""
    terms = []
    with open(path, encoding='utf-8-sig') as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                raise ValueError(f'{path}:{n}: expected term=translation')
            src, dst = line.split('=', 1)
            src, dst = src.strip(), dst.strip()
            if src:
                terms.append((src, dst or src))
    return terms


def system_prompt(src, dst, glossary):
    s = (f'You are a professional translator. Translate every value of the JSON object '
         f'{"from " + src if src else "(detect the source language)"} into {dst}.\n'
         'Rules:\n'
         '- Answer with one JSON object only, with exactly the same keys, each value translated.\n'
         '- Tags like <g1>...</g1> wrap text with its own formatting: translate the text inside, keep every tag pair '
         'exactly once and never nest them; you may change the order of pairs if the grammar needs it.\n'
         '- <x1/>, <x2/>... and <br/> are placeholders (a footnote mark, a picture, a line break): keep each one, '
         'in the same order.\n'
         '- Keep tab characters and line breaks. Keep URLs, e-mail addresses, file names, code, numbers and product '
         'names unchanged.\n'
         '- Translate the full text: never shorten, summarise, explain or add anything. If a value is already in '
         f'{dst} or is not translatable, return it unchanged.\n')
    if glossary:
        s += 'Glossary (always use these translations):\n' + ''.join(f'- {a} => {b}\n' for a, b in glossary)
    return s


def parse_reply(text):
    """The JSON object from a model reply. Tolerates code fences, chatter before or after the object, raw tabs and
    newlines inside strings (small models), and a last item cut short (then the complete items are kept)."""
    t = text.strip()
    t = re.sub(r'^```(?:json)?\s*|\s*```$', '', t)
    dec = json.JSONDecoder(strict=False)
    a = t.find('{')
    while a >= 0:
        try:
            v, _end = dec.raw_decode(t, a)
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
        a = t.find('{', a + 1)
    # cut short or broken near the end: keep every complete "key": "value" pair
    out = {}
    for m in re.finditer(r'"(\d+)"\s*:\s*("(?:[^"\\]|\\.)*")', t, re.S):
        try:
            out[m.group(1)] = dec.decode(m.group(2))
        except ValueError:
            pass
    return out


class Cache:
    """source -> translation, saved after each request so an interrupted run resumes where it stopped."""

    def __init__(self, path, salt):
        self.path, self.salt, self.data = path, salt, {}
        if path and os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    d = json.load(f)
                if d.get('salt') == salt:
                    self.data = d.get('items', {})
            except (ValueError, OSError):
                self.data = {}
        self.resumed = len(self.data)

    def key(self, src):
        return hashlib.sha256(src.encode('utf-8')).hexdigest()[:32]

    def get(self, src):
        return self.data.get(self.key(src))

    def put(self, src, out):
        self.data[self.key(src)] = out

    def save(self):
        if not self.path:
            return
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'salt': self.salt, 'items': self.data}, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def remove(self):
        if self.path and os.path.exists(self.path):
            os.remove(self.path)


def batches(segments, max_chars=4000, max_items=40):
    cur, n = [], 0
    for s in segments:
        if cur and (n + len(s) > max_chars or len(cur) >= max_items):
            yield cur
            cur, n = [], 0
        cur.append(s)
        n += len(s)
    if cur:
        yield cur


class Engine:
    def __init__(self, provider, to, src=None, glossary=(), cache=None, batch_chars=4000, progress=None):
        self.p = provider
        self.to, self.src = to, src
        self.glossary = list(glossary)
        self.cache = cache
        self.batch_chars = batch_chars
        self.progress = progress or (lambda *a, **k: None)
        self.stats = {'requests': 0, 'tokens_in': 0, 'tokens_out': 0, 'item_retries': 0, 'short_flags': 0, 'first_try_marker_breaks': 0,
                      'first_try_missing': 0,
                      'from_cache': 0, 'seconds': 0.0}

    def _gloss_for(self, texts):
        if not self.glossary:
            return []
        low = ' '.join(texts).lower()
        return [(a, b) for a, b in self.glossary if a.lower() in low]

    def _ask(self, items):
        """items: list of source strings. Returns dict index -> translation (may miss some)."""
        payload = {str(i + 1): s for i, s in enumerate(items)}
        system = system_prompt(self.src, self.to, self._gloss_for(items))
        user = json.dumps(payload, ensure_ascii=False)
        max_tokens = min(32000, int(len(user) / 2.5) + 1000)
        t0 = time.time()
        text, usage = self.p.chat(system, user, max_tokens)
        self.stats['seconds'] += time.time() - t0
        self.stats['requests'] += 1
        self.stats['tokens_in'] += usage.get('in', 0)
        self.stats['tokens_out'] += usage.get('out', 0)
        got = parse_reply(text)
        out = {}
        for i in range(len(items)):
            v = got.get(str(i + 1))
            if isinstance(v, str):
                out[i] = v
        return out

    @staticmethod
    def _short(src, out):
        plain = re.sub(r'<[^>]+>', '', src)
        if not re.sub(r'<[^>]+>', '', out).strip():
            return True  # empty answer for a text that has letters
        return len(plain) > 40 and len(re.sub(r'<[^>]+>', '', out)) < 0.4 * len(plain)

    def run(self, segments, check):
        """segments: unique source strings; check(src, out) -> markers usable. Returns dict src -> translation."""
        result = {}
        todo = []
        for s in segments:
            c = self.cache.get(s) if self.cache else None
            if c is not None:
                result[s] = c
                self.stats['from_cache'] += 1
            else:
                todo.append(s)
        total_chars = sum(len(s) for s in todo)
        done_chars = 0
        for batch in batches(todo, self.batch_chars):
            got = self._ask(batch)
            redo = []
            for i, s in enumerate(batch):
                o = got.get(i)
                if o is None:
                    self.stats['first_try_missing'] += 1
                    redo.append(s)
                elif not check(s, o):
                    self.stats['first_try_marker_breaks'] += 1
                    redo.append(s)
                elif self._short(s, o):
                    redo.append(s)
                else:
                    result[s] = o
            # one more try, one item per request, for anything missing, with broken markers or cut short
            for s in redo:
                o = None
                for _try in range(2):
                    self.stats['item_retries'] += 1
                    o = self._ask([s]).get(0)
                    if o is not None and check(s, o) and not self._short(s, o):
                        break
                if o is None:
                    o = got.get(batch.index(s))
                if o is None or not re.sub(r'<[^>]+>', '', o).strip():
                    continue  # left untranslated (never emptied): reported, a rerun asks again
                if self._short(s, o):
                    self.stats['short_flags'] += 1
                result[s] = o
            if self.cache:
                for s in batch:
                    if s in result:
                        self.cache.put(s, result[s])
                self.cache.save()
            done_chars += sum(len(s) for s in batch)
            self.progress(done_chars, total_chars, self.stats)
        return result
