"""Kosten pro LLM-Aufruf (USD). Preise: Anthropic-Liste Dez. 2026, pro 1 Mio. Tokens.
Cache-Schreiben (5 min) = 1,25 × Eingabe; Batch API = 50 % auf alle Token-Arten.
Unbekannte Modelle (Gemini, Ollama, …) werden mit 0 verbucht; das Dashboard nennt die Zahl solcher Aufrufe („ohne Preis“)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01),     # bis 100K Eingabe-Tokens; darüber teurer, kommt hier nicht vor
    "claude-haiku-4-5": Price(1.00, 5.00, 0.10),
    "claude-sonnet-5-6": Price(2.00, 10.00, 0.10),
    "claude-sonnet-5-5": Price(2.00, 10.00, 0.10),
    "claude-sonnet-5": Price(2.00, 10.00, 0.20),
    "claude-opus-5-6": Price(4.00, 20.00, 0.20),
    "claude-opus-5-5": Price(4.00, 20.00, 0.20),
    "claude-opus-5": Price(5.00, 25.00, 0.50),
    "claude-opus-4-8": Price(5.00, 25.00, 0.50),
    "claude-fable-5-2": Price(8.00, 40.00, 0.20),
}
CACHE_WRITE_FACTOR = 1.25
BATCH_FACTOR = 0.5


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0


def cost_usd(model: str, usage: Usage, batch: bool = False) -> float | None:
    """None = Preis unbekannt."""
    p = PRICES.get(model)
    if p is None:
        return None
    total = (usage.input_tokens * p.input + usage.output_tokens * p.output
             + usage.cache_write_tokens * p.input * CACHE_WRITE_FACTOR + usage.cache_read_tokens * p.cache_read) / 1_000_000
    return total * (BATCH_FACTOR if batch else 1.0)
