import pytest

from leadkit.config import _fallback_toml, load_config, merge_config


def test_load_config_missing_file_is_empty(tmp_path):
    assert load_config(str(tmp_path / "missing.toml")) == {}


def test_load_config_reads_file(tmp_path):
    path = tmp_path / "leadkit.toml"
    path.write_text('[audit]\ntimeout_seconds = 9\n[general]\noutput_dir = "work"\n',
                    encoding="utf-8")
    result = load_config(str(path))
    assert result["audit"]["timeout_seconds"] == 9
    assert result["general"]["output_dir"] == "work"


def test_fallback_parses_flat_arrays_and_rejects_malformed_lines():
    result = _fallback_toml('cities = ["Warangal", "Hyderabad"]\nlimit = 10')
    assert result["cities"] == ["Warangal", "Hyderabad"]
    assert result["limit"] == 10
    with pytest.raises(ValueError, match="Unsupported TOML syntax"):
        _fallback_toml("not a key value")


def test_merge_config_preserves_defaults_and_skips_none():
    merged = merge_config({"audit": {"timeout": 10, "weights": {"slow": 5}},
                           "general": {"out": "leads.csv"}},
                          {"audit": {"timeout": 20}, "general": None})
    assert merged["audit"]["timeout"] == 20
    assert merged["audit"]["weights"]["slow"] == 5
    assert merged["general"]["out"] == "leads.csv"


def test_fallback_preserves_hashes_inside_quoted_strings():
    result = _fallback_toml(
        '[app]\nlabel = "clinic #2" # trailing comment\n'
        "note = 'owner #1' # another comment\n"
        'escaped = "quote: \\" and hash #3"\n'
    )
    assert result["app"]["label"] == "clinic #2"
    assert result["app"]["note"] == "owner #1"
    assert result["app"]["escaped"] == 'quote: " and hash #3'
