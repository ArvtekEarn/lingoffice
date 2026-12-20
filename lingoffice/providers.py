"""Model backends. Keys come from environment variables only; nothing is written to disk or printed.

Every backend has .chat(system, user, max_tokens) -> (text, usage) where usage = {'in': tokens, 'out': tokens}.
HTTP goes through .transport(url, headers, body_dict) -> response dict, so tests can plug in a fake.
"""
import base64
import json
import os
import random
import re
import time
import urllib.error
import urllib.request


class ProviderError(Exception):
    pass


class RetryableError(ProviderError):
    def __init__(self, msg, retry_after=None):
        super().__init__(msg)
        self.retry_after = retry_after


def http_json(url, headers, body, timeout=300):
    """POST body as JSON and return the JSON answer; body=None sends a GET (used to list models)."""
    data = None if body is None else json.dumps(body).encode('utf-8')
    req = urllib.request.Request(url, data, {'Content-Type': 'application/json', **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read()[:500].decode('utf-8', 'replace')
        if e.code in (408, 409, 425, 429, 500, 502, 503, 504, 529):
            ra = e.headers.get('Retry-After')
            try:
                ra = float(ra) if ra else None
            except ValueError:
                ra = None
            raise RetryableError(f'HTTP {e.code}: {detail}', ra)
        raise ProviderError(f'HTTP {e.code}: {detail}')
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise RetryableError(f'network: {e}')


DEFAULTS = {
    'openai': ('https://api.openai.com/v1', 'gpt-6.1-terra', 'OPENAI_API_KEY'),
    'anthropic': ('https://api.anthropic.com/v1', 'claude-haiku-5-5', 'ANTHROPIC_API_KEY'),
    'gemini': ('https://generativelanguage.googleapis.com/v1beta', 'gemini-3.5-flash-lite', 'GEMINI_API_KEY'),
    'openai-compatible': (None, None, 'OPENAI_API_KEY'),
    'ollama': ('http://localhost:11434/v1', 'qwen2.5:7b', 'OLLAMA_API_KEY'),
    # Nebius Token Factory: OpenAI-compatible, open models (docs.tokenfactory.nebius.com/quickstart, read 20 Dec 2026).
    # The default model was on the serverless list in Nov 2026; check `lingoffice --provider nebius --list-models`.
    'nebius': ('https://api.tokenfactory.nebius.com/v1', 'Qwen/Qwen3-30B-A3B-Instruct-2507', 'NEBIUS_API_KEY'),
}

NEBIUS_REGION_URL = 'https://api.tokenfactory.{region}.nebius.com/v1'
_REGION = re.compile(r'^[a-z]{2,}-[a-z]+[0-9]+$')


class Provider:
    name = '?'

    def __init__(self, model=None, base_url=None, key_env=None, transport=None, json_mode=None,
                 max_retries=6, sleep=time.sleep, min_interval=0.0, timeout=300, api_key=None):
        base, dmodel, denv = DEFAULTS[self.name]
        self._api_key = api_key  # the app passes the key typed in its page: kept in memory only, never written
        self.base = (base_url or base or '').rstrip('/')
        self.model = model or dmodel
        self.key_env = key_env or denv
        self.timeout = timeout
        self.transport = transport or (lambda u, h, b: http_json(u, h, b, timeout=self.timeout))
        self.json_mode = json_mode
        self.max_retries = max_retries
        self.sleep = sleep
        self.min_interval = min_interval  # seconds between requests, for free tiers with a rate limit
        self._last = 0.0
        if not self.model:
            raise ProviderError(f'--model is required for {self.name}')
        if not self.base:
            raise ProviderError(f'--base-url is required for {self.name} (e.g. http://localhost:11434/v1 for Ollama)')

    def key(self, required=True):
        k = self._api_key if self._api_key is not None else os.environ.get(self.key_env, '')
        if required and not k:
            if self._api_key is not None:
                raise ProviderError(f'{self.name}: no API key given')
            raise ProviderError(f'set the {self.key_env} environment variable to your own API key '
                                f'(it is read from the environment only and never stored)')
        return k

    def chat(self, system, user, max_tokens=8000):
        return self._retrying(lambda: self._chat(system, user, max_tokens))

    def chat_images(self, system, user, images, max_tokens=4000):
        """Text plus images (list of (mime, bytes)) -> (text, usage). OpenAI-shaped providers only (used by
        --check-layout to send rendered pages to a vision model)."""
        if not hasattr(self, '_chat_images'):
            raise ProviderError(f'{self.name}: image input is only wired for OpenAI-compatible providers '
                                f'(nebius, openai, openai-compatible, ollama)')
        return self._retrying(lambda: self._chat_images(system, user, images, max_tokens))

    def _retrying(self, call):
        delay = 2.0
        for attempt in range(self.max_retries + 1):
            if self.min_interval:
                gap = self._last + self.min_interval - time.time()
                if gap > 0:
                    self.sleep(gap)
                self._last = time.time()
            try:
                return call()
            except RetryableError as e:
                if attempt == self.max_retries:
                    raise ProviderError(f'{self.name}: gave up after {attempt + 1} tries: {e}')
                wait = e.retry_after if e.retry_after else delay * (0.75 + random.random() / 2)
                self.on_retry(attempt + 1, wait, e)
                self.sleep(min(wait, 120))
                delay = min(delay * 2, 60)

    def on_retry(self, n, wait, err):
        pass


class OpenAI(Provider):
    name = 'openai'
    key_required = True

    def _chat(self, system, user, max_tokens):
        return self._send(system, user)

    def _chat_images(self, system, user, images, max_tokens):
        content = [{'type': 'text', 'text': user}]
        for mime, data in images:
            content.append({'type': 'image_url', 'image_url': {
                'url': f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')}})
        return self._send(system, content, max_tokens)

    def _send(self, system, user, max_tokens=None):
        body = {'model': self.model, 'messages': [{'role': 'system', 'content': system},
                                                  {'role': 'user', 'content': user}]}
        if max_tokens:
            body['max_tokens'] = max_tokens
        jm = self.json_mode if self.json_mode is not None else (self.name == 'openai')
        if jm:
            body['response_format'] = {'type': 'json_object'}
        headers = {}
        k = self.key(required=self.key_required)
        if k:
            headers['Authorization'] = 'Bearer ' + k
        r = self.transport(self.base + '/chat/completions', headers, body)
        try:
            text = r['choices'][0]['message']['content'] or ''
        except (KeyError, IndexError, TypeError):
            raise RetryableError(f'unexpected answer: {str(r)[:300]}')
        u = r.get('usage') or {}
        return text, {'in': u.get('prompt_tokens', 0), 'out': u.get('completion_tokens', 0)}


    def list_models(self):
        """Model ids the endpoint serves (GET /models), sorted."""
        headers = {}
        k = self.key(required=self.key_required)
        if k:
            headers['Authorization'] = 'Bearer ' + k
        r = self.transport(self.base + '/models', headers, None)
        try:
            return sorted(m['id'] for m in r['data'])
        except (KeyError, TypeError):
            raise ProviderError(f'unexpected answer: {str(r)[:300]}')


class OpenAICompatible(OpenAI):
    """OpenRouter, Mistral, Ollama, LM Studio, llama.cpp server... any /chat/completions endpoint."""
    name = 'openai-compatible'
    key_required = False


class Nebius(OpenAI):
    """Nebius Token Factory (open models: Qwen, DeepSeek, GLM, Kimi, NVIDIA Nemotron...), called directly.

    region='eu-north1' etc. sends requests straight to that region's URL; without it the global URL is used, which
    Nebius routes to wherever the model runs. Public endpoints don't guarantee a region (dedicated endpoints do).
    """
    name = 'nebius'
    key_required = True

    def __init__(self, *a, region=None, **kw):
        if region:
            if not _REGION.match(region):
                raise ProviderError(f'bad --region {region!r} (expected something like eu-north1)')
            if kw.get('base_url'):
                raise ProviderError('give --region or --base-url, not both')
            kw['base_url'] = NEBIUS_REGION_URL.format(region=region)
        super().__init__(*a, **kw)


class Ollama(OpenAICompatible):
    """Local Ollama (offline): openai-compatible with Ollama's default address and no key."""
    name = 'ollama'


class Anthropic(Provider):
    name = 'anthropic'

    def _chat(self, system, user, max_tokens):
        body = {'model': self.model, 'max_tokens': max_tokens, 'system': system,
                'messages': [{'role': 'user', 'content': user}]}
        headers = {'x-api-key': self.key(), 'anthropic-version': '2023-06-01'}
        r = self.transport(self.base + '/messages', headers, body)
        try:
            text = ''.join(b.get('text', '') for b in r['content'] if b.get('type') == 'text')
        except (KeyError, TypeError):
            raise RetryableError(f'unexpected answer: {str(r)[:300]}')
        u = r.get('usage') or {}
        return text, {'in': u.get('input_tokens', 0), 'out': u.get('output_tokens', 0)}


class Gemini(Provider):
    name = 'gemini'

    def _chat(self, system, user, max_tokens):
        body = {'systemInstruction': {'parts': [{'text': system}]},
                'contents': [{'role': 'user', 'parts': [{'text': user}]}],
                'generationConfig': {'responseMimeType': 'application/json', 'maxOutputTokens': max_tokens}}
        headers = {'x-goog-api-key': self.key()}
        r = self.transport(f'{self.base}/models/{self.model}:generateContent', headers, body)
        try:
            text = ''.join(p.get('text', '') for p in r['candidates'][0]['content']['parts'] if not p.get('thought'))
        except (KeyError, IndexError, TypeError):
            raise RetryableError(f'unexpected answer: {str(r)[:300]}')
        u = r.get('usageMetadata') or {}
        return text, {'in': u.get('promptTokenCount', 0),
                      'out': u.get('candidatesTokenCount', 0) + u.get('thoughtsTokenCount', 0)}


PROVIDERS = {c.name: c for c in (OpenAI, OpenAICompatible, Ollama, Nebius, Anthropic, Gemini)}


def make(name, **kw):
    if name not in PROVIDERS:
        raise ProviderError(f'unknown provider {name}; choose one of {", ".join(PROVIDERS)}')
    return PROVIDERS[name](**kw)
