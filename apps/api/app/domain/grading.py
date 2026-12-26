"""Pure deterministic grading for IELTS Reading & Listening objective questions."""

from __future__ import annotations

import re


_SPELLING_EQUIVALENTS = {
    "colour": "color",
    "colours": "colors",
    "centre": "center",
    "centres": "centers",
    "organise": "organize",
    "organised": "organized",
    "organising": "organizing",
    "organisation": "organization",
    "organisations": "organizations",
    "programme": "program",
    "programmes": "programs",
    "travelling": "traveling",
    "travelled": "traveled",
    "analyse": "analyze",
    "analysed": "analyzed",
    "analysing": "analyzing",
    "behaviour": "behavior",
    "behaviours": "behaviors",
    "favour": "favor",
    "favours": "favors",
    "labour": "labor",
    "harbour": "harbor",
    "neighbour": "neighbor",
    "neighbours": "neighbors",
    "honour": "honor",
    "flavour": "flavor",
    "humour": "humor",
    "metre": "meter",
    "metres": "meters",
    "kilometre": "kilometer",
    "kilometres": "kilometers",
    "litre": "liter",
    "litres": "liters",
    "fibre": "fiber",
    "fibres": "fibers",
    "catalogue": "catalog",
    "dialogue": "dialog",
    "practise": "practice",
    "defence": "defense",
    "offence": "offense",
    "licence": "license",
    "theatre": "theater",
    "recognise": "recognize",
    "recognised": "recognized",
    "realise": "realize",
    "realised": "realized",
    "minimise": "minimize",
    "maximise": "maximize",
    "specialise": "specialize",
    "characterise": "characterize",
    "emphasise": "emphasize",
    "cancelled": "canceled",
    "cancelling": "canceling",
    "labelled": "labeled",
    "labelling": "labeling",
    "modelled": "modeled",
    "modelling": "modeling",
    "grey": "gray",
    "tyre": "tire",
    "tyres": "tires",
    "aluminium": "aluminum",
    "jewellery": "jewelry",
    "cheque": "check",
    "enrol": "enroll",
    "enrolment": "enrollment",
    "fulfil": "fulfill",
    "fulfilment": "fulfillment",
}

_TFNG_ALIASES = {
    "t": "true",
    "true": "true",
    "f": "false",
    "false": "false",
    "ng": "not given",
    "n/g": "not given",
    "not given": "not given",
    "notgiven": "not given",
    "not_given": "not given",
    "y": "yes",
    "yes": "yes",
    "n": "no",
    "no": "no",
}

_UNITS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}

_TENS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}


_NUM_WORD_TOKENS = set(_UNITS) | set(_TENS) | {"hundred", "thousand"}

_OPTION_KEY_RE = re.compile(
    r"^\s*([a-z]|(?:ix|iv|v?i{1,3}|x))(?:\s*[\.\)\:]\s*(.*))?$",
    re.IGNORECASE,
)


def _words_to_number_str(text: str) -> str | None:
    """Convert English number words (0..999999) such as 'thirty-eight', 'a hundred', or 'three point five' to digits."""
    raw_tokens = [t for t in re.split(r"[\s\u2010-\u2015-]+", text.strip().lower()) if t]
    if not raw_tokens:
        return None

    # Handle spoken decimals such as 'three point five' -> '3.5'
    if "point" in raw_tokens:
        idx = raw_tokens.index("point")
        if idx > 0 and idx < len(raw_tokens) - 1 and raw_tokens.count("point") == 1:
            int_part = _words_to_number_str(" ".join(raw_tokens[:idx]))
            frac_tokens = raw_tokens[idx + 1 :]
            if int_part is not None and all(t in _UNITS and _UNITS[t] < 10 for t in frac_tokens):
                frac_digits = "".join(str(_UNITS[t]) for t in frac_tokens)
                return f"{int_part}.{frac_digits}"
        return None

    # Normalize leading article before magnitude ('a hundred' -> 'one hundred', 'a thousand' -> 'one thousand')
    if raw_tokens[0] == "a" and len(raw_tokens) >= 2 and raw_tokens[1] in {"hundred", "thousand"}:
        raw_tokens = ["one", *raw_tokens[1:]]

    tokens = [t for t in raw_tokens if t != "and"]
    if not tokens:
        return None
    total = 0
    current = 0
    matched_any = False
    for tok in tokens:
        if tok in _UNITS:
            current += _UNITS[tok]
            matched_any = True
        elif tok in _TENS:
            current += _TENS[tok]
            matched_any = True
        elif tok == "hundred":
            current = (current or 1) * 100
            matched_any = True
        elif tok == "thousand":
            total += (current or 1) * 1000
            current = 0
            matched_any = True
        else:
            return None
    return str(total + current) if matched_any else None


def _replace_number_word_spans(tokens: list[str]) -> list[str]:
    """Convert contiguous English number-word spans anywhere in a token list into digits."""
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        starts_num = tok in _NUM_WORD_TOKENS or (
            tok == "a" and i + 1 < n and tokens[i + 1] in {"hundred", "thousand"}
        )
        if not starts_num:
            out.append(tok)
            i += 1
            continue

        j = i + 1
        while j < n:
            nxt = tokens[j]
            if nxt in _NUM_WORD_TOKENS:
                j += 1
            elif (
                nxt == "and"
                and j > i
                and tokens[j - 1] in {"hundred", "thousand"}
                and j + 1 < n
                and tokens[j + 1] in _NUM_WORD_TOKENS
            ):
                j += 1
            elif (
                nxt == "point"
                and j + 1 < n
                and tokens[j + 1] in _UNITS
                and _UNITS[tokens[j + 1]] < 10
            ):
                j += 1
                while j < n and tokens[j] in _UNITS and _UNITS[tokens[j]] < 10:
                    j += 1
                break
            else:
                break

        span = tokens[i:j]
        converted = _words_to_number_str(" ".join(span))
        if converted is not None:
            out.append(converted)
        else:
            out.extend(span)
        i = j
    return out


def _canonical_numeric(token: str) -> str:
    """Preserve real decimals (2.4 != 24) and clock times (4.30) while equating 2.0 == 2."""
    if re.fullmatch(r"\d+\.0+", token):
        return token.split(".")[0]
    return token


def _decimal_variant(norm: str) -> str:
    """Canonicalize decimal tokens (12.50 -> 12.5, .5 -> 0.5) without altering clock colons (4:30)."""
    def _fix(match: re.Match[str]) -> str:
        raw = match.group(0)
        if raw.startswith("."):
            raw = "0" + raw
        whole, frac = raw.split(".", 1)
        frac = frac.rstrip("0")
        return f"{whole}.{frac}" if frac else whole

    return re.sub(r"(?<!\w)(?:\d+\.\d+|\.\d+)\b", _fix, norm)


def normalize_answer(text: str) -> str:
    """Normalize a student or key answer for fair IELTS matching (UK/US, decimals, currency, numbers)."""
    cleaned = (text or "").strip().lower()
    # Strip currency symbols & thousands commas between digits (e.g. £38 -> 38, 1,400 -> 1400)
    cleaned = re.sub(r"[£$€¥]", "", cleaned)
    cleaned = re.sub(r"(?<=\d),(?=\d)", "", cleaned)
    # Replace ASCII and Unicode hyphens/dashes with spaces so 'thirty-eight' / 'thirty–eight' match
    cleaned = re.sub(r"[\u2010-\u2015-]", " ", cleaned)
    # Preserve decimal points between digits (3.5, 12.50) and leading decimals (.5),
    # while converting letter-adjacent or sentence-ending periods (Mr., No.5, 12.) to spaces
    cleaned = re.sub(r"(?<!\d)\.(?!\d)", " ", cleaned)
    cleaned = re.sub(r"(?<=\d)\.(?!\d)", " ", cleaned)
    cleaned = re.sub(r"(?<=[a-z])\.(?=\d)", " ", cleaned)
    cleaned = re.sub(r"[^\w\s:./]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Check if the whole phrase is an English number word
    as_num = _words_to_number_str(cleaned)
    if as_num is not None:
        return as_num

    tokens = [_canonical_numeric(_SPELLING_EQUIVALENTS.get(tok, tok)) for tok in cleaned.split(" ") if tok]
    tokens = _replace_number_word_spans(tokens)
    return " ".join(tokens)


def _time_variant(norm: str) -> str:
    """Normalize clock time separator (4.30 <-> 4:30) without corrupting non-time decimals."""
    return re.sub(r"\b(\d{1,2})\.(\d{2})\b", r"\1:\2", norm)


def _strip_leading_article(norm: str) -> str:
    for art in ("a ", "an ", "the "):
        if norm.startswith(art) and len(norm) > len(art):
            return norm[len(art) :]
    return norm


def _extract_option_key_and_body(raw: str) -> tuple[str | None, str | None]:
    """Extract an option letter/Roman numeral key (e.g. 'B' from 'B. Only before noon') and optional body text."""
    m = _OPTION_KEY_RE.match((raw or "").strip())
    if not m:
        return None, None
    key = m.group(1).lower()
    body_raw = m.group(2)
    body = normalize_answer(body_raw) if body_raw else None
    return key, body or None


def grade_objective_question(
    user_answer: str,
    accepted_answers: list[str],
    question_type: str = "FILL_BLANK",
) -> bool:
    """Deterministically grade Reading/Listening answers with official IELTS tolerances."""
    norm_user = normalize_answer(user_answer)
    if not norm_user:
        return False

    qtype = (question_type or "FILL_BLANK").upper()
    if qtype in {"TFNG", "YNNG"}:
        norm_user = _TFNG_ALIASES.get(norm_user, norm_user)
        accepted_norm = {_TFNG_ALIASES.get(normalize_answer(a), normalize_answer(a)) for a in accepted_answers}
        return norm_user in accepted_norm

    if qtype in {"MCQ", "MATCHING_HEADINGS", "MATCHING", "MAP_LABEL"}:
        # Match exact option text, option body without prefix, OR genuine option letter/Roman numeral key
        accepted_norm = {normalize_answer(a) for a in accepted_answers}
        if norm_user in accepted_norm:
            return True
        user_key, user_body = _extract_option_key_and_body(user_answer)
        accepted_keys: set[str] = set()
        accepted_bodies: set[str] = set()
        for a in accepted_answers:
            ak, ab = _extract_option_key_and_body(a)
            if ak:
                accepted_keys.add(ak)
            if ab:
                accepted_bodies.add(ab)
        if user_key and user_key in accepted_keys:
            return True
        if norm_user in accepted_bodies or (user_body and user_body in accepted_bodies):
            return True
        return False

    accepted_norm = {normalize_answer(a) for a in accepted_answers}
    if norm_user in accepted_norm:
        return True

    # Decimal canonical equivalence (12.50 == 12.5, .5 == 0.5) without breaking 3.5 != 35 or 4.3 != 4:30
    if _decimal_variant(norm_user) in {_decimal_variant(a) for a in accepted_norm}:
        return True

    # Time separator equivalence (4.30 == 4:30)
    if _time_variant(norm_user) in {_time_variant(a) for a in accepted_norm}:
        return True

    # One side is written as a time: swap the separator before normalizing, or '7.00' is first read as the number 7.
    if any(":" in text for text in (user_answer, *accepted_answers)):
        if normalize_answer(_time_variant(user_answer)) in {normalize_answer(_time_variant(a)) for a in accepted_answers}:
            return True

    # Allow optional leading article ('a padlock' == 'padlock') and compact postcode ('GF48LR' == 'GF4 8LR')
    user_no_art = _strip_leading_article(norm_user)
    accepted_no_art = {_strip_leading_article(a) for a in accepted_norm}
    if user_no_art in accepted_no_art:
        return True

    user_compact = norm_user.replace(" ", "")
    accepted_compact = {a.replace(" ", "") for a in accepted_norm}
    return user_compact in accepted_compact
