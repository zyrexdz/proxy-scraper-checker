from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console

from proxy_scraper import cli, menu, wizard
from proxy_scraper.checker import CheckResult
from proxy_scraper.config import Config
from proxy_scraper.output import write_all
from proxy_scraper.parser import Proxy
from proxy_scraper.protocols import Protocol
from proxy_scraper.run_writer import LiveWriter, RawWriter


def test_no_credentials_on_disk_or_in_display(tmp_path: Path) -> None:
    proxy = Proxy("192.0.2.1", 80, "private-name", "private-value")
    row = CheckResult(proxy, Protocol.HTTP, ok=True)
    formats = ["txt", "txt-url", "json", "csv", "combined"]
    with LiveWriter(tmp_path, formats) as live, RawWriter(tmp_path) as raw:
        live.add(row)
        raw.add(Protocol.HTTP, [proxy])
        assert len(write_all([row], formats=formats, out_dir=live.dir)) == 5
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) == 10
    for value in [str(proxy), repr(row), str(row.to_dict()), *(p.read_text() for p in files)]:
        assert "private-" not in value
    data_files = [p for p in files if p.name != "run.json"]
    assert data_files
    for path in data_files:
        assert proxy.ip in path.read_text(encoding="utf-8")


def test_run_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr("proxy_scraper.run_writer.time.strftime", lambda *_: "same")
    with LiveWriter(tmp_path, []) as a, LiveWriter(tmp_path, []) as b, RawWriter(tmp_path) as c:
        assert len({a.dir, b.dir, c.dir}) == 3


def test_interrupted_export_keeps_old_file(tmp_path, monkeypatch):
    row = CheckResult(Proxy("192.0.2.1", 80), Protocol.HTTP, ok=True)
    (path,) = write_all([row], formats=["csv"], out_dir=tmp_path)
    original = path.read_bytes()

    def fail(*args):
        raise OSError("write interrupted")

    monkeypatch.setattr("csv.DictWriter.writerow", fail)
    with pytest.raises(OSError):
        write_all([row], formats=["csv"], out_dir=tmp_path)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    "text",
    [
        '[output]\nformats=["bad"]',
        "[checker]\ntimeout=nan",
        "[scraper]\nconcurrency=0",
        "[output]\nout_dir=1",
        "[checker]\nretries=true",
        '[output]\nformats="txt"',
        "[bad]",
        "[checker]\nretries=-1",
    ],
)
def test_wrong_settings_rejected(tmp_path, text):
    config = tmp_path / "config.toml"
    config.write_text(text)
    with pytest.raises(ValueError):
        Config.load(config)


def test_toml_comments_and_env_types(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text('[output]\nout_dir="folder#2" # note\nformats=[\n"json",\n]\n[checker]\ntimeout=3')
    monkeypatch.setenv("ZPS_CHECKER_TIMEOUT", "1.5")
    cfg = Config.load(config)
    assert cfg.output.out_dir == "folder#2"
    assert cfg.output.formats == ["json"]
    assert cfg.checker.timeout == 1.5


def test_invalid_boolean_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ZPS_ENRICHMENT_GEO", "mistake")
    with pytest.raises(ValueError, match="ZPS_ENRICHMENT_GEO"):
        Config.load()


def test_menu_does_not_run_on_escape(monkeypatch):
    monkeypatch.setattr(menu, "choose", lambda *a, **kw: None)
    monkeypatch.setattr(wizard.Confirm, "ask", lambda *a, **kw: pytest.fail("unexpected prompt"))
    assert wizard.run_wizard(Console(file=io.StringIO())) == {"__quit__": True}


def test_invalid_input_never_selects_first(monkeypatch):
    answers = iter(["bad", "2"])
    monkeypatch.setattr(menu.Prompt, "ask", lambda *a, **kw: next(answers))
    assert menu.choose(Console(file=io.StringIO()), "Choose", [menu.Choice("a"), menu.Choice("b")]) == 1


def test_ctrl_c_in_menu(monkeypatch):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(wizard, "run_wizard", stop)
    assert cli.main([]) == 130
