from __future__ import annotations

import csv
import itertools
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

NAMES_CSV_PATH = Path(__file__).with_name("names.csv")

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")

_TRANSLIT_OPTIONS: dict[str, tuple[str, ...]] = {
    "а": ("a",),
    "б": ("b",),
    "в": ("v",),
    "г": ("g",),
    "д": ("d",),
    "е": ("e", "ye"),
    "ё": ("e", "yo"),
    "ж": ("zh", "j"),
    "з": ("z",),
    "и": ("i", "y", ""),
    "й": ("y", "i", "j", ""),
    "к": ("k",),
    "л": ("l",),
    "м": ("m",),
    "н": ("n",),
    "о": ("o",),
    "п": ("p",),
    "р": ("r",),
    "с": ("s",),
    "т": ("t",),
    "у": ("u",),
    "ф": ("f",),
    "х": ("kh", "h"),
    "ц": ("ts", "c", "tc"),
    "ч": ("ch", "tch"),
    "ш": ("sh",),
    "щ": ("shch", "sch"),
    "ъ": ("",),
    "ы": ("y", "i"),
    "ь": ("",),
    "э": ("e",),
    "ю": ("yu", "iu", "u"),
    "я": ("ya", "ia", "ja"),
}

_MAX_TRANSLIT_VARIANTS = 256


def _normalize_char(ch: str) -> str:
    code = ord(ch)
    if 0x0400 <= code <= 0x04FF:
        return "е" if ch == "ё" else ch
    decomposed = unicodedata.normalize("NFKD", ch)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize_token(token: str) -> str:
    folded = unicodedata.normalize("NFKC", str(token or "")).casefold()
    normalized = "".join(_normalize_char(ch) for ch in folded)
    return normalized.strip()


def tokenize_name(value: Optional[str]) -> list[str]:
    tokens: list[str] = []
    for match in _WORD_RE.finditer(str(value or "")):
        token = normalize_token(match.group(0))
        if token:
            tokens.append(token)
    return tokens


def normalize_username(value: Optional[str]) -> str:
    return str(value or "").strip().lstrip("@").strip().casefold()


@lru_cache(maxsize=20000)
def translit_variants(token: str) -> frozenset[str]:
    normalized = normalize_token(token)
    if not normalized or not _CYRILLIC_RE.search(normalized):
        return frozenset({normalized}) if normalized else frozenset()
    options: list[tuple[str, ...]] = []
    for ch in normalized:
        if _CYRILLIC_RE.match(ch):
            options.append(_TRANSLIT_OPTIONS.get(ch, (ch,)))
        else:
            options.append((ch,))
    variants: list[str] = []
    seen: set[str] = set()
    for combo in itertools.product(*options):
        value = "".join(combo)
        if value and value not in seen:
            seen.add(value)
            variants.append(value)
            if len(variants) >= _MAX_TRANSLIT_VARIANTS:
                break
    return frozenset(variants)


@lru_cache(maxsize=20000)
def script_variants(token: str) -> frozenset[str]:
    normalized = normalize_token(token)
    if not normalized:
        return frozenset()
    result = {normalized}
    if _CYRILLIC_RE.search(normalized):
        result.update(translit_variants(normalized))
    return frozenset(result)


class NameIndex:
    def __init__(self, mapping: dict[str, frozenset[str]]):
        self._mapping = mapping

    @classmethod
    def from_csv(cls, path: Path = NAMES_CSV_PATH) -> "NameIndex":
        mapping: dict[str, set[str]] = {}
        with Path(path).open(
            "r", encoding="utf-8-sig", newline=""
        ) as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                name = (row.get("name") or "").strip()
                if not name:
                    continue
                canonical = " ".join(tokenize_name(name)) or normalize_token(
                    name
                )
                if not canonical:
                    continue
                forms = [name]
                slug = (row.get("slug") or "").strip()
                if slug:
                    forms.append(slug)
                for field in ("short_forms", "international_forms"):
                    raw = row.get(field) or ""
                    for part in raw.split(";"):
                        part = part.strip()
                        if part:
                            forms.append(part)
                for form in forms:
                    tokens = tokenize_name(form)
                    if not tokens:
                        continue
                    candidates = set(tokens)
                    if len(tokens) > 1:
                        candidates.add(" ".join(tokens))
                    for token in candidates:
                        keys = set(script_variants(token))
                        keys.add(token)
                        for key in keys:
                            mapping.setdefault(key, set()).add(canonical)
        frozen = {key: frozenset(values) for key, values in mapping.items()}
        return cls(frozen)

    def canonicals(self, token: str) -> frozenset[str]:
        normalized = normalize_token(token)
        if not normalized:
            return frozenset()
        return self._mapping.get(normalized, frozenset())

    def size(self) -> int:
        return len(self._mapping)


@lru_cache(maxsize=4)
def _load_name_index_cached(path: str) -> NameIndex:
    return NameIndex.from_csv(Path(path))


_EMPTY_NAME_INDEX = NameIndex({})


def load_name_index(path: Optional[str | Path] = None) -> NameIndex:
    resolved = Path(path) if path is not None else NAMES_CSV_PATH
    if not resolved.exists():
        return _EMPTY_NAME_INDEX
    return _load_name_index_cached(str(resolved))


def get_name_index() -> NameIndex:
    return load_name_index()


@dataclass(frozen=True)
class UserNameData:
    user: Any
    user_id: int
    username_norm: str
    all_tokens: tuple[str, ...]
    given_tokens: tuple[str, ...]
    surname_tokens: tuple[str, ...]


def build_user_name_data(user: Any) -> UserNameData:
    first_tokens = tuple(tokenize_name(getattr(user, "first_name", None)))
    last_tokens = tuple(tokenize_name(getattr(user, "last_name", None)))
    if last_tokens:
        given = first_tokens
        surname = last_tokens
    elif len(first_tokens) >= 2:
        given = first_tokens[:1]
        surname = first_tokens[1:]
    else:
        given = first_tokens
        surname = ()
    return UserNameData(
        user=user,
        user_id=int(getattr(user, "id")),
        username_norm=normalize_username(getattr(user, "username", None)),
        all_tokens=first_tokens + last_tokens,
        given_tokens=given,
        surname_tokens=surname,
    )


def _token_matches(token: str, candidates: Iterable[str], index: NameIndex) -> bool:
    norm = normalize_token(token)
    if not norm:
        return False
    left_canon = index.canonicals(norm)
    left_variants = script_variants(norm)
    for candidate in candidates:
        cand_norm = normalize_token(candidate)
        if not cand_norm:
            continue
        right_canon = index.canonicals(cand_norm)
        if left_canon and right_canon and (left_canon & right_canon):
            return True
        if left_variants & script_variants(cand_norm):
            return True
    return False


def _initial_matches(initial: str, surname_tokens: Iterable[str]) -> bool:
    initial_norm = normalize_token(initial)
    if len(initial_norm) != 1:
        return False
    initial_first = {v[0] for v in script_variants(initial_norm) if v}
    if not initial_first:
        return False
    for surname in surname_tokens:
        surname_norm = normalize_token(surname)
        if not surname_norm:
            continue
        surname_first = {
            v[0] for v in script_variants(surname_norm) if v
        }
        if initial_first & surname_first:
            return True
    return False


def _score_query(
    tokens: list[str],
    initial_token: Optional[str],
    data: UserNameData,
    index: NameIndex,
) -> int:
    if not tokens and initial_token is None:
        return 0
    if data.given_tokens and tokens and initial_token is not None:
        if _token_matches(tokens[0], data.given_tokens, index) or any(
            _token_matches(tok, data.given_tokens, index) for tok in tokens
        ):
            if _initial_matches(initial_token, data.surname_tokens):
                return 700
    if len(tokens) >= 2:
        for i in range(len(tokens)):
            for j in range(i + 1, len(tokens)):
                a, b = tokens[i], tokens[j]
                a_given = _token_matches(a, data.given_tokens, index)
                b_given = _token_matches(b, data.given_tokens, index)
                a_surname = _token_matches(a, data.surname_tokens, index)
                b_surname = _token_matches(b, data.surname_tokens, index)
                if (a_given and b_surname) or (b_given and a_surname):
                    return 800
    if len(tokens) == 1 and initial_token is None:
        token = tokens[0]
        if _token_matches(token, data.given_tokens, index):
            return 600
        if _token_matches(token, data.surname_tokens, index):
            return 500
    return 0


def _is_excluded(user: Any, admin_id: int, exclude_ids: set[int]) -> bool:
    try:
        uid = int(getattr(user, "id"))
    except (TypeError, ValueError):
        return True
    if uid == int(admin_id):
        return True
    if bool(getattr(user, "is_admin", False)):
        return True
    return uid in exclude_ids


def match_candidate(
    query: str,
    users: Iterable[Any],
    admin_id: int = 0,
    exclude_ids: Iterable[int] = (),
    index: Optional[NameIndex] = None,
) -> Any | None:
    raw = (query or "").strip()
    if not raw:
        return None
    excluded = {int(v) for v in exclude_ids}
    eligible = [
        user for user in users if not _is_excluded(user, admin_id, excluded)
    ]
    if not eligible:
        return None
    eligible.sort(key=lambda u: int(getattr(u, "id")))

    if raw.startswith("@"):
        username = normalize_username(raw)
        if not username:
            return None
        for user in eligible:
            if normalize_username(getattr(user, "username", None)) == username:
                return user
        return None

    if not any(ch.isspace() for ch in raw):
        username = normalize_username(raw)
        if username:
            for user in eligible:
                if (
                    normalize_username(getattr(user, "username", None))
                    == username
                ):
                    return user

    tokens = tokenize_name(raw)
    if not tokens:
        return None
    initial_token: Optional[str] = None
    name_tokens = tokens
    if len(tokens) >= 2 and len(tokens[-1]) == 1:
        initial_token = tokens[-1]
        name_tokens = tokens[:-1]
    if not name_tokens:
        return None

    idx = index or get_name_index()
    best_user: Any | None = None
    best_score = 0
    best_id: int | None = None
    for user in eligible:
        data = build_user_name_data(user)
        score = _score_query(name_tokens, initial_token, data, idx)
        if score <= 0:
            continue
        if score > best_score or (
            score == best_score
            and (best_id is None or data.user_id < best_id)
        ):
            best_user = user
            best_score = score
            best_id = data.user_id
    return best_user


find_candidate = match_candidate
find_user_candidate = match_candidate
match_user = match_candidate
