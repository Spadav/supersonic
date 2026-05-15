import re
from num2words import num2words

CURRENCY_MAP = {
    "$": "dollars",
    "€": "euros",
    "£": "pounds",
    "¥": "yen",
    "₹": "rupees",
}

ABBREV_MAP = {
    "M": "million",
    "B": "billion",
    "T": "trillion",
    "K": "thousand",
    "h": "hours",
    "min": "minutes",
    "s": "seconds",
    "kph": "kilometers per hour",
    "mph": "miles per hour",
    "kg": "kilograms",
    "lb": "pounds",
    "cm": "centimeters",
    "m": "meters",
    "km": "kilometers",
    "ft": "feet",
    "in": "inches",
}

# Currency: $5.2M, €100B, £2.5K
CURR_PATTERN = re.compile(r"([\$\€£¥₹])(-?\d+\.?\d*)([MBTK])?")

# Phone: (212) 555-0142 ext. 402
PHONE_PATTERN = re.compile(r"\((\d{3})\)\s*(\d{3})-(\d{4})(?:\s*ext\.?\s*(\d+))?")

# Number + abbreviation: 5.2M, 1.8B, 450K (no currency symbol)
NUM_ABBREV_PATTERN = re.compile(r"(\d+\.?\d*)\s*([MBTK])\b")

# Number + unit: 2.3h, 30kph, 5kg, 10km
UNIT_PATTERN = re.compile(r"(\d+\.?\d*)\s*(h|min|s|kph|mph|kg|lb|cm|m|km|ft|in)\b")

# Plain numbers: 123, 5.2, -10
NUM_PATTERN = re.compile(r"(-?\d+\.?\d*)")


def _num_to_words(num_str):
    if "." in num_str:
        parts = num_str.split(".")
        whole = num2words(int(parts[0]))
        decimals = " ".join(num2words(int(d)) for d in parts[1])
        return f"{whole} point {decimals}"
    try:
        return num2words(int(num_str))
    except (ValueError, TypeError):
        return num_str


def _normalize_phone(m):
    area = m.group(1)
    prefix = m.group(2)
    line = m.group(3)
    ext = m.group(4)
    parts = []
    for digit in area + prefix + line:
        parts.append(num2words(int(digit)))
    result = " ".join(parts)
    if ext:
        result += " extension " + " ".join(num2words(int(d)) for d in ext)
    return result


def _normalize_currency(m):
    symbol = m.group(1)
    amount = m.group(2)
    suffix = m.group(3)
    currency_word = CURRENCY_MAP.get(symbol, "currency")
    amount_str = _num_to_words(amount)
    if suffix:
        suffix_word = ABBREV_MAP.get(suffix, suffix)
        return f"{amount_str} {suffix_word} {currency_word}"
    return f"{amount_str} {currency_word}"


def _normalize_num_abbrev(m):
    value = m.group(1)
    suffix = m.group(2)
    value_str = _num_to_words(value)
    suffix_word = ABBREV_MAP.get(suffix, suffix)
    return f"{value_str} {suffix_word}"


def _normalize_unit(m):
    value = m.group(1)
    unit = m.group(2)
    value_str = _num_to_words(value)
    unit_word = ABBREV_MAP.get(unit, unit)
    return f"{value_str} {unit_word}"


def normalize_text(text: str, lang: str = "en") -> str:
    text = PHONE_PATTERN.sub(_normalize_phone, text)
    text = CURR_PATTERN.sub(_normalize_currency, text)
    text = NUM_ABBREV_PATTERN.sub(_normalize_num_abbrev, text)
    text = UNIT_PATTERN.sub(_normalize_unit, text)
    text = NUM_PATTERN.sub(lambda m: _num_to_words(m.group(1)), text)
    return text


if __name__ == "__main__":
    tests = [
        "The startup secured $5.2M in venture capital.",
        "The price is $450K.",
        "Revenue grew 1.8M last year.",
        "Call (212) 555-0142 ext. 402.",
        "Battery lasts 2.3h at 30kph.",
        "The number is 123.",
        "Temperature is 21.5C.",
    ]
    for t in tests:
        print(f"{t}")
        print(f"  -> {normalize_text(t)}")
        print()
