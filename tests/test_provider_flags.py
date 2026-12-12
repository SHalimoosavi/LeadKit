import pytest

from leadkit.cli import main


@pytest.mark.parametrize("command", [["discover", "--help"], ["run", "--help"]])
def test_unimplemented_provider_flag_is_hidden(command, capsys):
    with pytest.raises(SystemExit) as exc:
        main(command)
    assert exc.value.code == 0
    output = capsys.readouterr().out
    assert "--provider" not in output
    assert "google-places" not in output
    assert "foursquare" not in output
    assert "here" not in output


@pytest.mark.parametrize("provider", ["google-places", "foursquare", "here"])
def test_discover_rejects_unimplemented_providers_clearly(provider, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main([
        "discover", "--city", "Warangal", "--category", "dentist",
        "--provider", provider, "--dry-run",
    ]) == 1
    assert "{} provider is not implemented".format(provider) in capsys.readouterr().err


@pytest.mark.parametrize("source", ["google_places", "foursquare", "here"])
def test_auto_rejects_unimplemented_sources_clearly(source, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["auto", "--source", source, "--dry-run"])
    assert exc.value.code == 2
    assert "{} is not implemented".format(source) in capsys.readouterr().err
