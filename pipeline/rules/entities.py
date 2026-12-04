"""Entity extraction helpers and alias-aware matching (TRD §7.5).

`pipeline/local_models/ner.py` returns the spaCy entities of a text. This module adds the
capitalised names spaCy can miss, and turns names into comparable keys:

- **Names are compared by key.** A key is the name with case, possessives, punctuation and extra
  spaces removed (`Apple's` and `APPLE` are both `apple`; `U.S.` is `us`), then replaced by the
  canonical name's key if `config/aliases.yaml` lists it (`AWS` -> `amazon web services`).
  Resolving is idempotent: a key resolves to itself.
- **Key entities of a text** (`EntityMatcher.key_entities`) are the keys of its spaCy entities
  plus its capitalised names. A3 counts shared key entities between two items; A4 checks that a
  fact's entities appear in the quotes that support it (`EntityMatcher.mentions`).
- **Capitalised names** are runs of capitalised words (`Tata Motors`, `GPT-5`, `AWS`), cut at
  punctuation and at the words in `stop_words` (articles, month names, headline verbs, ...). A
  run is one entity, not one entity per word: "Tata Motors" and "Hyundai Motors" must not share
  an entity because both say "Motors".

Everything here is pure: no models are loaded and nothing is read from disk.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from typing import Self

from pipeline.config import AliasesConfig
from pipeline.local_models.ner import Entity

__all__ = ["EntityMatcher", "capitalised_names", "normalise_name"]

# Typographic apostrophes (right and left single quote, modifier apostrophe, grave, acute) all
# become "'".
_QUOTES = "".join(chr(code) for code in (0x2019, 0x2018, 0x02BC, 0x60, 0xB4))
_APOSTROPHES = str.maketrans(dict.fromkeys(_QUOTES, "'"))
_POSSESSIVE = re.compile(r"(?<=\w)'s\b", re.IGNORECASE)
_ABBREVIATION_DOT = re.compile(r"(?<=[^\W\d_])\.")
_BLANKS = " " + chr(9) + chr(0xA0)
_WORD = re.compile(rf"\w+(?:[-.'{chr(0x2019)}]\w+)*")


def _normalise(text: str, *, fold: bool) -> str:
    """Unicode form, (optionally) case, possessives and punctuation removed, spaces collapsed."""
    text = unicodedata.normalize("NFKC", text)
    if fold:
        text = unicodedata.normalize("NFKC", text.casefold())
    text = _POSSESSIVE.sub("", text.translate(_APOSTROPHES))
    text = _ABBREVIATION_DOT.sub("", text).replace("'", "")
    kept = (ch if ch.isalnum() or unicodedata.category(ch).startswith("M") else " " for ch in text)
    return " ".join("".join(kept).split())


def normalise_name(name: str) -> str:
    """The comparison form of a name: folded case, no possessive, punctuation or extra spaces.

    >>> normalise_name("Apple's  U.S. arm")
    'apple us arm'
    """
    return _normalise(name, fold=True)


def _is_acronym(name: str) -> bool:
    """Written in capitals only (`AWS`, `U.S.`): these are matched case-sensitively in text, so
    that the alias `US` does not match the pronoun "us"."""
    return any(ch.isalpha() for ch in name) and not any(ch.islower() for ch in name)


def _contains(haystack: str, needle: str) -> bool:
    """Whether `needle` occurs in `haystack` as whole words (both already normalised)."""
    return f" {needle} " in f" {haystack} "


def capitalised_names(text: str, stop_words: Iterable[str] = ()) -> tuple[str, ...]:
    """Runs of capitalised words in `text`, in order of appearance, without duplicates.

    A run ends at punctuation, at a lower-case word and at any word in `stop_words` (compared
    by `normalise_name`). Runs shorter than two characters are dropped.
    """
    stops = {normalise_name(word) for word in stop_words}
    runs: list[str] = []
    start = end = -1
    for match in _WORD.finditer(text):
        word = match.group()
        capitalised = word[0].isupper() and normalise_name(word) not in stops
        gap = text[end : match.start()]
        joined = start >= 0 and bool(gap) and not gap.strip(_BLANKS)
        if capitalised and joined:
            end = match.end()
            continue
        if start >= 0:
            runs.append(text[start:end])
        start, end = (match.start(), match.end()) if capitalised else (-1, -1)
    if start >= 0:
        runs.append(text[start:end])
    names = (" ".join(run.split()) for run in runs)
    return tuple(dict.fromkeys(name for name in names if len(normalise_name(name)) >= 2))


class EntityMatcher:
    """Entity keys and mentions under an alias map and a stop list (TRD §7.5).

    Build it once from `config/aliases.yaml` with `EntityMatcher.from_config`.
    """

    def __init__(
        self, aliases: Mapping[str, Sequence[str]] | None = None, stop_words: Iterable[str] = ()
    ) -> None:
        self._stop_words = tuple(stop_words)
        self._canonical: dict[str, str] = {}
        # key -> (folded forms, case-sensitive acronym forms) of the entity's names
        self._forms: dict[str, tuple[set[str], set[str]]] = {}
        for canonical, variants in (aliases or {}).items():
            key = self._claim(canonical, None)
            for name in (canonical, *variants):
                self._claim(name, key)

    @classmethod
    def from_config(cls, config: AliasesConfig) -> Self:
        return cls(config.aliases, config.stop_words)

    def _claim(self, name: str, key: str | None) -> str:
        folded = normalise_name(name)
        if not folded:
            raise ValueError(f"alias {name!r} has no letters or digits")
        owner = key or folded
        if self._canonical.setdefault(folded, owner) != owner:
            raise ValueError(
                f"alias {name!r} names both {self._canonical[folded]!r} and {owner!r}; "
                "a name may map to one entity only"
            )
        folds, acronyms = self._forms.setdefault(owner, (set(), set()))
        if _is_acronym(name):
            acronyms.add(_normalise(name, fold=False))
        else:
            folds.add(folded)
        return owner

    def resolve(self, name: str) -> str:
        """The key of `name`: its normalised form, or its canonical name's if it is an alias."""
        folded = normalise_name(name)
        return self._canonical.get(folded, folded)

    def same_entity(self, a: str, b: str) -> bool:
        """Whether two names are the same entity. An empty (all-punctuation) name is nothing."""
        key = self.resolve(a)
        return bool(key) and key == self.resolve(b)

    def key_entities(self, text: str, extracted: Iterable[Entity] = ()) -> frozenset[str]:
        """Keys of the model's `extracted` entities and the capitalised names in `text`."""
        names = [entity.text for entity in extracted]
        names.extend(capitalised_names(text, self._stop_words))
        return frozenset(key for name in names if (key := self.resolve(name)))

    def mentions(self, text: str, name: str) -> bool:
        """Whether `text` mentions the entity `name` (or an alias of it) as whole words.

        Case-insensitive, except for all-capital aliases such as `US`.
        """
        key = self.resolve(name)
        if not key:
            return False
        folds, acronyms = self._forms.get(key, (set(), set()))
        haystack = normalise_name(text)
        if any(_contains(haystack, form) for form in {key, *folds}):
            return True
        exact = _normalise(text, fold=False)
        return any(_contains(exact, form) for form in acronyms)
