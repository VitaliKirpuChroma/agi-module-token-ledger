"""The price table: list prices in USD per million tokens, read from a JSON
file, matched to model ids by their longest prefix; models it does not
know stay unpriced rather than guessed."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

BUILT_IN = Path(__file__).resolve().parent / "prices.json"
DATE_SUFFIX = re.compile(r"(-|@)(20\d{6}|\d{4}-\d{2}-\d{2})$")
PROVIDER_PREFIX = re.compile(r"^(?:[a-z]{2}\.)?(?:anthropic[./]|openai/)")
VERSION_SUFFIX = re.compile(r"-v\d+(?::\d+)?$")


@dataclass(frozen=True)
class Rates:
    model: str
    input: float
    output: float
    cache_read: float
    write_5m: float
    write_1h: float


@dataclass(frozen=True)
class ModelPrice:
    key: str
    input: float
    output: float
    cache_read: float
    write_5m_x: float
    write_1h_x: float
    long_above: Optional[int] = None
    long_input: Optional[float] = None
    long_output: Optional[float] = None
    long_cache_read: Optional[float] = None

    def rates(self, long: bool = False) -> Rates:
        use_long = long and self.long_above is not None
        inp = self.long_input if use_long and self.long_input is not None else self.input
        out = self.long_output if use_long and self.long_output is not None else self.output
        read = self.long_cache_read if use_long and self.long_cache_read is not None else self.cache_read
        return Rates(self.key, inp, out, read, inp * self.write_5m_x, inp * self.write_1h_x)


def normalize(model: str) -> str:
    text = (model or "").strip().lower()
    text = text.replace("[1m]", "").strip()
    text = PROVIDER_PREFIX.sub("", text)
    text = VERSION_SUFFIX.sub("", text)
    text = DATE_SUFFIX.sub("", text)
    return text


class PriceTable:
    def __init__(self, data: dict, source: str = ""):
        self.source = source
        self.fingerprint = hashlib.sha1(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()[:12]
        default_5m = float(data.get("cache_write_5m", 1.25))
        default_1h = float(data.get("cache_write_1h", 2.0))
        self.models: Dict[str, ModelPrice] = {}
        for key, spec in (data.get("models") or {}).items():
            if not isinstance(spec, dict) or "input" not in spec or "output" not in spec:
                raise ValueError(f"price of {key} needs at least input and output")
            long = spec.get("long_context") or {}
            name = normalize(key)
            self.models[name] = ModelPrice(
                key=name, input=float(spec["input"]), output=float(spec["output"]),
                cache_read=float(spec.get("cache_read", spec["input"])),
                write_5m_x=float(spec.get("cache_write_5m", default_5m)),
                write_1h_x=float(spec.get("cache_write_1h", default_1h)),
                long_above=int(long["above"]) if long.get("above") is not None else None,
                long_input=float(long["input"]) if "input" in long else None,
                long_output=float(long["output"]) if "output" in long else None,
                long_cache_read=float(long["cache_read"]) if "cache_read" in long else None)
        self._order = sorted(self.models, key=len, reverse=True)

    @classmethod
    def load(cls, override: str = "") -> "PriceTable":
        path = Path(override).expanduser() if override.strip() else BUILT_IN
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise ValueError(f"cannot read the price table {path}: {e.strerror or e}") from None
        except ValueError as e:
            raise ValueError(f"the price table {path} is not valid JSON: {e}") from None
        return cls(data, str(path))

    def find(self, model: str) -> Optional[ModelPrice]:
        name = normalize(model)
        if not name:
            return None
        for key in self._order:
            if name == key or name.startswith(key + "-") or name.startswith(key + "."):
                return self.models[key]
        return None

    def rates(self, model: str, prompt_tokens: int = 0) -> Optional[Rates]:
        price = self.find(model)
        if price is None:
            return None
        long = price.long_above is not None and prompt_tokens > price.long_above
        return price.rates(long)

    def cost(self, model: str, input_tokens: int, output_tokens: int, cache_read: int = 0,
             write_5m: int = 0, write_1h: int = 0) -> Optional[Dict[str, float]]:
        rates = self.rates(model, input_tokens + cache_read + write_5m + write_1h)
        if rates is None:
            return None
        parts = {
            "input": input_tokens * rates.input / 1e6,
            "output": output_tokens * rates.output / 1e6,
            "cache_read": cache_read * rates.cache_read / 1e6,
            "cache_write": (write_5m * rates.write_5m + write_1h * rates.write_1h) / 1e6,
        }
        parts["total"] = sum(parts.values())
        parts["saved"] = cache_read * (rates.input - rates.cache_read) / 1e6
        parts["write_premium"] = (write_5m * (rates.write_5m - rates.input) + write_1h * (rates.write_1h - rates.input)) / 1e6
        return parts
