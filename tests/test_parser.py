"""Smoke tests for the proxy parser.

These verify that the parser handles every shape the upstream sources emit:
plain text, ``ip:port:user:pass``, JSON, full URL forms, and free text with
embedded proxies.
"""

from __future__ import annotations

import pytest

from proxy_scraper.parser import Proxy, parse


def test_parses_plain_ip_port() -> None:
    text = "1.2.3.4:8080\n5.6.7.8:3128\n"
    assert parse(text) == {
        Proxy("1.2.3.4", 8080),
        Proxy("5.6.7.8", 3128),
    }


def test_parses_ip_port_user_pass() -> None:
    text = "1.2.3.4:8080:alice:hunter2\n"
    result = parse(text)
    assert Proxy("1.2.3.4", 8080, "alice", "hunter2") in result


def test_parses_url_form_with_auth() -> None:
    text = "socks5://user:pass@1.2.3.4:1080"
    result = parse(text)
    assert Proxy("1.2.3.4", 1080, "user", "pass") in result


def test_protocol_is_not_guessed_from_port_number() -> None:
    from proxy_scraper.protocols import Protocol

    # A port number is not protocol evidence. Untagged rows inherit the
    # protocol declared by the source, regardless of common port conventions.
    socks5 = parse("1.2.3.4:80\n", expected=Protocol.SOCKS5)
    http = parse("5.6.7.8:1080\n", expected=Protocol.HTTP)
    assert socks5 == {Proxy("1.2.3.4", 80)}
    assert http == {Proxy("5.6.7.8", 1080)}


def test_explicit_url_scheme_overrides_source_bucket() -> None:
    from proxy_scraper.parser import parse_by_protocol
    from proxy_scraper.protocols import Protocol

    parsed = parse_by_protocol(
        "socks5://1.2.3.4:1080\nhttp://5.6.7.8:80",
        default_protocol=Protocol.HTTP,
    )
    assert parsed == {
        Protocol.SOCKS5: {Proxy("1.2.3.4", 1080)},
        Protocol.HTTP: {Proxy("5.6.7.8", 80)},
    }


def test_explicit_scheme_does_not_leak_into_expected_protocol() -> None:
    from proxy_scraper.protocols import Protocol

    assert parse("http://1.2.3.4:80", expected=Protocol.SOCKS5) == set()
    assert parse("socks5://1.2.3.4:1080", expected=Protocol.HTTP) == set()


def test_json_protocol_metadata_routes_to_correct_buckets() -> None:
    from proxy_scraper.parser import parse_by_protocol
    from proxy_scraper.protocols import Protocol

    text = (
        '{"data": ['
        '{"ip":"1.2.3.4","port":80,"protocols":["http","socks5"]},'
        '{"ip":"5.6.7.8","port":1080,"protocol":"socks4"}'
        ']}'
    )
    parsed = parse_by_protocol(text, default_protocol=Protocol.HTTP)
    assert parsed == {
        Protocol.HTTP: {Proxy("1.2.3.4", 80)},
        Protocol.SOCKS4: {Proxy("5.6.7.8", 1080)},
        Protocol.SOCKS5: {Proxy("1.2.3.4", 80)},
    }


def test_json_without_protocol_metadata_inherits_source_protocol() -> None:
    from proxy_scraper.parser import parse_by_protocol
    from proxy_scraper.protocols import Protocol

    text = '{"data": [{"ip":"1.2.3.4","port":1080}]}'
    parsed = parse_by_protocol(text, default_protocol=Protocol.HTTP)
    assert parsed == {Protocol.HTTP: {Proxy("1.2.3.4", 1080)}}


def test_duplicate_text_and_url_forms_collapse_within_protocol() -> None:
    from proxy_scraper.parser import parse_by_protocol
    from proxy_scraper.protocols import Protocol

    text = "1.2.3.4:8080\nhttp://1.2.3.4:8080\n1.2.3.4:8080"
    parsed = parse_by_protocol(text, default_protocol=Protocol.HTTP)
    assert parsed == {Protocol.HTTP: {Proxy("1.2.3.4", 8080)}}


def test_parses_json_data_array() -> None:
    text = '{"data": [{"ip": "1.2.3.4", "port": 80}, {"ip": "5.6.7.8", "port": 3128}]}'
    result = parse(text)
    assert Proxy("1.2.3.4", 80) in result
    assert Proxy("5.6.7.8", 3128) in result


def test_parses_json_list() -> None:
    text = '[{"ip": "1.2.3.4", "port": 80}]'
    result = parse(text)
    assert Proxy("1.2.3.4", 80) in result


def test_dedupes_within_payload() -> None:
    text = "1.2.3.4:80\n1.2.3.4:80\nhttp://1.2.3.4:80"
    result = parse(text)
    assert result == {Proxy("1.2.3.4", 80)}


def test_deduplication_keeps_distinct_auth_credentials() -> None:
    text = "1.2.3.4:8080:alice:secret\n1.2.3.4:8080:bob:secret"
    result = parse(text)
    assert result == {
        Proxy("1.2.3.4", 8080, "alice", "secret"),
        Proxy("1.2.3.4", 8080, "bob", "secret"),
    }


def test_drops_invalid_ports() -> None:
    text = "1.2.3.4:99999\n1.2.3.4:0\n1.2.3.4:80"
    result = parse(text)
    assert result == {Proxy("1.2.3.4", 80)}


def test_drops_invalid_ips() -> None:
    text = "999.999.999.999:80\n1.2.3.4:80"
    result = parse(text)
    assert result == {Proxy("1.2.3.4", 80)}


def test_parses_from_html_garbage() -> None:
    # Common pattern on free-proxy-list-style sites: ip:port on a line
    # of its own, surrounded by HTML markup.
    text = """
        <html><body>
        <tr><td>1.2.3.4:8080</td></tr>
        <tr><td>5.6.7.8:3128</td></tr>
        </body></html>
    """
    result = parse(text)
    assert Proxy("1.2.3.4", 8080) in result
    assert Proxy("5.6.7.8", 3128) in result


def test_parses_ip_and_port_with_space() -> None:
    # Some sites render IP and port with a space or tab between them.
    text = "1.2.3.4\t8080\n5.6.7.8 3128"
    result = parse(text)
    assert Proxy("1.2.3.4", 8080) in result
    assert Proxy("5.6.7.8", 3128) in result


def test_empty_input() -> None:
    assert parse("") == set()
    assert parse("   \n\n  ") == set()


def test_proxy_to_url_simple() -> None:
    from proxy_scraper.protocols import Protocol

    p = Proxy("1.2.3.4", 80)
    assert p.to_url(Protocol.SOCKS5) == "socks5h://1.2.3.4:80"


def test_proxy_to_url_with_auth() -> None:
    from proxy_scraper.protocols import Protocol

    p = Proxy("1.2.3.4", 80, "user", "pass")
    assert p.to_url(Protocol.HTTP) == "http://user:pass@1.2.3.4:80"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http", "http"),
        ("HTTP", "http"),
        ("https", "http"),
        ("socks4", "socks4"),
        ("SOCKS5", "socks5"),
        ("socks5h", "socks5"),
    ],
)
def test_protocol_parse(raw: str, expected: str) -> None:
    from proxy_scraper.protocols import Protocol

    assert Protocol.parse(raw).value == expected


def test_protocol_parse_invalid() -> None:
    from proxy_scraper.protocols import Protocol

    with pytest.raises(ValueError):
        Protocol.parse("telnet")
