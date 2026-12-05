"""What a smoke run may write down, and the files it writes (TRD §3.4, §9.1, SEC-06).

A smoke run's output is uploaded as a GitHub Actions artifact. The repository is public and any
signed-in GitHub user can download artifacts, so everything that reaches a file goes through
`Sanitizer`:

- every string is scrubbed of secret values (all provider secrets are registered, so the account
  id is covered too) and of credential-shaped text;
- a URL that carries the Cloudflare account id is dropped;
- a value under a key such as `headers`, `prompt`, `body`, `html`, `raw` or `content` is dropped
  whatever it holds, so request headers, prompts, raw provider replies and article bodies cannot
  be written even by mistake. The one exception: `raw` keeps a short figure string such as
  "40 billion" (the `raw` field of a fact's number); see `is_figure`;
- a string is cut at `MAX_STRING` characters, a list at `MAX_ITEMS` entries, and a file at
  `MAX_FILE_BYTES`.

Only titles (cut at `TITLE_CHARS`), URLs, item ids, counts, timings, error class names and the
AI's own text from synthetic fixtures are ever put into a report. `write_stage` and
`write_summary` write `report.json` / `report.md` per stage and `summary.md`; `audit_dir` reads
the written files back and removes any that still hold a secret.
"""

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal
from urllib.parse import urlsplit, urlunsplit

from pipeline.config import ProvidersConfig
from pipeline.log import REDACTED, JsonValue, Redactor

__all__ = [
    "MAX_FILE_BYTES",
    "MAX_ITEMS",
    "MAX_STRING",
    "TITLE_CHARS",
    "Check",
    "Sanitizer",
    "SlotUse",
    "StageReport",
    "Status",
    "UsageTally",
    "audit_dir",
    "clean_urls",
    "is_figure",
    "render_stage_markdown",
    "render_summary",
    "title",
    "write_stage",
    "write_summary",
]

Status = Literal["PASS", "FAIL", "SKIPPED", "BLOCKED"]

# Guard limits of the harness, not product tunables (like the log guard in `pipeline.log`).
MAX_STRING: Final = 1000  # characters of one string; AI text from fixtures fits well below
MAX_ITEMS: Final = 200  # entries of one list or object
MAX_FILE_BYTES: Final = 256_000  # one report file
TITLE_CHARS: Final = 280  # a headline written to a report (the excerpt limit of SEC-06)
_MAX_DEPTH: Final = 10
DROPPED: Final = "[dropped]"

# A value under one of these keys is never written (the last word of the key decides).
_FORBIDDEN_WORDS: Final = frozenset(
    {
        "headers",
        "header",
        "authorization",
        "cookie",
        "cookies",
        "prompt",
        "prompts",
        "raw",
        "reply",
        "body",
        "html",
        "content",
        "secret",
        "secrets",
        "password",
        "token",
        "apikey",
    }
)
_FORBIDDEN_KEYS: Final = frozenset({"raw_text", "article_text", "full_text", "api_key", "api-key"})
# A URL with the Cloudflare account id in its path (`/accounts/<id>/...`).
_ACCOUNT_URL: Final = re.compile(r"https?://[^\s\"'<>]*/accounts/[^\s\"'<>/]+[^\s\"'<>]*")


_ANY_URL: Final = re.compile(r"https?://[^\s\"'<>]+")
# A query parameter whose name suggests a credential: its value is blanked.
_CREDENTIAL_PARAM: Final = re.compile(
    r"(?i)(key|token|secret|pass|pwd|auth|sig|session|credential|code|jwt|bearer|cookie)"
)


def _clean_url(match: re.Match[str]) -> str:
    try:
        parts = urlsplit(match.group(0))
    except ValueError:
        return "[url dropped]"
    host = parts.netloc.rsplit("@", 1)[-1]  # no user:password@
    pairs = []
    for pair in parts.query.split("&") if parts.query else []:
        name = pair.split("=", 1)[0]
        pairs.append(f"{name}=" if _CREDENTIAL_PARAM.search(name) else pair)
    return urlunsplit((parts.scheme, host, parts.path, "&".join(pairs), parts.fragment))


def clean_urls(text: str) -> str:
    """`text` with the user:password of every URL removed and credential-like query values
    blanked."""
    return _ANY_URL.sub(_clean_url, _ACCOUNT_URL.sub("[url dropped]", text))


def title(text: str) -> str:
    """A headline as it may appear in a report: one line, at most `TITLE_CHARS` characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= TITLE_CHARS else flat[: TITLE_CHARS - 1].rstrip() + "…"


# A short figure string, as extract_facts writes in `number.raw`: "40 billion", "$1.2 trillion",
# "Rs 5,000 crore", "12%", "3-5 lakh". Digits, separators, %, currency and scale words only.
MAX_FIGURE_CHARS: Final = 40
_MAX_FIGURE_DIGITS: Final = 15
_CURRENCY: Final = r"(?:[$€£¥₹]|US\$|Rs\.?|INR|USD|EUR|GBP|JPY|CNY)"
_SCALE: Final = (
    r"(?:thousand|million|billion|trillion|crores?|lakhs?|lakh crores?|[kKmMbB]n?|percent|%)"
)
_NUMBER: Final = r"\d[\d,._']*"
_FIGURE: Final = re.compile(
    rf"(?i:{_CURRENCY}\s*)?{_NUMBER}(?:\s*[-\u2013]\s*{_NUMBER})?"
    rf"(?:\s*(?i:{_SCALE}))*(?:\s*(?i:{_CURRENCY}))?"
    r"(?:\s+[A-Za-z]{1,20})?"  # one unit word, e.g. "40 billion parameters" (PROMPTS.md §3)
)


def is_figure(value: object) -> bool:
    """True for a short figure string: at most 40 characters, at most 15 digits, and only a
    number (or a range), currency marks, scale words and one unit word.
    Anything else is not a figure."""
    if not isinstance(value, str) or len(value) > MAX_FIGURE_CHARS:
        return False
    text = value.strip()
    if sum(ch.isdigit() for ch in text) > _MAX_FIGURE_DIGITS:
        return False
    return _FIGURE.fullmatch(text) is not None


def _forbidden_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _FORBIDDEN_KEYS:
        return True
    words = re.split(r"[^a-z0-9]+", lowered)
    return bool(words) and words[-1] in _FORBIDDEN_WORDS


def _figure_key(key: str) -> bool:
    """Only the key `raw` itself may carry a figure (not `raw_text`, `reply`, `body`...)."""
    return key.strip().lower() == "raw"


class Sanitizer:
    """Cleans every value before it is written (see the module docstring)."""

    def __init__(
        self,
        secrets: Iterable[str] = (),
        *,
        max_string: int = MAX_STRING,
        max_items: int = MAX_ITEMS,
        redactor: Redactor | None = None,
    ) -> None:
        self.redactor = redactor if redactor is not None else Redactor(secrets)
        self.max_string = max_string
        self.max_items = max_items

    def with_max_items(self, max_items: int) -> "Sanitizer":
        """The same sanitiser (same secrets) with a tighter list limit."""
        return Sanitizer(max_string=self.max_string, max_items=max_items, redactor=self.redactor)

    def text_block(self, value: str) -> str:
        """Like `text`, for a whole markdown file: scrubbed, but not cut (the file is capped)."""
        return self.redactor.scrub(clean_urls(value))

    def text(self, value: str) -> str:
        """`value` without secrets or account-id URLs, cut at `max_string` characters."""
        cleaned = self.redactor.scrub(clean_urls(value))
        if len(cleaned) > self.max_string:
            return f"{cleaned[: self.max_string]}…[+{len(cleaned) - self.max_string} chars]"
        return cleaned

    def clean(self, value: object, key: str | None = None, depth: int = 0) -> JsonValue:
        """`value` as JSON-ready data that is safe to write."""
        if (
            key is not None
            and _forbidden_key(key)
            and value is not None
            and not (_figure_key(key) and is_figure(value))
        ):
            return DROPPED
        if value is None or isinstance(value, bool | int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if isinstance(value, str):
            return self.text(value)
        if depth >= _MAX_DEPTH:
            return "[...]"
        if isinstance(value, Mapping):
            out: dict[str, JsonValue] = {}
            for count, (k, v) in enumerate(value.items()):
                if count >= self.max_items:
                    out["…"] = f"{len(value) - count} more entries"
                    break
                out[self.text(str(k))] = self.clean(v, str(k), depth + 1)
            return out
        if isinstance(value, Sequence | set | frozenset):
            items = sorted(value, key=repr) if isinstance(value, set | frozenset) else value
            cleaned = [self.clean(v, key, depth + 1) for v in items[: self.max_items]]
            if len(items) > self.max_items:
                cleaned.append(f"… {len(items) - self.max_items} more entries")
            return cleaned
        return self.text(str(value))


# ---- results --------------------------------------------------------------------------------


@dataclass
class Check:
    """One thing the smoke test asserts. Only `PASS` counts as passed (SKIPPED and BLOCKED mean
    the check could not be made, which a production check must not hide)."""

    name: str
    status: Status
    detail: str = ""
    data: dict[str, object] = field(default_factory=dict)


@dataclass
class StageReport:
    stage: str
    seconds: float
    checks: list[Check] = field(default_factory=list)
    # Stage-specific findings (JSON-ready after sanitising).
    data: dict[str, object] = field(default_factory=dict)
    # Extra markdown lines for report.md (already plain text; sanitised when written).
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.status == "PASS" for c in self.checks)

    def count(self, status: Status) -> int:
        return sum(1 for c in self.checks if c.status == status)


@dataclass
class SlotUse:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class UsageTally:
    """Provider calls and tokens per model slot, over the whole run (for `summary.md`)."""

    def __init__(self) -> None:
        self.by_slot: dict[str, SlotUse] = {}

    def add(self, slot: str, *, calls: int, input_tokens: int, output_tokens: int) -> None:
        use = self.by_slot.setdefault(slot, SlotUse())
        use.calls += calls
        use.input_tokens += input_tokens
        use.output_tokens += output_tokens

    @property
    def total_calls(self) -> int:
        return sum(u.calls for u in self.by_slot.values())

    @property
    def total_tokens(self) -> int:
        return sum(u.input_tokens + u.output_tokens for u in self.by_slot.values())


# ---- markdown -------------------------------------------------------------------------------


def _cell(text: object) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def render_stage_markdown(report: StageReport) -> str:
    lines = [
        f"# Smoke stage: {report.stage}",
        "",
        f"Result: **{'PASS' if report.passed else 'NOT PASSED'}** "
        f"({report.count('PASS')} pass, {report.count('FAIL')} fail, "
        f"{report.count('BLOCKED')} blocked, {report.count('SKIPPED')} skipped) "
        f"in {report.seconds:.1f} s",
        "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    lines += [f"| {_cell(c.name)} | {c.status} | {_cell(c.detail)} |" for c in report.checks]
    if report.notes:
        lines += ["", *report.notes]
    return "\n".join(lines) + "\n"


def _pct(part: float, whole: float | None) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def render_summary(
    reports: Sequence[StageReport], tally: UsageTally, providers: ProvidersConfig
) -> str:
    """`summary.md`: the PASS / FAIL / BLOCKED table and the quota the run used."""
    ok = all(r.passed for r in reports)
    lines = [
        "# Smoke test summary",
        "",
        f"Overall: **{'PASS' if ok else 'FAIL'}**",
        "",
        "| Stage | Check | Status | Detail |",
        "|---|---|---|---|",
    ]
    for report in reports:
        lines += [
            f"| {report.stage} | {_cell(c.name)} | {c.status} | {_cell(c.detail)} |"
            for c in report.checks
        ]
    lines += [
        "",
        f"AI calls in this run: **{tally.total_calls}**, tokens: **{tally.total_tokens}**",
        "",
        "| Slot | Calls | Tokens in | Tokens out | Day pool | Used of day | "
        "Edition share | Used of share |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for slot, use in sorted(tally.by_slot.items()):
        model = providers.models.get(slot)
        limits = model.limits if model else None
        share = next(
            (p.edition_share for n, p in providers.providers.items() if n == slot.split("/")[0]),
            0.5,
        )
        tokens = use.input_tokens + use.output_tokens
        requests_pct = use.calls / limits.rpd if limits and limits.rpd else None
        tokens_pct = tokens / limits.tpd if limits and limits.tpd else None
        shown = [p for p in (requests_pct, tokens_pct) if p is not None]
        pool = " / ".join(
            part
            for part in (
                f"{limits.rpd} requests" if limits and limits.rpd else "",
                f"{limits.tpd} tokens" if limits and limits.tpd else "",
                f"{limits.npd} neurons (not measured)" if limits and limits.npd else "",
            )
            if part
        )
        used = max(shown) if shown else None
        lines.append(
            f"| {slot} | {use.calls} | {use.input_tokens} | {use.output_tokens} | "
            f"{pool or 'none'} | {f'{100 * used:.1f}%' if used is not None else 'n/a'} | "
            f"{share:g} | {_pct(used * 100, share * 100) if used is not None else 'n/a'} |"
        )
    lines += [
        "",
        "What the statuses mean: PASS = the check held. FAIL = it ran and did not hold. "
        "BLOCKED = it could not be made (a slot has no model name or no key, so a fallback "
        "has nothing to fall back to). SKIPPED = not run (a secret is not set; its name is in "
        "the detail). Only an all-PASS run exits 0.",
    ]
    return "\n".join(lines) + "\n"


# ---- files ----------------------------------------------------------------------------------


def _limit(text: str, note: str) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= MAX_FILE_BYTES:
        return text
    keep = raw[: MAX_FILE_BYTES - 200].decode("utf-8", errors="ignore")
    return f"{keep}\n\n{note}\n"


def _json_text(sanitizer: Sanitizer, payload: Mapping[str, object]) -> str:
    """The payload as JSON that fits `MAX_FILE_BYTES`: shrunk, never cut mid-structure."""
    sizes = (sanitizer.max_items, 50, 10, 3)
    for max_items in sizes:
        tight = sanitizer.with_max_items(max_items)
        text = json.dumps(tight.clean(payload), indent=2, ensure_ascii=False)
        if len(text.encode("utf-8")) <= MAX_FILE_BYTES:
            return text + "\n"
    return json.dumps({"truncated": True, "reason": "report too large"}) + "\n"


def write_stage(out: Path, report: StageReport, sanitizer: Sanitizer) -> list[Path]:
    """`<out>/<stage>/report.json` and `report.md`."""
    folder = out / report.stage
    folder.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "stage": report.stage,
        "passed": report.passed,
        "seconds": round(report.seconds, 2),
        "checks": [
            {"name": c.name, "status": c.status, "detail": c.detail, "data": c.data}
            for c in report.checks
        ],
        "data": report.data,
    }
    json_path = folder / "report.json"
    md_path = folder / "report.md"
    json_path.write_bytes(_json_text(sanitizer, payload).encode("utf-8"))
    markdown = sanitizer.text_block(render_stage_markdown(report))
    md_path.write_bytes(_limit(markdown, "(report cut: too large)").encode("utf-8"))
    return [json_path, md_path]


def write_summary(
    out: Path,
    reports: Sequence[StageReport],
    tally: UsageTally,
    providers: ProvidersConfig,
    sanitizer: Sanitizer,
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / "summary.md"
    text = sanitizer.text_block(render_summary(reports, tally, providers))
    path.write_bytes(_limit(text, "(summary cut: too large)").encode("utf-8"))
    return path


def audit_dir(files: Iterable[Path], secrets: Iterable[str]) -> list[Path]:
    """Read back the report files this run wrote (and only those); a file that still holds a
    secret value, a credential-shaped string or an account-id URL is overwritten with a notice.
    Returns the files that were."""
    redactor = Redactor(secrets)
    bad: list[Path] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        if redactor.scrub(text) != text or _ACCOUNT_URL.search(text):
            path.write_text(f"{REDACTED}: this file held a secret and was removed\n", "utf-8")
            bad.append(path)
    return bad
