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
from typing import Final

from .protocols import Protocol


@dataclass(frozen=True, slots=True)
class Source:
    """A single proxy source endpoint."""

    url: str
    protocol: Protocol
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    notes: str = ""

    @property
    def key(self) -> str:
        """Stable identifier — same URL+method+headers share a health record."""
        return f"{self.method}:{self.url}"


# ---------------------------------------------------------------------------
# Source catalog.
#
# Sources are organized by protocol bucket. Each list intentionally overlaps
# with the others so a single dead source doesn't kill a whole protocol.
#
# Adding a source? Use ``Source(url, Protocol.X)``. For sources that emit a
# pre-formatted ``protocolipport`` string (e.g. the new Proxyscrape v4 API),
# the parser handles them automatically.
# ---------------------------------------------------------------------------

_HTTP_SOURCES: Final[tuple[Source, ...]] = (
    # ----- API endpoints -----
    Source("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=10000", Protocol.HTTP),
    Source("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=https&timeout=10000", Protocol.HTTP),
    Source("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks4&timeout=10000", Protocol.SOCKS4),
    Source("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=10000", Protocol.SOCKS5),
    Source(
        "https://api.proxyscrape.com/v4/free-proxy-list/get"
        "?request=display_proxies&proxy_format=protocolipport&format=text&protocol=http",
        Protocol.HTTP,
        notes="proxyscrape v4 — protocol-prefixed output",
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
    Source("https://openproxy.space/list/http", Protocol.HTTP, notes="json output"),
    Source("https://openproxy.space/list/socks4", Protocol.SOCKS4, notes="json output"),
    Source("https://openproxy.space/list/socks5", Protocol.SOCKS5, notes="json output"),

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
    Source("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS4_RAW.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS5_RAW.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxies-socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxies-socks5.txt", Protocol.SOCKS5),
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
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/proxy4parsing/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/http.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/https.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/socks4.txt", Protocol.SOCKS4),
    Source("https://api.openproxylist.xyz/socks5.txt", Protocol.SOCKS5),
    # Geonode paginated API. The protocol filter is essential: the unfiltered
    # response is multi-protocol and must never be labelled HTTP wholesale.
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=http", Protocol.HTTP, notes="geonode JSON HTTP"),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=http", Protocol.HTTP),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc&protocols=http", Protocol.HTTP),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=socks4", Protocol.SOCKS4, notes="geonode JSON SOCKS4"),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=socks4", Protocol.SOCKS4),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc&protocols=socks4", Protocol.SOCKS4),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=socks5", Protocol.SOCKS5, notes="geonode JSON SOCKS5"),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=socks5", Protocol.SOCKS5),
    Source("https://proxylist.geonode.com/api/proxy-list?limit=500&page=3&sort_by=lastChecked&sort_type=desc&protocols=socks5", Protocol.SOCKS5),
    Source("https://imtaqin.id/api/proxies", Protocol.HTTP),
    Source("http://pubproxy.com/api/proxy?limit=20&format=txt", Protocol.HTTP),

    # ----- Newly added (research Oct 2026) -----
    # mmpx12/proxy-list — hourly, all 4 protocols
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/http.txt", Protocol.HTTP, notes="mmpx12"),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks5.txt", Protocol.SOCKS5),
    # iplocate/free-proxy-list — cleanest plain-text format
    Source("https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/http.txt", Protocol.HTTP, notes="iplocate"),
    Source("https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/iplocate/free-proxy-list/main/protocols/socks5.txt", Protocol.SOCKS5),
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
    # databay-labs/free-proxy-list — 5 min refresh
    Source("https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/http.txt", Protocol.HTTP, notes="databay-labs"),
    Source("https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/databay-labs/free-proxy-list/master/socks5.txt", Protocol.SOCKS5),
    # ProxyScrape/free-proxy-list
    Source("https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/http/data.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/https/data.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/socks4/data.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/ProxyScrape/free-proxy-list/main/proxies/protocols/socks5/data.txt", Protocol.SOCKS5),
    # proxygenerator1/ProxyGenerator — Stable tier
    Source("https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/http.txt", Protocol.HTTP, notes="proxygenerator Stable"),
    Source("https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/proxygenerator1/ProxyGenerator/main/Stable/socks5.txt", Protocol.SOCKS5),
    # vmheaven/VMHeaven.io-Free-Proxy-List — AWS-filtered
    Source("https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/http.txt", Protocol.HTTP, notes="vmheaven, AWS-filtered"),
    Source("https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/vmheaven/VMHeaven.io-Free-Proxy-List/main/socks5.txt", Protocol.SOCKS5),
    # xyzs996/free-proxy-health-list — health-rechecked every 30 min
    Source("https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/http.txt", Protocol.HTTP, notes="xyzs996, health-rechecked"),
    Source("https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/xyzs996/free-proxy-health-list/main/socks5.txt", Protocol.SOCKS5),
    # elliottophellia/proxylist — nested path, per-country cuts
    Source("https://raw.githubusercontent.com/elliottophellia/proxylist/main/results/http/global/http_checked.txt", Protocol.HTTP, notes="elliottophellia"),
    Source("https://raw.githubusercontent.com/elliottophellia/proxylist/main/results/https/global/https_checked.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/elliottophellia/proxylist/main/results/socks4/global/socks4_checked.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/elliottophellia/proxylist/main/results/socks5/global/socks5_checked.txt", Protocol.SOCKS5),
    # ClearProxy/checked-proxy-list — tested against popular sites
    Source("https://raw.githubusercontent.com/ClearProxy/checked-proxy-list/main/http.txt", Protocol.HTTP, notes="ClearProxy, site-tested"),
    Source("https://raw.githubusercontent.com/ClearProxy/checked-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/ClearProxy/checked-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    # openproxyhub/proxy-exports
    Source("https://raw.githubusercontent.com/openproxyhub/proxy-exports/main/http.txt", Protocol.HTTP, notes="openproxyhub"),
    Source("https://raw.githubusercontent.com/openproxyhub/proxy-exports/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/openproxyhub/proxy-exports/main/socks5.txt", Protocol.SOCKS5),
    # rix4uni/fresh-proxy-list — combined file
    Source("https://raw.githubusercontent.com/rix4uni/fresh-proxy-list/main/proxylist.txt", Protocol.HTTP, notes="rix4uni, combined"),
    # Thordata/awesome-free-proxy-list
    Source("https://raw.githubusercontent.com/Thordata/awesome-free-proxy-list/main/http.txt", Protocol.HTTP, notes="Thordata, metadata-rich"),
    Source("https://raw.githubusercontent.com/Thordata/awesome-free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/Thordata/awesome-free-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    # saisuiu/Lionkings-Http-Proxys-Proxies
    Source("https://raw.githubusercontent.com/saisuiu/Lionkings-Http-Proxys-Proxies/main/free.txt", Protocol.HTTP, notes="saisuiu, HTTP-focused"),
    # proxifly (raw + jsdelivr CDN mirror)
    Source("https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/http/data.txt", Protocol.HTTP, notes="proxifly, 75k+ proxies"),
    Source("https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/socks4/data.txt", Protocol.SOCKS4),
    Source("https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/socks5/data.txt", Protocol.SOCKS5),
    Source("https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/https/data.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks4/data.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/https/data.txt", Protocol.HTTP),

    Source("https://raw.githubusercontent.com/VPSLabCloud/VPSLab-Free-Proxy-List/main/http_all.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/VPSLabCloud/VPSLab-Free-Proxy-List/main/socks4_all.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/VPSLabCloud/VPSLab-Free-Proxy-List/main/socks5_all.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/adasd223/http-proxy-list-2026/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/adasd223/http-proxy-list-2026/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/adasd223/http-proxy-list-2026/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/dpangestuw/Free-Proxy/main/http_proxies.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/dpangestuw/Free-Proxy/main/socks5_proxies.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/r00tee/Proxy-List/main/Http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/r00tee/Proxy-List/main/Socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/r00tee/Proxy-List/main/Socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/wiki/gfpcom/free-proxy-list/lists/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/wiki/gfpcom/free-proxy-list/lists/socks5.txt", Protocol.SOCKS5),
    Source("https://freshfreeproxylist.wordpress.com/", Protocol.HTTP),
    Source("https://www.my-proxy.com/free-proxy-list.html", Protocol.HTTP),
    Source("https://www.my-proxy.com/free-socks-4-proxy.html", Protocol.SOCKS4),
    Source("https://www.my-proxy.com/free-socks-5-proxy.html", Protocol.SOCKS5),
    Source("https://free-proxy-list.net/", Protocol.HTTP),
    Source("https://www.sslproxies.org/", Protocol.HTTP),
    Source("https://us-proxy.org/", Protocol.HTTP),
    Source("https://www.socks-proxy.net/", Protocol.SOCKS4),
    Source("https://webanetlabs.net/publ/24", Protocol.HTTP),
    Source("https://sockslist.us/Api?request=display&country=all&level=all&token=free", Protocol.SOCKS5),
    Source("https://proxyhub.me/en/all-socks-proxy-list.html", Protocol.SOCKS5),
    Source("https://papaproxy.net/ru/socks.php", Protocol.SOCKS5),
    Source("https://papaproxy.net/ru/socks5.php", Protocol.SOCKS5),
    Source("https://cyber-gateway.net/get-proxy/free-proxy/56-free-socks-proxy", Protocol.SOCKS5),
    Source("https://list.proxylistplus.com/Socks-List-1", Protocol.SOCKS4),
    Source("https://list.proxylistplus.com/HTTP-List-1", Protocol.HTTP),
    Source("https://api.nameless.com.np/api/proxy", Protocol.HTTP, notes="community-hosted API"),
    Source("https://www.proxyscan.io/api/proxy?format=txt&type=http", Protocol.HTTP),
    Source("https://www.proxyscan.io/api/proxy?format=txt&type=socks4", Protocol.SOCKS4),
    Source("https://www.proxyscan.io/api/proxy?format=txt&type=socks5", Protocol.SOCKS5),

    # ----- ProxMint (re-validated every 30 min, real request-through-proxy) -----
    Source("https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/http.txt", Protocol.HTTP, notes="proxmint github"),
    Source("https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/proxmint/free-proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),
    Source("https://proxmint.com/api/free-proxies?protocol=http&format=txt", Protocol.HTTP, notes="proxmint api"),
    Source("https://proxmint.com/api/free-proxies?protocol=https&format=txt", Protocol.HTTP),
    Source("https://proxmint.com/api/free-proxies?protocol=socks4&format=txt", Protocol.SOCKS4),
    Source("https://proxmint.com/api/free-proxies?protocol=socks5&format=txt", Protocol.SOCKS5),

    # ----- ProxyWing (checked every 5 min, free API no key) -----
    Source("https://proxywing.com/api/free-proxy-list?format=txt&protocol=http&proxy_format=ipport", Protocol.HTTP, notes="proxywing api"),
    Source("https://proxywing.com/api/free-proxy-list?format=txt&protocol=https&proxy_format=ipport", Protocol.HTTP),
    Source("https://proxywing.com/api/free-proxy-list?format=txt&protocol=socks4&proxy_format=ipport", Protocol.SOCKS4),
    Source("https://proxywing.com/api/free-proxy-list?format=txt&protocol=socks5&proxy_format=ipport", Protocol.SOCKS5),

    # ----- FusionProxies (5-source merge, ~30 min) -----
    Source("https://raw.githubusercontent.com/FusionProxies/free-proxy-list/main/proxies/http.txt", Protocol.HTTP, notes="FusionProxies"),
    Source("https://raw.githubusercontent.com/FusionProxies/free-proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/FusionProxies/free-proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),

    # ----- maximilianfeix (hourly real handshake + second request) -----
    Source("https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/http.txt", Protocol.HTTP, notes="maximilianfeix"),
    Source("https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://proxy-scraper.de/http.txt", Protocol.HTTP, notes="proxy-scraper.de mirror"),
    Source("https://proxy-scraper.de/socks4.txt", Protocol.SOCKS4),
    Source("https://proxy-scraper.de/socks5.txt", Protocol.SOCKS5),

    # ----- proxio-io (every ~20 min, protocol-checked) -----
    Source("https://raw.githubusercontent.com/proxio-io/proxy-list/main/http.txt", Protocol.HTTP, notes="proxio-io"),
    Source("https://raw.githubusercontent.com/proxio-io/proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/proxio-io/proxy-list/main/socks5.txt", Protocol.SOCKS5),

    # ----- proxy-free (every ~30 min) -----
    Source("https://raw.githubusercontent.com/proxy-free/free-proxy-list/main/http.txt", Protocol.HTTP, notes="proxy-free"),
    Source("https://raw.githubusercontent.com/proxy-free/free-proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/proxy-free/free-proxy-list/main/socks5.txt", Protocol.SOCKS5),

    # ----- HProxy live API (keyless; GitHub raw already present) -----
    Source("https://hproxy.com/api/proxy-list?format=txt&protocol=http", Protocol.HTTP, notes="hproxy api"),
    Source("https://hproxy.com/api/proxy-list?format=txt&protocol=socks4", Protocol.SOCKS4),
    Source("https://hproxy.com/api/proxy-list?format=txt&protocol=socks5", Protocol.SOCKS5),

    # ----- stormsia (frequent refresh; protocol-prefixed lines OK for parser) -----
    Source("https://raw.githubusercontent.com/stormsia/proxy-list/main/http.txt", Protocol.HTTP, notes="stormsia"),
    Source("https://raw.githubusercontent.com/stormsia/proxy-list/main/socks5.txt", Protocol.SOCKS5),

    # ----- Vann-Dev (raw lists; check will filter dead) -----
    Source("https://raw.githubusercontent.com/Vann-Dev/proxy-list/main/proxies/http.txt", Protocol.HTTP, notes="Vann-Dev"),
    Source("https://raw.githubusercontent.com/Vann-Dev/proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/Vann-Dev/proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),

    # ----- More free APIs / raw lists (no signup) -----
    Source("https://www.proxy-list.download/api/v1/get?type=http", Protocol.HTTP),
    Source("https://www.proxy-list.download/api/v1/get?type=https", Protocol.HTTP),
    Source("https://www.proxy-list.download/api/v1/get?type=socks4", Protocol.SOCKS4),
    Source("https://www.proxy-list.download/api/v1/get?type=socks5", Protocol.SOCKS5),
    Source("https://api.openproxylist.xyz/http.txt", Protocol.HTTP),
    Source("https://api.openproxylist.xyz/socks4.txt", Protocol.SOCKS4),
    Source("https://api.openproxylist.xyz/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS4_RAW.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS5_RAW.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/https.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/hookzof/socks5_list/master/proxy.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/prxchk/proxy-list/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/prxchk/proxy-list/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/prxchk/proxy-list/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/zloi-user/hideip.me/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/zloi-user/hideip.me/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/zloi-user/hideip.me/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/MuRongPIG/Proxy-Master/main/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/MuRongPIG/Proxy-Master/main/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/MuRongPIG/Proxy-Master/main/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/officialputuid/KangProxy/KangProxy/http/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/officialputuid/KangProxy/KangProxy/socks4/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/officialputuid/KangProxy/KangProxy/socks5/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/ErcinDedeoglu/proxies/main/proxies/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/ErcinDedeoglu/proxies/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/ErcinDedeoglu/proxies/main/proxies/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/Anonym0usWork1221/Free-Proxies/main/proxy_files/http_proxies.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/Anonym0usWork1221/Free-Proxies/main/proxy_files/socks4_proxies.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/Anonym0usWork1221/Free-Proxies/main/proxy_files/socks5_proxies.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/UptimerBot/proxy-list/main/proxies/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/UptimerBot/proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/UptimerBot/proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),
    Source("https://raw.githubusercontent.com/yemixzy/proxy-list/main/proxies/http.txt", Protocol.HTTP),
    Source("https://raw.githubusercontent.com/yemixzy/proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4),
    Source("https://raw.githubusercontent.com/yemixzy/proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5),

    # ----- Additional independent feeds (verified catalog entries, Dec 2026) -----
    # MADEVAL: daily rebuilt, format-clean lists with per-protocol files.
    Source("https://raw.githubusercontent.com/MADEVAL/free-proxy-list/main/http.txt", Protocol.HTTP, notes="MADEVAL daily list"),
    Source("https://raw.githubusercontent.com/MADEVAL/free-proxy-list/main/socks4.txt", Protocol.SOCKS4, notes="MADEVAL daily list"),
    Source("https://raw.githubusercontent.com/MADEVAL/free-proxy-list/main/socks5.txt", Protocol.SOCKS5, notes="MADEVAL daily list"),

    # Dahono: separately published HTTP, HTTPS-capable HTTP, SOCKS4 and SOCKS5.
    Source("https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/http.txt", Protocol.HTTP, notes="Dahono, periodically live-tested"),
    Source("https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/https.txt", Protocol.HTTP, notes="Dahono HTTPS-capable HTTP"),
    Source("https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/socks4.txt", Protocol.SOCKS4, notes="Dahono, periodically live-tested"),
    Source("https://raw.githubusercontent.com/Dahono-com/free-proxy-list/main/proxies/socks5.txt", Protocol.SOCKS5, notes="Dahono, periodically live-tested"),

    # Litport: live branch is refreshed frequently; protocol-specific feeds.
    Source("https://raw.githubusercontent.com/litportnet/free-proxy-list/live/proxies/http.txt", Protocol.HTTP, notes="Litport live feed"),
    Source("https://raw.githubusercontent.com/litportnet/free-proxy-list/live/proxies/socks4.txt", Protocol.SOCKS4, notes="Litport live feed"),
    Source("https://raw.githubusercontent.com/litportnet/free-proxy-list/live/proxies/socks5.txt", Protocol.SOCKS5, notes="Litport live feed"),

    # ProxyScraper: community-maintained, periodically refreshed lists.
    Source("https://raw.githubusercontent.com/ProxyScraper/ProxyScraper/main/http.txt", Protocol.HTTP, notes="ProxyScraper community feed"),
    Source("https://raw.githubusercontent.com/ProxyScraper/ProxyScraper/main/sock4.txt", Protocol.SOCKS4, notes="ProxyScraper community feed"),
    Source("https://raw.githubusercontent.com/ProxyScraper/ProxyScraper/main/sock5.txt", Protocol.SOCKS5, notes="ProxyScraper community feed"),

    # GProxyNet: small, separately published protocol samples refreshed regularly.
    Source("https://raw.githubusercontent.com/gproxynet/free-proxy-list/main/http.txt", Protocol.HTTP, notes="GProxyNet verified sample"),
    Source("https://raw.githubusercontent.com/gproxynet/free-proxy-list/main/socks4.txt", Protocol.SOCKS4, notes="GProxyNet verified sample"),
    Source("https://raw.githubusercontent.com/gproxynet/free-proxy-list/main/socks5.txt", Protocol.SOCKS5, notes="GProxyNet verified sample"),

    # ----- Country-specific (opt-in via --extra-sources) -----
    Source("https://proxy5.net/free-proxy/iran", Protocol.HTTP, notes="country-specific: Iran"),
    Source("https://proxy5.net/free-proxy/china", Protocol.HTTP, notes="country-specific: China"),
    Source("https://fineproxy.org/free-proxies/asia/china/", Protocol.HTTP, notes="country-specific: China, 15-min refresh"),
    Source("https://saisuiu/Lionkings-Http-Proxys-Proxies/main/cnfree.txt", Protocol.HTTP, notes="country-specific: China"),
)

# HTML / site-specific sources. Enabled with --extra-sources.
# Specialized parsers for these hosts live in parser.py (_SITE_PARSERS).
_EXTRA_SOURCES: Final[tuple[Source, ...]] = (
    # --- Hidemy.name ---
    Source("https://hidemy.name/en/proxy-list/", Protocol.HTTP, notes="hidemy main"),
    Source("https://hidemy.name/en/proxy-list/?type=h#list", Protocol.HTTP, notes="hidemy http"),
    Source("https://hidemy.name/en/proxy-list/?type=s#list", Protocol.HTTP, notes="hidemy https"),
    Source("https://hidemy.name/en/proxy-list/?type=4#list", Protocol.SOCKS4, notes="hidemy socks4"),
    Source("https://hidemy.name/en/proxy-list/?type=5#list", Protocol.SOCKS5, notes="hidemy socks5"),
    Source("https://hide.mn/en/proxy-list/", Protocol.HTTP, notes="hide.mn mirror"),

    # --- Spys.one ---
    Source("https://spys.one/en/free-proxy-list/", Protocol.HTTP, notes="spys.one main"),
    Source("https://spys.one/en/free-proxy-list/US/", Protocol.HTTP, notes="spys.one US"),
    Source("https://spys.one/en/free-proxy-list/RU/", Protocol.HTTP, notes="spys.one RU"),
    Source("https://spys.one/en/free-proxy-list/DE/", Protocol.HTTP, notes="spys.one DE"),
    Source("https://spys.one/en/free-proxy-list/FR/", Protocol.HTTP, notes="spys.one FR"),
    Source("https://spys.one/en/https-ssl-proxy/", Protocol.HTTP, notes="spys.one https"),
    Source("https://spys.one/en/socks-proxy-list/", Protocol.SOCKS5, notes="spys.one socks"),

    # --- Free Proxy World ---
    Source("https://www.freeproxy.world/?type=http", Protocol.HTTP, notes="freeproxy.world http"),
    Source("https://www.freeproxy.world/?type=https", Protocol.HTTP, notes="freeproxy.world https"),
    Source("https://www.freeproxy.world/?type=socks4", Protocol.SOCKS4, notes="freeproxy.world socks4"),
    Source("https://www.freeproxy.world/?type=socks5", Protocol.SOCKS5, notes="freeproxy.world socks5"),
    Source("https://www.freeproxy.world/?country=US&type=http", Protocol.HTTP, notes="freeproxy.world US"),
    Source("https://www.freeproxy.world/?country=RU&type=http", Protocol.HTTP, notes="freeproxy.world RU"),

    # --- ProxyDB ---
    Source("https://proxydb.net/", Protocol.HTTP, notes="proxydb main"),
    Source("https://proxydb.net/?protocol=http", Protocol.HTTP, notes="proxydb http"),
    Source("https://proxydb.net/?protocol=socks5", Protocol.SOCKS5, notes="proxydb socks5"),

    # --- Proxy Nova ---
    Source("https://www.proxynova.com/proxy-list/", Protocol.HTTP, notes="proxynova main"),
    Source("https://www.proxynova.com/proxy-server-list/country-us/", Protocol.HTTP, notes="proxynova US"),
    Source("https://www.proxynova.com/proxy-server-list/country-ru/", Protocol.HTTP, notes="proxynova RU"),

    # --- Other HTML sources ---
    Source("https://free.geonix.com/en/", Protocol.HTTP, notes="geonix"),
    Source("https://advanced.name/freeproxy", Protocol.HTTP, notes="advanced.name"),
)

def _unique_source_entries(sources: Iterable[Source]) -> tuple[Source, ...]:
    """Return unique source endpoints without allowing protocol collisions."""
    seen: set[tuple[str, Protocol]] = set()
    unique: list[Source] = []
    for source in sources:
        key = (source.url, source.protocol)
        if key not in seen:
            seen.add(key)
            unique.append(source)
    return tuple(unique)


# All sources combined (extra ones are opt-in), with duplicate catalog rows
# removed once at import time. The same URL assigned to different protocols
# remains a distinct record only if explicitly intended.
ALL_SOURCES: Final[tuple[Source, ...]] = _unique_source_entries(
    _HTTP_SOURCES + _EXTRA_SOURCES
)


def sources_for(protocols: Iterable[Protocol], *, include_extra: bool = False) -> tuple[Source, ...]:
    """Return the subset of sources that match any of the given protocols.

    Deduplicates by ``(url, protocol)`` so the same endpoint is not fetched
    twice when it was listed more than once in the catalog.
    """
    wanted = set(protocols)
    pool = ALL_SOURCES if include_extra else _unique_source_entries(_HTTP_SOURCES)
    seen: set[tuple[str, Protocol]] = set()
    out: list[Source] = []
    for s in pool:
        if s.protocol not in wanted:
            continue
        key = (s.url, s.protocol)
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return tuple(out)


def sources_by_protocol(
    protocols: Iterable[Protocol], *, include_extra: bool = False
) -> dict[Protocol, list[Source]]:
    bucket: dict[Protocol, list[Source]] = {p: [] for p in protocols}
    for src in sources_for(protocols, include_extra=include_extra):
        bucket[src.protocol].append(src)
    return bucket


# ---------------------------------------------------------------------------
# Source health tracking.
# ---------------------------------------------------------------------------


SOURCE_FAILURE_COOLDOWN_SECONDS: Final[int] = 60 * 60


@dataclass
class SourceHealth:
    """Rollup of success/failure history for a single source."""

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

    @property
    def is_stale(self) -> bool:
        # Temporarily cool down a dead source after repeated failures. A source
        # can recover, so it must be retried after the cooldown rather than
        # being excluded forever by persistent health state.
        return (
            self.consecutive_failures >= 5
            and time.time() - self.last_failure_ts < SOURCE_FAILURE_COOLDOWN_SECONDS
        )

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
        return cls(**data)


class SourceHealthBook:
    """Persistent ledger of per-source health.

    Backed by a JSON file on disk. Use ``record()`` to update, ``is_stale()``
    to check, and ``save()`` to persist after a run.
    """

    DEFAULT_PATH = Path("sources_health.json")

    def __init__(self, path: Path | None = None, *, auto_load: bool = True) -> None:
        self.path = Path(path) if path else self.DEFAULT_PATH
        self._records: dict[str, SourceHealth] = {}
        if auto_load and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                for key, entry in data.items():
                    self._records[key] = SourceHealth.from_dict(entry)
            except (json.JSONDecodeError, OSError, TypeError):
                # Corrupt or unreadable file — start fresh.
                self._records = {}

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
        """Clear the consecutive-failure counter — useful after a manual refresh."""
        self.get(source).consecutive_failures = 0

    def save(self) -> None:
        try:
            payload = {k: v.as_dict() for k, v in self._records.items()}
            self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def snapshot(self) -> dict[str, dict]:
        """Return a JSON-serializable summary for the UI / debug."""
        return {k: v.as_dict() for k, v in self._records.items()}
