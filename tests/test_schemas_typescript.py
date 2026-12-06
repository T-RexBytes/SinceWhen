"""The site's TypeScript types match the Pydantic contracts (T-M1-01, TRD §0 rule 3).

`site/src/types/schemas.ts` is generated from `pipeline/schemas/`; this fails when someone
changes a model without regenerating it (or edits the generated file by hand).
"""

import re
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel

from pipeline.schemas import ArchiveIndex, Edition, QuotaLedger, Status, Story
from pipeline.schemas.common import TsName
from pipeline.schemas.typescript import (
    NAMED_LITERALS,
    OUTPUT,
    PRINT_WIDTH,
    SITE_MODELS,
    _fit,
    _Renderer,
    _type_alias,
    main,
    render,
)

REGENERATE = "uv run python -m pipeline.schemas.typescript"


def test_committed_types_are_current() -> None:
    committed = OUTPUT.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == render(), f"site/src/types/schemas.ts is stale; run: {REGENERATE}"


def test_index_reexports_the_generated_types() -> None:
    index = (OUTPUT.parent / "index.ts").read_text(encoding="utf-8")
    assert 'export type * from "./schemas";' in index


def test_site_reads_index_editions_and_status() -> None:
    # TRD §11.3: data/index.json, data/editions/<key>.json, data/status.json.
    assert (ArchiveIndex, Edition, Status) == SITE_MODELS


def _interface_fields(text: str, name: str) -> list[str]:
    match = re.search(rf"export interface {name} \{{\n(.*?)\n\}}", text, re.DOTALL)
    assert match, f"interface {name} missing"
    return [line.strip().split(":")[0] for line in match.group(1).splitlines()]


@pytest.mark.parametrize("model", [ArchiveIndex, Edition, QuotaLedger, Status, Story])
def test_interfaces_list_every_field_in_order(model: type[BaseModel]) -> None:
    expected = [
        name if field.is_required() else f"{name}?" for name, field in model.model_fields.items()
    ]
    assert _interface_fields(render(), model.__name__) == expected


def test_lines_fit_prettier_width() -> None:
    assert all(len(line) <= PRINT_WIDTH for line in render().splitlines())


def test_named_literals_are_all_rendered() -> None:
    text = render()
    for name, _, _ in NAMED_LITERALS:
        assert f"export type {name} =" in text


def test_bullets_are_a_variable_length_array() -> None:
    assert "  bullets: string[];" in render()


def test_check_mode_reports_stale_and_current(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "schemas.ts"
    assert main(["--check", "--out", str(out)]) == 1  # missing
    out.write_text("// stale\n", encoding="utf-8")
    assert main(["--check", "--out", str(out)]) == 1
    assert REGENERATE in capsys.readouterr().out
    assert main(["--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == render()
    assert main(["--check", "--out", str(out)]) == 0


class _Inner(BaseModel):
    """Inner model."""

    x: int


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (str, "string"),
        (bool, "boolean"),
        (int, "number"),
        (float, "number"),
        (type(None), "null"),
        (str | None, "string | null"),
        (list[str], "string[]"),
        (list[str | None], "(string | null)[]"),
        (dict[str, int], "Record<string, number>"),
        (Literal["a", "b"], '"a" | "b"'),
        (Literal[1, 2] | None, "1 | 2 | null"),
        (Annotated[str, "meta"], "string"),
        (Annotated[str, TsName("Code", "A code.")], "Code"),
        (date, "IsoDate"),
        (_Inner, "_Inner"),
    ],
)
def test_type_mapping(annotation: object, expected: str) -> None:
    assert _Renderer().type_of(annotation) == expected


def test_unknown_type_is_refused() -> None:
    with pytest.raises(TypeError, match="no TypeScript mapping"):
        _Renderer().type_of(datetime)


def test_long_union_uses_prettier_layout() -> None:
    members = " | ".join(f'"member_{i}"' for i in range(12))
    text = _type_alias("Long", members, "Doc.")
    assert text.splitlines()[:3] == ["/** Doc. */", "export type Long =", '  | "member_0"']
    assert text.endswith('  | "member_11";')


def test_model_without_docstring_has_no_comment() -> None:
    class Plain(BaseModel):
        y: str

    expected = ["export interface Plain {", "  y: string;", "}"]
    assert _Renderer().interface(Plain).splitlines() == expected


def test_overlong_line_is_refused() -> None:
    with pytest.raises(ValueError, match="longer than"):
        _fit("x" * (PRINT_WIDTH + 1))
