"""Prompt files: load, validate and render (TRD §6.2; PROMPTS.md §0, §0.2).

A prompt file `pipeline/ai/prompts/<job>.md` is YAML front matter, then `<system>...</system>`
and `<user>...</user>`. Two kinds of `{{ }}` marker:

- `{{> name}}` includes `_shared/<name>.md` (one level, resolved when the file is loaded).
- `{{var}}` is a variable (`[a-z][a-z0-9_]*`), filled by `Prompt.render`. A missing or an
  unexpected variable is an error. Values are inserted literally, in one pass: a value that
  contains `{{x}}` or `</source>` is never expanded or interpreted. Source text goes through
  `wrap_source`, which also keeps it from closing its own `<source>` tag (SEC-09).
"""

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Annotated, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticValidationError

from pipeline.errors import SinceWhenError

__all__ = [
    "SCHEMAS",
    "Prompt",
    "PromptError",
    "Rendered",
    "escape_source_tags",
    "load_prompt",
    "load_prompts",
    "wrap_source",
    "wrap_source_attrs",
]

PROMPTS_DIR: Final = Path(__file__).parent / "prompts"
SHARED_DIR: Final = "_shared"

# Output-schema name -> model. The only way a front-matter `output_schema` is resolved; names are
# never imported. T-M2-05 registers each job's wire model here.
SCHEMAS: Final[dict[str, type[BaseModel]]] = {}

_VAR = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
_INCLUDE = re.compile(r"\{\{>\s*([a-z][a-z0-9_]*)\s*\}\}")
_ANY_MARKER = re.compile(r"\{\{.*?\}\}", re.DOTALL)
_FRONT = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_BODY = re.compile(r"\A\s*<system>(.*?)</system>\s*<user>(.*?)</user>\s*\Z", re.DOTALL)
_SOURCE_TAG = re.compile(r"<(/?\s*source)", re.IGNORECASE)


class PromptError(SinceWhenError):
    """A prompt file is invalid, or a render call does not match its variables."""


class _FrontMatter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    job: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    version: Annotated[int, Field(ge=1)]
    output_schema: Annotated[str, Field(min_length=1)]
    temperature: Annotated[float, Field(ge=0, le=2)]
    max_output_tokens: Annotated[int, Field(gt=0)]


@dataclass(frozen=True)
class Rendered:
    system: str
    user: str


@dataclass(frozen=True)
class Prompt:
    job: str
    version: int
    output_schema: type[BaseModel]
    schema_name: str
    temperature: float
    max_output_tokens: int
    system_template: str
    user_template: str

    @property
    def variables(self) -> frozenset[str]:
        found = _VAR.findall(self.system_template) + _VAR.findall(self.user_template)
        return frozenset(found)

    def render(self, values: Mapping[str, str]) -> Rendered:
        """Fill the variables. Missing or extra names raise `PromptError`; values are literal."""
        expected = self.variables
        given = set(values)
        if expected - given:
            raise PromptError(f"{self.job}: missing variables {sorted(expected - given)}")
        if given - expected:
            raise PromptError(f"{self.job}: unexpected variables {sorted(given - expected)}")
        for name, value in values.items():
            if not isinstance(value, str):
                raise PromptError(f"{self.job}: variable {name!r} must be a string")

        def fill(match: re.Match[str]) -> str:
            return values[match.group(1)]

        return Rendered(_VAR.sub(fill, self.system_template), _VAR.sub(fill, self.user_template))


def escape_source_tags(text: str) -> str:
    """A literal `<source` or `</source` (any case) becomes `&lt;source` / `&lt;/source`."""
    return _SOURCE_TAG.sub(r"&lt;\1", text)


def wrap_source_attrs(attrs: Mapping[str, str], text: str) -> str:
    """`wrap_source` with a caller-chosen attribute list (PROMPTS.md §1: `section_label`,
    §3: `also_in`). Same escaping."""
    rendered = " ".join(f'{n}="{html.escape(v, quote=True)}"' for n, v in attrs.items())
    return f"<source {rendered}>\n{escape_source_tags(text)}\n</source>"


def wrap_source(item_id: str, outlet: str, published_at: str, text: str) -> str:
    """PROMPTS.md §0.2: source text as data. A literal `<source` or `</source` inside the text
    (any case) is turned into `&lt;source` / `&lt;/source`, so it cannot open or close the tag.
    The attributes are HTML-escaped."""
    attrs = {"id": item_id, "outlet": outlet, "published": published_at}
    return wrap_source_attrs(attrs, text)


def _register_jobs() -> None:
    """Importing `pipeline.ai.jobs` fills `SCHEMAS` (T-M2-05). Lazy: jobs imports this module."""
    import pipeline.ai.jobs  # noqa: F401


def _resolve_includes(text: str, shared: Path, where: str) -> str:
    def include(match: re.Match[str]) -> str:
        path = shared / f"{match.group(1)}.md"
        if not path.is_file():
            raise PromptError(f"{where}: unknown include {match.group(1)!r}")
        block = path.read_text(encoding="utf-8").rstrip("\n")
        if _ANY_MARKER.search(block):
            raise PromptError(f"{where}: shared block {match.group(1)!r} contains '{{{{'")
        return block

    return _INCLUDE.sub(include, text)


def _check_markers(text: str, where: str) -> None:
    for marker in _ANY_MARKER.findall(text):
        if not _VAR.fullmatch(marker):
            raise PromptError(f"{where}: malformed marker {marker!r}")
    if "{{" in _ANY_MARKER.sub("", text):
        raise PromptError(f"{where}: unclosed '{{{{' marker")


def load_prompt(path: Path, schemas: Mapping[str, type[BaseModel]] | None = None) -> Prompt:
    """Load and validate one prompt file. Raises `PromptError` on any problem."""
    if schemas is None:
        _register_jobs()
    registry = SCHEMAS if schemas is None else schemas
    where = path.name
    try:
        raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as exc:
        raise PromptError(f"{where}: cannot read file ({type(exc).__name__})") from None
    split = _FRONT.match(raw)
    if split is None:
        raise PromptError(f"{where}: missing '---' front matter")
    try:
        data = yaml.safe_load(split.group(1))
    except yaml.YAMLError:
        raise PromptError(f"{where}: front matter is not valid YAML") from None
    if not isinstance(data, dict):
        raise PromptError(f"{where}: front matter must be a mapping")
    try:
        front = _FrontMatter.model_validate(data)
    except PydanticValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()
        )
        raise PromptError(f"{where}: front matter: {problems}") from None
    if front.job != path.stem:
        raise PromptError(f"{where}: job {front.job!r} does not match the file name")
    model = registry.get(front.output_schema)
    if model is None:
        raise PromptError(f"{where}: unknown output_schema {front.output_schema!r}")
    body = _BODY.match(split.group(2))
    if body is None:
        raise PromptError(f"{where}: body must be <system>...</system> then <user>...</user>")
    shared = path.parent / SHARED_DIR
    system = _resolve_includes(body.group(1).strip("\n"), shared, where)
    user = _resolve_includes(body.group(2).strip("\n"), shared, where)
    _check_markers(system, where)
    _check_markers(user, where)
    return Prompt(
        job=front.job,
        version=front.version,
        output_schema=model,
        schema_name=front.output_schema,
        temperature=front.temperature,
        max_output_tokens=front.max_output_tokens,
        system_template=system,
        user_template=user,
    )


def load_prompts(
    directory: Path | None = None, schemas: Mapping[str, type[BaseModel]] | None = None
) -> dict[str, Prompt]:
    """Load every `<job>.md` in `directory` (default: `pipeline/ai/prompts/`); fail fast.

    The default call is cached for the process; pass `directory` for fixtures."""
    if directory is None and schemas is None:
        return dict(_default_prompts())
    return _load_dir(directory if directory is not None else PROMPTS_DIR, schemas)


@cache
def _default_prompts() -> Mapping[str, Prompt]:
    _register_jobs()
    return _load_dir(PROMPTS_DIR, None)


def _load_dir(directory: Path, schemas: Mapping[str, type[BaseModel]] | None) -> dict[str, Prompt]:
    return {p.stem: load_prompt(p, schemas) for p in sorted(directory.glob("*.md"))}
