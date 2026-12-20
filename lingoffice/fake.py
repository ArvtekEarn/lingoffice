"""Offline backends for tests and demos. No network, no key.

FakeTransport answers like the real OpenAI / Anthropic / Gemini HTTP APIs: it reads the JSON object the engine sent,
"translates" each value with ROT13 on ASCII letters (markers, digits, tabs and line breaks untouched, so the result can
be checked exactly) and returns it in the provider's own response shape. With break_rate > 0 it damages markers the
way small models do (drops, duplicates, nests, reorders, leaves a tag open, adds text outside tags).
"""
import codecs
import json
import random
import re

from .model import MARK


def rot13(s):
    return codecs.encode(s, 'rot13')


def fake_translate(text):
    parts = re.split(r'(<[^>]*>)', text)
    return ''.join(p if p.startswith('<') else rot13(p) for p in parts)


def damage(text, rng):
    toks = MARK.findall(text)
    if not toks and rng.random() < 0.5:
        return text
    kind = rng.choice(['drop', 'dup', 'nest', 'swap', 'open', 'outside', 'strip', 'garbage', 'renumber'])
    marks = [m for m in MARK.finditer(text)]
    if kind == 'drop' and marks:
        m = rng.choice(marks)
        return text[:m.start()] + text[m.end():]
    if kind == 'dup' and marks:
        m = rng.choice(marks)
        return text[:m.end()] + m.group(0) + text[m.end():]
    if kind == 'nest' and len(marks) >= 2:
        a, b = rng.sample(marks, 2)
        return text.replace(a.group(0), '\x00').replace(b.group(0), a.group(0)).replace('\x00', b.group(0))
    if kind == 'swap':
        groups = re.findall(r'<g\d+>.*?</g\d+>', text, re.S)
        if len(groups) >= 2:
            i, j = rng.sample(range(len(groups)), 2)
            out = text.replace(groups[i], '\x01').replace(groups[j], groups[i]).replace('\x01', groups[j])
            return out
    if kind == 'open' and marks:
        m = rng.choice(marks)
        return text[:m.start()] + m.group(0).replace('>', '') + text[m.end():]
    if kind == 'outside':
        return 'Note: ' + text + ' (translated)'
    if kind == 'strip':
        return MARK.sub('', text)
    if kind == 'garbage':
        return text + '<g99>x</g99><x7/>'
    if kind == 'renumber' and marks:
        return re.sub(r'(\d+)', lambda m: str(int(m.group(1)) + 1), text, count=1)
    return text[: max(1, len(text) // 3)]  # cut short


class FakeTransport:
    def __init__(self, break_rate=0.0, seed=1, fail_first=0, drop_keys=0.0):
        self.rng = random.Random(seed)
        self.break_rate = break_rate
        self.fail_first = fail_first  # raise retryable errors on the first N calls
        self.drop_keys = drop_keys
        self.calls = []

    def __call__(self, url, headers, body):
        from .providers import RetryableError
        self.calls.append((url, dict(headers), body))
        if body is None:                                       # GET /models
            return {'object': 'list', 'data': [{'id': 'fake/model-b', 'object': 'model'},
                                               {'id': 'fake/model-a', 'object': 'model'}]}
        if self.fail_first > 0:
            self.fail_first -= 1
            raise RetryableError('HTTP 429: slow down', retry_after=0)
        if 'messages' in body and 'system' in body:          # Anthropic
            user = body['messages'][0]['content']
        elif 'contents' in body:                               # Gemini
            user = body['contents'][0]['parts'][0]['text']
        else:                                                  # OpenAI and compatible
            user = body['messages'][1]['content']
        items = json.loads(user)
        out = {}
        for k, v in items.items():
            if self.drop_keys and self.rng.random() < self.drop_keys:
                continue
            t = fake_translate(v)
            if self.break_rate and self.rng.random() < self.break_rate:
                t = damage(t, self.rng)
            out[k] = t
        text = '```json\n' + json.dumps(out, ensure_ascii=False) + '\n```'
        n_in, n_out = len(user) // 4, len(text) // 4
        if 'messages' in body and 'system' in body:
            return {'content': [{'type': 'text', 'text': text}], 'usage': {'input_tokens': n_in, 'output_tokens': n_out}}
        if 'contents' in body:
            return {'candidates': [{'content': {'parts': [{'text': text}]}}],
                    'usageMetadata': {'promptTokenCount': n_in, 'candidatesTokenCount': n_out}}
        return {'choices': [{'message': {'content': text}}], 'usage': {'prompt_tokens': n_in, 'completion_tokens': n_out}}


def fake_shorten(text, limit):
    """Cut plain text to at most `limit` characters at a word boundary (markers kept only if the text has none)."""
    if MARK.search(text):
        plain = MARK.sub('', text)
    else:
        plain = text
    if len(plain) <= limit:
        return plain
    cut = plain[:limit].rsplit(' ', 1)[0] if ' ' in plain[:limit] else plain[:limit]
    return cut.rstrip(' ,;:-')


class FakeLayoutTransport:
    """Offline stand-in for a vision model plus a text model, for --check-layout tests and the demo.

    answers(check, page) -> the vision model's raw reply text for that page in that check (check 0 = before any
    repair, 1 = after round 1, ...). Text requests: shortening requests are answered by cutting each value to its
    limit (or by `shorten(value, limit)`); translation requests by FakeTransport (ROT13) or by `translate`.
    """

    def __init__(self, answers, shorten=None, translate=None):
        self.answers = answers
        self.shorten = shorten or fake_shorten
        self.text = FakeTransport()
        self.translate = translate
        self.calls = []
        self.vision_calls = []  # (check, page, number of images)
        self.text_calls = []    # 'shorten' | 'translate'
        self.check = -1

    def __call__(self, url, headers, body):
        self.calls.append((url, dict(headers), body))
        if body is None:
            return self.text(url, headers, body)
        user = body['messages'][1]['content']
        system = body['messages'][0]['content']
        if isinstance(user, list):  # image request
            page = int(re.search(r'Page (\d+)', user[0]['text']).group(1))
            if page == 1:
                self.check += 1
            n_img = sum(1 for c in user if c.get('type') == 'image_url')
            self.vision_calls.append((self.check, page, n_img))
            reply = self.answers(self.check, page)
            return {'choices': [{'message': {'content': reply}}], 'usage': {'prompt_tokens': 1000, 'completion_tokens': 50}}
        items = json.loads(user)
        if 'Limits:' in system:
            self.text_calls.append('shorten')
            limits = {m.group(1): int(m.group(2)) for m in re.finditer(r'- "(\w+)": at most (\d+) characters', system)}
            out = {k: self.shorten(v, limits.get(k, len(v))) for k, v in items.items()}
        else:
            self.text_calls.append('translate')
            if self.translate is None:
                return self.text(url, headers, body)
            out = {k: self.translate(v) for k, v in items.items()}
        text = json.dumps(out, ensure_ascii=False)
        return {'choices': [{'message': {'content': text}}], 'usage': {'prompt_tokens': len(user) // 4,
                                                                     'completion_tokens': len(text) // 4}}
