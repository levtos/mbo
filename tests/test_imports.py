import ast
import subprocess
import sys
from pathlib import Path

import pytest
from homeassistant import block_async_io
from homeassistant.util import loop as loop_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components  # noqa: F401  # same namespace the other tests load

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT / "custom_components" / "mbo"
COLD = ("icalendar", "recurring_ical_events", "custom_components.mbo")


def test_module_import_loads_parser_and_icalendar():
    """Home Assistant imports the module in the executor, so all of it loads there."""
    code = (
        "import sys, custom_components.mbo\n"
        "assert 'custom_components.mbo.parsing' in sys.modules\n"
        "assert 'icalendar' in sys.modules\n"
    )
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_no_imports_inside_functions():
    """Imports inside functions run in the event loop, not in the executor."""
    found = []
    for path in sorted(PACKAGE.glob("*.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                found += [
                    f"{path.name}:{node.lineno}"
                    for node in ast.walk(function)
                    if isinstance(node, ast.Import | ast.ImportFrom)
                ]
    assert not found


@pytest.mark.usefixtures("disable_block_async_io")
async def test_setup_entry_has_no_blocking_calls(
    hass, enable_custom_integrations, monkeypatch
):
    """Set up from a cold interpreter, as after a Home Assistant start."""
    for name in [
        n for n in sys.modules if any(n == c or n.startswith(c + ".") for c in COLD)
    ]:
        monkeypatch.delitem(sys.modules, name)
    blocked = []

    def record(func, check_allowed=None, strict=True, strict_core=True, **mapped):
        if check_allowed and check_allowed(mapped):
            return
        frame = sys._getframe(1)  # no linecache: reading files would recurse here
        while frame:
            if str(PACKAGE) in frame.f_code.co_filename:
                blocked.append(func.__name__)
                break
            frame = frame.f_back

    monkeypatch.setattr(loop_util, "raise_for_blocking_call", record)
    monkeypatch.setattr(block_async_io, "_IN_TESTS", False)
    block_async_io.enable()
    entry = MockConfigEntry(
        domain="mbo",
        data={"username": "synthetic", "password": "secret"},
        options={"calendars": {}},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert "custom_components.mbo.parsing" in sys.modules
    assert blocked == []
    assert await hass.config_entries.async_unload(entry.entry_id)
