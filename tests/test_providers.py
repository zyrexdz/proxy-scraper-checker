from __future__ import annotations

from proxy_scraper.protocols import ALL_PROTOCOLS, Protocol
from proxy_scraper.providers import (
    expand_provider_patterns,
    parse_provider_list,
    provider_names,
    provider_of,
    provider_stats,
    providers,
    select_sources,
    unknown_providers,
)
from proxy_scraper.sources import ALL_SOURCES, Source, SourceHealthBook


def test_every_source_has_a_provider() -> None:
    names = provider_names()
    assert len(names) > 20
    for source in ALL_SOURCES:
        assert provider_of(source) in names


def test_providers_group_sources() -> None:
    grouped = providers()
    assert sum(p.source_count for p in grouped.values()) == len(ALL_SOURCES)


def test_select_sources_all_by_default() -> None:
    assert len(select_sources(list(ALL_PROTOCOLS))) == len(ALL_SOURCES)


def test_select_sources_filters_by_provider() -> None:
    picked = select_sources(list(ALL_PROTOCOLS), selected=["proxifly"])
    assert picked
    assert all(provider_of(s) == "proxifly" for s in picked)
    assert len(picked) < len(ALL_SOURCES)


def test_select_sources_respects_protocol() -> None:
    picked = select_sources([Protocol.SOCKS5], selected=["proxifly"])
    assert all(s.protocol == Protocol.SOCKS5 for s in picked)


def test_parse_provider_list_all_returns_none() -> None:
    assert parse_provider_list("all") is None
    assert parse_provider_list("*") is None
    assert parse_provider_list("") is None
    assert parse_provider_list(None) is None


def test_parse_provider_list_expands_comma() -> None:
    assert parse_provider_list("proxifly,monosans") == ["proxifly", "monosans"]


def test_parse_provider_list_wildcard() -> None:
    expanded = expand_provider_patterns(["proxy*"])
    assert expanded is not None
    assert "proxygenerator" in expanded
    assert "proxyscrape" in expanded


def test_wildcard_can_match_proxifly() -> None:
    expanded = expand_provider_patterns(["prox*"])
    assert expanded is not None
    assert "proxifly" in expanded


def test_unknown_providers_flags_typos() -> None:
    assert unknown_providers(["proxifly"]) == []
    assert unknown_providers(["nope"]) == ["nope"]


def test_provider_stats_estimates_from_health(tmp_path) -> None:
    path = tmp_path / "health.json"
    book = SourceHealthBook(path=path, auto_load=False)
    source = next(s for s in ALL_SOURCES if provider_of(s) == "proxifly")
    book.record_success(source, count=1234)
    stats = {stat.name: stat for stat in provider_stats(book)}
    assert stats["proxifly"].estimated == 1234
    assert stats["proxifly"].estimated_known is True


def test_provider_stats_lists_protocols() -> None:
    stats = provider_stats(SourceHealthBook(auto_load=False))
    socks_only = next(s for s in stats if s.protocols == ("socks4",))
    assert socks_only.name == "socks-proxy"


def test_provider_of_github_owner() -> None:
    source = Source(
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt", Protocol.HTTP
    )
    assert provider_of(source) == "monosans"


def test_provider_of_jsdelivr_owner() -> None:
    source = Source(
        "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/http/data.txt",
        Protocol.HTTP,
    )
    assert provider_of(source) == "proxifly"
