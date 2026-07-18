from __future__ import annotations

from dli_power_mcp.config import (
    DEFAULT_OUTLET_MAP,
    DEFAULT_PROTECTED_OUTLETS,
    parse_log_paths,
    parse_outlet_map,
    parse_protected,
)


def test_outlet_map_default_when_blank():
    m = parse_outlet_map("", DEFAULT_OUTLET_MAP)
    assert m["sdf1"] == 1
    assert m["disk-array"] == 2
    assert m["monitor"] == 5


def test_outlet_map_override_and_lowercasing():
    m = parse_outlet_map('{"NAS": 3, "Foo": 4}', DEFAULT_OUTLET_MAP)
    assert m == {"nas": 3, "foo": 4}


def test_outlet_map_invalid_json_falls_back():
    m = parse_outlet_map("not json", DEFAULT_OUTLET_MAP)
    assert m["sdf1"] == 1


def test_protected_default():
    assert parse_protected("", DEFAULT_PROTECTED_OUTLETS) == DEFAULT_PROTECTED_OUTLETS


def test_protected_override():
    assert parse_protected("1,2,5", DEFAULT_PROTECTED_OUTLETS) == frozenset({1, 2, 5})


def test_protected_none_disables_gate():
    assert parse_protected("none", DEFAULT_PROTECTED_OUTLETS) == frozenset()


def test_protected_garbage_falls_back():
    assert parse_protected("x,y", DEFAULT_PROTECTED_OUTLETS) == DEFAULT_PROTECTED_OUTLETS


def test_log_paths_override():
    assert parse_log_paths("/a, /b ,/c", ("/z",)) == ("/a", "/b", "/c")
