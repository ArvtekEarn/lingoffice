"""Prices for the --dry-run estimate. Read on the providers' own pages on 19 Dec 2026 (standard tier, per 1M
tokens, USD, prompts under the long-context threshold). Update PRICES_DATE when you change them.

  OpenAI    https://platform.openai.com/docs/pricing
  Anthropic https://platform.claude.com/docs/en/about-claude/pricing
  Gemini    https://ai.google.dev/gemini-api/docs/pricing
  EUR/USD   ECB reference rate of 18 Dec 2026: 1 EUR = 1.0704 USD
"""

PRICES_DATE = '2026-12-19'
USD_PER_EUR = 1.0704

# provider, model, input $/1M, output $/1M, token factor (newer Claude tokenizer counts ~30 % more tokens), note
PRICES = [
    ('openai', 'gpt-6-luna', 0.10, 0.50, 1.0, 'cheapest OpenAI'),
    ('openai', 'gpt-6.1-terra', 1.00, 5.00, 1.0, 'default'),
    ('openai', 'gpt-6.2-sol', 2.00, 10.00, 1.0, ''),
    ('anthropic', 'claude-haiku-5-5', 0.10, 0.50, 1.3, 'default'),
    ('anthropic', 'claude-sonnet-5-5', 2.00, 10.00, 1.3, ''),
    ('gemini', 'gemini-3.5-flash-lite', 0.30, 2.50, 1.0, 'default; free tier exists (Google may use the data)'),
    ('gemini', 'gemini-3.6-flash', 0.75, 3.75, 1.0, 'price doubles on 1 Jan 2027'),
]

CHARS_PER_TOKEN = 3.5      # European languages with markup; English alone is closer to 4
OUTPUT_EXPANSION = 1.25    # translated text is often longer (EN->FR/DE ~ +15-30 %) plus JSON quoting
PROMPT_OVERHEAD = 350      # system prompt + instructions per request, in tokens


def estimate(chars, requests, glossary_chars=0):
    """List of (provider, model, eur, note) for a job of `chars` source characters in `requests` requests."""
    tin = chars / CHARS_PER_TOKEN + requests * (PROMPT_OVERHEAD + glossary_chars / CHARS_PER_TOKEN)
    tout = chars / CHARS_PER_TOKEN * OUTPUT_EXPANSION
    rows = []
    for prov, model, pin, pout, factor, note in PRICES:
        usd = (tin * factor * pin + tout * factor * pout) / 1e6
        rows.append((prov, model, usd / USD_PER_EUR, note))
    return rows, int(tin), int(tout)


def price_of(provider, model):
    for prov, m, pin, pout, factor, _ in PRICES:
        if prov == provider and m == model:
            return pin, pout
    return None
