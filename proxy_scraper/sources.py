"""Free public proxy sources.

This module is the project's single source of truth for *where* to scrape
proxies from. Each source is tagged with:

    - a protocol bucket (http/socks4/socks5)
    - whether it requires a custom request shape (POST, headers, cookies)
    - last-known health (success/fail counts, last_seen timestamp)

Source health is persisted to ``sources_health.json`` so that persistently
broken sources can be auto-skipped on subsequent runs.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import ClassVar, Final

from .protocols import Protocol


@dataclass(frozen=True)
class Source:
    """A single proxy source endpoint."""

    url: str
    protocol: Protocol
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    notes: str = ""

    @property
    def key(self) -> str:
        """Stable identifier - same method and URL share a health record.

        Headers and protocol are not part of the key.
        """
        return f"{self.method}:{self.url}"


# Source catalog.
#
# Sources are organized by protocol bucket. Each list intentionally overlaps
# with the others so a single dead source doesn't kill a whole protocol.
#
# Adding a source? Use ``Source(url, Protocol.X)``. For sources that emit a
# pre-formatted ``protocolipport`` string (e.g. the new Proxyscrape v4 API),
# the parser handles them automatically.

_HTTP_SOURCES: Final[tuple[Source, ...]] = (
    # ----- API endpoints -----
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=10000", Protocol.HTTP
    ),
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=https&timeout=10000", Protocol.HTTP
    ),
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks4&timeout=10000",
        Protocol.SOCKS4,
    ),
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=10000",
        Protocol.SOCKS5,
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=protocolipport&format=text&protocol=http",
        Protocol.HTTP,
        notes="proxyscrape v4 - protocol-prefixed output",
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=protocolipport&format=text&protocol=https",
        Protocol.HTTP,
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=protocolipport&format=text&protocol=socks4",
        Protocol.SOCKS4,
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=protocolipport&format=text&protocol=socks5",
        Protocol.SOCKS5,
    ),
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http"
        "&timeout=3000&country=all&ssl=all&anonymity=all",
        Protocol.HTTP,
        notes="proxyscrape fresh 3s timeout list",
    ),
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http"
        "&timeout=3000&country=all&ssl=yes&anonymity=all",
        Protocol.HTTP,
        notes="proxyscrape fresh 3s timeout, SSL only",
    ),
    Source(
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=https"
        "&timeout=3000&country=all&ssl=all&anonymity=all",
        Protocol.HTTP,
        notes="proxyscrape fresh 3s timeout, https list",
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=ipport&format=text"
        "&timeout=3000&protocol=http&country=all&anonymity=all&ssl=yes",
        Protocol.HTTP,
        notes="proxyscrape v4 fresh 3s timeout, SSL only",
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=ipport&format=text"
        "&timeout=3000&protocol=http&country=all&anonymity=all&ssl=all",
        Protocol.HTTP,
        notes="proxyscrape v4 fresh 3s timeout",
    ),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=ipport&format=text"
        "&timeout=3000&protocol=https&country=all&anonymity=all&ssl=all",
        Protocol.HTTP,
        notes="proxyscrape v4 fresh 3s timeout, https list",
    ),
    # ----- The big GitHub mirror list (SpeedX, mono-san, ShiftyTR, Clarketm,
    #       vakhov, zevtyardt, etc.) -----
    Source("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS4_RAW.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS5_RAW.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/vakhov/fresh-proxy-list/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/vakhov/fresh-proxy-list/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/vakhov/fresh-proxy-list/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/vakhov/fresh-proxy-list/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/zevtyardt/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/zevtyardt/proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/zevtyardt/proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/prxchk/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ALIILAPRO/Proxy/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ALIILAPRO/Proxy/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/ALIILAPRO/Proxy/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/hookzof/socks5_list/master/proxy.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/sunny9577/proxy-scraper/master/proxies.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-http.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-https.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks4.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks5.txt",
        Protocol.SOCKS5,
    ),
    Source("https://raw.githubusercontent.com/proxy4parsing/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/http.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/https.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/socks4.txt", Protocol.SOCKS4),
    Source("https://api.openproxylist.xyz/socks5.txt", Protocol.SOCKS5),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc",
        Protocol.HTTP,
        notes="geonode json",
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc",
        Protocol.HTTP,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc",
        Protocol.HTTP,
    ),
    Source("https://imtaqin.id/api/proxies", Protocol.HTTP),
    # ----- Newly added (research Oct 2026) -----
    # mmpx12/proxy-list - hourly, all 4 protocols
    Source(
        "https://raw.githubusercontent.com/mmpx12/proxy-list/master/http.txt", Protocol.HTTP, notes="mmpx12"
    ),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks5.txt", Protocol.SOCKS5),
    # iplocate/free-proxy-list - cleanest plain-text format
    Source(
        "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/http.txt",
        Protocol.HTTP,
        notes="iplocate",
    ),
    Source(
        "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/https.txt", Protocol.HTTP
    ),
    Source(
        "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/socks4.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/socks5.txt",
        Protocol.SOCKS5,
    ),
    # hproxy-com/free-proxy-list
    Source("https://raw.githubusercontent.com/hproxy-com/free-proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/hproxy-com/free-proxy-list/main/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/hproxy-com/free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/hproxy-com/free-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    # SoliSpirit/proxy-list
    Source("https://raw.githubusercontent.com/SoliSpirit/proxy-list/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/SoliSpirit/proxy-list/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/SoliSpirit/proxy-list/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/SoliSpirit/proxy-list/master/socks5.txt", Protocol.SOCKS5),
    # databay-labs/free-proxy-list - 5 min refresh
    Source(
        "https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/http.txt",
        Protocol.HTTP,
        notes="databay-labs",
    ),
    Source("https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/https.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/socks4.txt", Protocol.SOCKS4
    ),
    Source(
        "https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/socks5.txt", Protocol.SOCKS5
    ),
    # ProxyScrape/free-proxy-list
    Source(
        "https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/http/data.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/https/data.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/socks4/data.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/socks5/data.txt",
        Protocol.SOCKS5,
    ),
    # proxygenerator1/ProxyGenerator - Stable tier
    Source(
        "https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/http.txt",
        Protocol.HTTP,
        notes="proxygenerator Stable",
    ),
    Source(
        "https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/https.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/socks4.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/socks5.txt",
        Protocol.SOCKS5,
    ),
    # vmheaven/VMHeaven.io-Free-Proxy-List - AWS-filtered
    Source(
        "https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/http.txt",
        Protocol.HTTP,
        notes="vmheaven, AWS-filtered",
    ),
    Source(
        "https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/https.txt", Protocol.HTTP
    ),
    Source(
        "https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/socks4.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/socks5.txt",
        Protocol.SOCKS5,
    ),
    # xyzs996/free-proxy-health-list - health-rechecked every 30 min
    Source(
        "https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/http.txt",
        Protocol.HTTP,
        notes="xyzs996, health-rechecked",
    ),
    Source("https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/https.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/socks4.txt", Protocol.SOCKS4
    ),
    Source(
        "https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/socks5.txt", Protocol.SOCKS5
    ),
    # elliottophellia/proxylist - nested path, per-country cuts
    # ClearProxy/checked-proxy-list - tested against popular sites
    # openproxyhub/proxy-exports
    # rix4uni/fresh-proxy-list - combined file
    Source(
        "https://raw.githubusercontent.com/rix4uni/fresh-proxy-list/main/proxylist.txt",
        Protocol.HTTP,
        notes="rix4uni, combined",
    ),
    # Thordata/awesome-free-proxy-list
    # saisuiu/Lionkings-Http-Proxys-Proxies
    Source(
        "https://raw.githubusercontent.com/saisuiu/Lionkings-Http-Proxys-Proxies/main/free.txt",
        Protocol.HTTP,
        notes="saisuiu, HTTP-focused",
    ),
    # proxifly (raw + jsdelivr CDN mirror)
    Source(
        "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/http/data.txt",
        Protocol.HTTP,
        notes="proxifly, 75k+ proxies",
    ),
    Source(
        "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/socks4/data.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/socks5/data.txt",
        Protocol.SOCKS5,
    ),
    Source(
        "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/https/data.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks4/data.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt",
        Protocol.SOCKS5,
    ),
    Source(
        "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/https/data.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/VPSLabCloud/VPSLab-Free-Proxy-List/main/http_all.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/VPSLabCloud/VPSLab-Free-Proxy-List/main/socks4_all.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/VPSLabCloud/VPSLab-Free-Proxy-List/main/socks5_all.txt",
        Protocol.SOCKS5,
    ),
    Source("https://raw.githubusercontent.com/adasd223/http-proxy-list-2026/main/http.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/adasd223/http-proxy-list-2026/main/socks4.txt", Protocol.SOCKS4
    ),
    Source(
        "https://raw.githubusercontent.com/adasd223/http-proxy-list-2026/main/socks5.txt", Protocol.SOCKS5
    ),
    Source("https://raw.githubusercontent.com/dpangestuw/Free-Proxy/main/http_proxies.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/dpangestuw/Free-Proxy/main/socks5_proxies.txt", Protocol.SOCKS5
    ),
    Source("https://raw.githubusercontent.com/r00tee/Proxy-List/main/Socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/r00tee/Proxy-List/main/Socks4.txt", Protocol.SOCKS4),
    Source("https://freshfreeproxylist.wordpress.com/", Protocol.HTTP),
    Source("https://free-proxy-list.net/", Protocol.HTTP),
    Source("https://www.sslproxies.org/", Protocol.HTTP),
    Source("https://us-proxy.org/", Protocol.HTTP),
    Source("https://www.socks-proxy.net/", Protocol.SOCKS4),
    Source("https://webanetlabs.net/publ/24", Protocol.HTTP),
    Source("https://proxyhub.me/en/all-socks-proxy-list.html", Protocol.SOCKS5),
    Source("https://papaproxy.net/ru/socks.php", Protocol.SOCKS5),
    Source("https://papaproxy.net/ru/socks5.php", Protocol.SOCKS5),
    Source("https://cyber-gateway.net/get-proxy/free-proxy/56-free-socks-proxy", Protocol.SOCKS5),
    # ----- Added Dec 2026 (checked live and returning proxies) -----
    Source("https://www.proxy-list.download/api/v1/get?type=http", Protocol.HTTP),
    Source("https://www.proxy-list.download/api/v1/get?type=https", Protocol.HTTP),
    Source("https://www.proxy-list.download/api/v1/get?type=socks4", Protocol.SOCKS4),
    Source("https://www.proxy-list.download/api/v1/get?type=socks5", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/proxylist-to/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxylist-to/proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/proxylist-to/proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source(
        "https://raw.githubusercontent.com/Anonym0usWork1221/Free-Proxies/main/proxy_files/http_proxies.txt",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/Anonym0usWork1221/Free-Proxies/main/proxy_files/socks4_proxies.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/Anonym0usWork1221/Free-Proxies/main/proxy_files/socks5_proxies.txt",
        Protocol.SOCKS5,
    ),
    Source("https://raw.githubusercontent.com/B4RC0DE-TM/proxy-list/main/HTTP.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/B4RC0DE-TM/proxy-list/main/SOCKS4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/B4RC0DE-TM/proxy-list/main/SOCKS5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/rdavydov/proxy-list/main/proxies/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/rdavydov/proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/rdavydov/proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/TuanMinPay/live-proxy/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/TuanMinPay/live-proxy/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/TuanMinPay/live-proxy/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/themiralay/Proxy-List-World/master/data.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list.txt", Protocol.HTTP),
    # ----- Country-specific -----
    Source(
        "https://fineproxy.org/free-proxies/asia/china/",
        Protocol.HTTP,
        notes="country-specific: China, 15-min refresh",
    ),
)


# ----- Extra sources from pull request 1 (verified reachable + parseable) -----
_EXTRA_SOURCES: Final[tuple[Source, ...]] = (
    # HTTP
    Source("https://hproxy.com/api/proxy-list?format=txt&protocol=http", Protocol.HTTP),
    Source("https://proxmint.com/api/free-proxies?protocol=http&format=txt", Protocol.HTTP),
    Source("https://proxmint.com/api/free-proxies?protocol=https&format=txt", Protocol.HTTP),
    Source("https://proxy-scraper.de/http.txt", Protocol.HTTP),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=http",
        Protocol.HTTP,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=http",
        Protocol.HTTP,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc&protocols=http",
        Protocol.HTTP,
    ),
    Source(
        "https://proxywing.com/api/free-proxy-list?format=txt&protocol=http&proxy_format=ipport",
        Protocol.HTTP,
    ),
    Source(
        "https://proxywing.com/api/free-proxy-list?format=txt&protocol=https&proxy_format=ipport",
        Protocol.HTTP,
    ),
    Source(
        "https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/http.txt", Protocol.HTTP
    ),
    Source(
        "https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/https.txt", Protocol.HTTP
    ),
    Source("https://raw.githubusercontent.com/ErcinDedeoglu/proxies/main/proxies/http.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/FusionProxies/free-proxy-list/main/proxies/http.txt", Protocol.HTTP
    ),
    Source("https://raw.githubusercontent.com/MADEVAL/free-proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/MuRongPIG/Proxy-Master/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ProxyScraper/ProxyScraper/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/Vann-Dev/proxy-list/main/proxies/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/gproxynet/free-proxy-list/main/http.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/litportnet/free-proxy-list/live/proxies/http.txt", Protocol.HTTP
    ),
    Source("https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxio-io/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/http.txt", Protocol.HTTP),
    Source(
        "https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/https.txt", Protocol.HTTP
    ),
    Source("https://raw.githubusercontent.com/proxy-free/free-proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/stormsia/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/gfpcom/free-proxy-list/wiki/lists/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/zloi-user/hideip.me/main/http.txt", Protocol.HTTP),
    # SOCKS4
    Source("https://hproxy.com/api/proxy-list?format=txt&protocol=socks4", Protocol.SOCKS4),
    Source("https://proxmint.com/api/free-proxies?protocol=socks4&format=txt", Protocol.SOCKS4),
    Source("https://proxy-scraper.de/socks4.txt", Protocol.SOCKS4),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=socks4",
        Protocol.SOCKS4,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=socks4",
        Protocol.SOCKS4,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc&protocols=socks4",
        Protocol.SOCKS4,
    ),
    Source(
        "https://proxywing.com/api/free-proxy-list?format=txt&protocol=socks4&proxy_format=ipport",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/socks4.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/ErcinDedeoglu/proxies/main/proxies/socks4.txt", Protocol.SOCKS4
    ),
    Source(
        "https://raw.githubusercontent.com/FusionProxies/free-proxy-list/main/proxies/socks4.txt",
        Protocol.SOCKS4,
    ),
    Source("https://raw.githubusercontent.com/MADEVAL/free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/MuRongPIG/Proxy-Master/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/Vann-Dev/proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/gproxynet/free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source(
        "https://raw.githubusercontent.com/litportnet/free-proxy-list/live/proxies/socks4.txt",
        Protocol.SOCKS4,
    ),
    Source(
        "https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/socks4.txt", Protocol.SOCKS4
    ),
    Source("https://raw.githubusercontent.com/proxio-io/proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source(
        "https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4
    ),
    Source("https://raw.githubusercontent.com/proxy-free/free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/prxchk/proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/zloi-user/hideip.me/main/socks4.txt", Protocol.SOCKS4),
    # SOCKS5
    Source("https://hproxy.com/api/proxy-list?format=txt&protocol=socks5", Protocol.SOCKS5),
    Source("https://proxmint.com/api/free-proxies?protocol=socks5&format=txt", Protocol.SOCKS5),
    Source("https://proxy-scraper.de/socks5.txt", Protocol.SOCKS5),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=socks5",
        Protocol.SOCKS5,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=socks5",
        Protocol.SOCKS5,
    ),
    Source(
        "https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc&protocols=socks5",
        Protocol.SOCKS5,
    ),
    Source(
        "https://proxywing.com/api/free-proxy-list?format=txt&protocol=socks5&proxy_format=ipport",
        Protocol.SOCKS5,
    ),
    Source(
        "https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/socks5.txt",
        Protocol.SOCKS5,
    ),
    Source(
        "https://raw.githubusercontent.com/ErcinDedeoglu/proxies/main/proxies/socks5.txt", Protocol.SOCKS5
    ),
    Source(
        "https://raw.githubusercontent.com/FusionProxies/free-proxy-list/main/proxies/socks5.txt",
        Protocol.SOCKS5,
    ),
    Source("https://raw.githubusercontent.com/MADEVAL/free-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/MuRongPIG/Proxy-Master/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/Vann-Dev/proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/gproxynet/free-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source(
        "https://raw.githubusercontent.com/litportnet/free-proxy-list/live/proxies/socks5.txt",
        Protocol.SOCKS5,
    ),
    Source(
        "https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/socks5.txt", Protocol.SOCKS5
    ),
    Source("https://raw.githubusercontent.com/proxio-io/proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source(
        "https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5
    ),
    Source("https://raw.githubusercontent.com/proxy-free/free-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/prxchk/proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/stormsia/proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/gfpcom/free-proxy-list/wiki/lists/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/zloi-user/hideip.me/main/socks5.txt", Protocol.SOCKS5),
)

ALL_SOURCES: Final[tuple[Source, ...]] = _HTTP_SOURCES + _EXTRA_SOURCES


def sources_for(protocols: Iterable[Protocol]) -> tuple[Source, ...]:
    wanted = set(protocols)
    return tuple(s for s in ALL_SOURCES if s.protocol in wanted)


# Source health tracking.


@dataclass
class SourceHealth:
    """Rollup of success/failure history for a single source.

    These numbers come from downloading and parsing a list. They say nothing
    about whether any listed proxy works.
    """

    key: str
    successes: int = 0
    failures: int = 0
    last_success_ts: float = 0.0
    last_failure_ts: float = 0.0
    last_seen_count: int = 0
    consecutive_failures: int = 0

    @property
    def success_rate(self) -> float:
        total = self.successes + self.failures
        return self.successes / total if total else 0.0

    STALE_AFTER_FAILURES: ClassVar[int] = 5
    STALE_TTL_SECONDS: ClassVar[float] = 12 * 3600

    @property
    def is_stale(self) -> bool:
        if self.consecutive_failures < self.STALE_AFTER_FAILURES:
            return False
        if not self.last_failure_ts:
            return True
        return (time.time() - self.last_failure_ts) < self.STALE_TTL_SECONDS

    def record_success(self, *, count: int) -> None:
        self.successes += 1
        self.last_success_ts = time.time()
        self.last_seen_count = count
        self.consecutive_failures = 0

    def record_failure(self) -> None:
        self.failures += 1
        self.last_failure_ts = time.time()
        self.consecutive_failures += 1

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> SourceHealth:
        if not isinstance(data, dict):
            raise TypeError("health entry must be an object")
        counts = ("successes", "failures", "last_seen_count", "consecutive_failures")
        numbers = ("last_success_ts", "last_failure_ts")
        values: dict = {"key": str(data.get("key", ""))}
        for name in counts:
            raw = data.get(name, 0)
            if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
                raise ValueError(f"invalid count in {name}")
            values[name] = raw
        for name in numbers:
            raw = data.get(name, 0.0)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError(f"invalid timestamp in {name}")
            values[name] = float(raw)
        return cls(**values)


class SourceHealthBook:
    """Persistent ledger of per-source health.

    Backed by a JSON file on disk. Use ``record()`` to update, ``is_stale()``
    to check, and ``save()`` to persist after a run.
    """

    DEFAULT_PATH = Path("sources_health.json")

    def __init__(self, path: Path | None = None, *, auto_load: bool = True) -> None:
        self.path = Path(path) if path else self.DEFAULT_PATH
        self._records: dict[str, SourceHealth] = {}
        self.problems: list[str] = []
        if auto_load and self.path.exists():
            self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeError) as exc:
            self.problems.append(f"health history unreadable: {exc}")
            return
        if not isinstance(data, dict):
            self.problems.append("health history is not a JSON object; starting fresh")
            return
        for key, entry in data.items():
            try:
                record = SourceHealth.from_dict(entry)
            except (TypeError, ValueError) as exc:
                self.problems.append(f"dropped health record {key!r}: {exc}")
                continue
            self._records[str(key)] = record

    def get(self, source: Source) -> SourceHealth:
        if source.key not in self._records:
            self._records[source.key] = SourceHealth(key=source.key)
        return self._records[source.key]

    def record_success(self, source: Source, *, count: int) -> None:
        self.get(source).record_success(count=count)

    def record_failure(self, source: Source) -> None:
        self.get(source).record_failure()

    def is_stale(self, source: Source) -> bool:
        return self.get(source).is_stale

    def reset_consecutive(self, source: Source) -> None:
        """Clear the consecutive-failure counter - useful after a manual refresh."""
        self.get(source).consecutive_failures = 0

    def clear(self) -> None:
        self._records.clear()

    def save(self) -> None:
        try:
            payload = {k: v.as_dict() for k, v in self._merged().items()}
            self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            return

    def _merged(self) -> dict[str, SourceHealth]:
        merged = dict(self._records)
        if not self.path.exists():
            return merged
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeError):
            return merged
        if not isinstance(data, dict):
            return merged
        for key, entry in data.items():
            try:
                other = SourceHealth.from_dict(entry)
            except (TypeError, ValueError):
                continue
            mine = merged.get(str(key))
            if mine is None:
                merged[str(key)] = other
                continue
            mine.successes = max(mine.successes, other.successes)
            mine.failures = max(mine.failures, other.failures)
            mine.last_seen_count = max(mine.last_seen_count, other.last_seen_count)
            mine.last_success_ts = max(mine.last_success_ts, other.last_success_ts)
            mine.last_failure_ts = max(mine.last_failure_ts, other.last_failure_ts)
            mine.consecutive_failures = max(mine.consecutive_failures, other.consecutive_failures)
        return merged

    def snapshot(self) -> dict[str, dict]:
        """Return a JSON-serializable summary for the UI / debug."""
        return {k: v.as_dict() for k, v in self._records.items()}
