"""Open-License Public Academic & Statistical API Fetchers (Wikipedia CC-BY-SA, arXiv OA, World Bank CC-BY)."""

from __future__ import annotations

import hashlib
import json
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import httpx


USER_AGENT = "IeltsEatsEdTech/1.0 (Open-License Academic Study Builder; https://localhost:3000)"

ALLOWED_HOSTS: dict[str, tuple[str, ...]] = {
    "wikipedia": ("en.wikipedia.org",),
    "arxiv": ("arxiv.org", "export.arxiv.org"),
    "worldbank": ("api.worldbank.org", "data.worldbank.org"),
}


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_sha256(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_https_url(url: str, *, source: str) -> str:
    """Enforce HTTPS and verify the hostname matches the expected official open-license domain."""
    clean = (url or "").strip()
    if not clean:
        raise OpenSourceFetchError(f"Missing source URL for '{source}'.")
    parsed = urllib.parse.urlparse(clean)
    scheme = parsed.scheme.lower()
    if scheme == "http" and source == "arxiv":
        parsed = parsed._replace(scheme="https")
        scheme = "https"
    if scheme != "https":
        raise OpenSourceFetchError(f"Rejected non-HTTPS source URL for '{source}': {clean}")
    if parsed.username or parsed.password:
        raise OpenSourceFetchError(f"Rejected URL with embedded credentials for '{source}'.")
    if parsed.port not in (None, 443):
        raise OpenSourceFetchError(f"Rejected non-standard port '{parsed.port}' for source '{source}'.")
    host = (parsed.hostname or "").lower()
    allowed = ALLOWED_HOSTS.get(source, ())
    if not host or host not in allowed:
        raise OpenSourceFetchError(f"Rejected untrusted host '{host}' for source '{source}'.")
    return urllib.parse.urlunparse(parsed)

WORLD_BANK_INDICATORS: list[tuple[tuple[str, ...], str, str, str]] = [
    (("renewable", "solar", "wind", "clean energy", "energy"), "EG.FEC.RNEW.ZS", "Renewable Energy Share of Total Final Energy Consumption (%)", "%"),
    (("co2", "carbon", "emission", "climate", "warming"), "EN.GHG.CO2.PC.CE.AR5", "CO2 Emissions per Capita (Metric Tons)", "t"),
    (("internet", "digital", "online", "broadband", "tech"), "IT.NET.USER.ZS", "Individuals Using the Internet (% of Population)", "%"),
    (("urban", "city", "cities", "housing", "population"), "SP.URB.TOTL.IN.ZS", "Urban Population Share (% of Total Population)", "%"),
    (("health", "life", "aging", "medical", "hospital"), "SP.DYN.LE00.IN", "Life Expectancy at Birth (Years)", "yrs"),
    (("education", "school", "university", "literacy"), "SE.TER.ENRR", "Tertiary School Enrollment (% Gross)", "%"),
    (("electricity", "power", "grid"), "EG.ELC.ACCS.ZS", "Access to Electricity (% of Population)", "%"),
]

WORLD_BANK_COUNTRIES = [
    ("DNK", "Denmark"),
    ("DEU", "Germany"),
    ("BRA", "Brazil"),
    ("JPN", "Japan"),
    ("IND", "India"),
]


class OpenSourceFetchError(RuntimeError):
    """Raised when an open-license public API cannot be reached or returns no matching data."""


MAX_OPEN_SOURCE_RESPONSE_BYTES = 2 * 1024 * 1024


def _client(
    *,
    source: str,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = 15.0,
) -> httpx.AsyncClient:
    async def _guard_outgoing_request(request: httpx.Request) -> None:
        # Validate every request (including 3xx redirect hops) against the source's HTTPS allowlist
        _normalize_https_url(str(request.url), source=source)

    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "headers": {"User-Agent": USER_AGENT, "Accept": "application/json, application/xml"},
        "follow_redirects": True,
        "max_redirects": 3,
        "event_hooks": {"request": [_guard_outgoing_request]},
    }
    if transport is not None:
        kwargs["transport"] = transport
    else:
        kwargs["verify"] = True
    return httpx.AsyncClient(**kwargs)


async def fetch_wikipedia_article(
    topic: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch CC-BY-SA Wikipedia summary + plain-text extract for authentic Reading/Listening grounding."""
    clean_topic = topic.strip()
    if not clean_topic:
        raise OpenSourceFetchError("Topic cannot be empty.")

    slug = urllib.parse.quote(clean_topic.replace(" ", "_"), safe="")
    summary_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"

    try:
        async with _client(source="wikipedia", transport=transport) as client:
            sum_resp = await client.get(summary_url)
            resolved_title = clean_topic
            page_url = f"https://en.wikipedia.org/wiki/{slug}"
            summary_extract = ""

            if sum_resp.status_code == 200:
                s_data = sum_resp.json()
                if not isinstance(s_data, dict):
                    raise OpenSourceFetchError("Wikipedia summary endpoint returned non-object JSON.")
                resolved_title = str(s_data.get("title") or clean_topic)
                summary_extract = str(s_data.get("extract") or "").strip()
                page_url = str(s_data.get("content_urls", {}).get("desktop", {}).get("page") or page_url)
            else:
                # Fallback search via MediaWiki OpenSearch API
                sr = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "opensearch",
                        "search": clean_topic,
                        "limit": 1,
                        "namespace": 0,
                        "format": "json",
                    },
                )
                if sr.status_code == 200:
                    arr = sr.json()
                    if isinstance(arr, list) and len(arr) >= 4 and arr[1]:
                        resolved_title = str(arr[1][0])
                        page_url = str(arr[3][0])

            # Fetch full plain-text extract (trimmed safely to ~6,500 chars for LLM adaptation)
            ext_resp = await client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "prop": "extracts",
                    "explaintext": "1",
                    "exchars": "6500",
                    "redirects": "1",
                    "format": "json",
                    "titles": resolved_title,
                },
            )
            full_extract = summary_extract
            if ext_resp.status_code == 200:
                ext_json = ext_resp.json()
                pages = ext_json.get("query", {}).get("pages", {}) if isinstance(ext_json, dict) else {}
                for page_obj in pages.values():
                    if isinstance(page_obj, dict) and page_obj.get("extract"):
                        full_extract = str(page_obj["extract"]).strip()
                        resolved_title = str(page_obj.get("title") or resolved_title)
                        break

            if len(full_extract) < 80:
                raise OpenSourceFetchError(f"No substantive Wikipedia article found for '{clean_topic}'.")

            verified_url = _normalize_https_url(page_url, source="wikipedia")
            trimmed_extract = full_extract[:6500]
            return {
                "source": "wikipedia",
                "title": resolved_title,
                "extract": trimmed_extract,
                "url": verified_url,
                "fetched_at": _utcnow_iso(),
                "content_sha256": _compute_sha256(trimmed_extract),
                "attribution": f"Wikipedia (CC BY-SA 4.0) — {resolved_title} ({verified_url})",
            }
    except OpenSourceFetchError:
        raise
    except Exception as exc:
        raise OpenSourceFetchError(f"Could not fetch Wikipedia article for '{clean_topic}': {exc}") from exc


async def fetch_arxiv_abstracts(
    topic: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch Open-Access academic abstracts from arXiv Atom API."""
    clean_topic = topic.strip()
    if not clean_topic:
        raise OpenSourceFetchError("Topic cannot be empty.")

    try:
        async with _client(source="arxiv", transport=transport) as client:
            resp = await client.get(
                "https://export.arxiv.org/api/query",
                params={"search_query": f"all:{clean_topic}", "start": 0, "max_results": 3},
            )
            resp.raise_for_status()
            if len(resp.content) > MAX_OPEN_SOURCE_RESPONSE_BYTES:
                raise OpenSourceFetchError("arXiv response exceeded safe size limit.")
            xml_text = resp.text
            if "<!ENTITY" in xml_text.upper() or "<!DOCTYPE" in xml_text.upper():
                raise OpenSourceFetchError("Rejected unsafe XML declarations in arXiv response.")
            root = ET.fromstring(xml_text)
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            entries = root.findall("atom:entry", ns)
            if not entries:
                raise OpenSourceFetchError(f"No arXiv papers found for '{clean_topic}'.")

            titles: list[str] = []
            blocks: list[str] = []
            first_url = "https://arxiv.org"
            for idx, entry in enumerate(entries):
                t = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip().replace("\n", " ")
                s = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip().replace("\n", " ")
                link = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
                if idx == 0 and link:
                    first_url = link
                if t and s:
                    titles.append(t)
                    blocks.append(f"Study {idx + 1}: {t}\nAbstract: {s}")

            if not blocks:
                raise OpenSourceFetchError(f"arXiv returned empty abstracts for '{clean_topic}'.")

            verified_url = _normalize_https_url(first_url, source="arxiv")
            joined = "\n\n".join(blocks)[:6500]
            return {
                "source": "arxiv",
                "title": titles[0],
                "extract": joined,
                "url": verified_url,
                "fetched_at": _utcnow_iso(),
                "content_sha256": _compute_sha256(joined),
                "attribution": f"arXiv Open Access — {titles[0]} ({verified_url})",
            }
    except OpenSourceFetchError:
        raise
    except Exception as exc:
        raise OpenSourceFetchError(f"Could not fetch arXiv abstracts for '{clean_topic}': {exc}") from exc


def select_world_bank_indicator(topic: str) -> tuple[str, str, str]:
    low = topic.lower()
    for keywords, code, label, unit in WORLD_BANK_INDICATORS:
        if any(kw in low for kw in keywords):
            return code, label, unit
    return WORLD_BANK_INDICATORS[0][1], WORLD_BANK_INDICATORS[0][2], WORLD_BANK_INDICATORS[0][3]


async def fetch_world_bank_dataset(
    topic: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch real numeric multi-country indicator time series from World Bank Open Data API v2."""
    code, label, unit = select_world_bank_indicator(topic)
    iso_list = ";".join(c[0] for c in WORLD_BANK_COUNTRIES)
    url = f"https://api.worldbank.org/v2/country/{iso_list}/indicator/{code}"

    try:
        async with _client(source="worldbank", transport=transport) as client:
            resp = await client.get(url, params={"date": "2010:2022", "format": "json", "per_page": 200})
            resp.raise_for_status()
            if len(resp.content) > MAX_OPEN_SOURCE_RESPONSE_BYTES:
                raise OpenSourceFetchError("World Bank response exceeded safe size limit.")
            payload = resp.json()
            if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
                raise OpenSourceFetchError(f"World Bank returned unexpected payload for indicator {code}.")

            by_country: dict[str, dict[str, float]] = {}
            years_seen: set[str] = set()
            for row in payload[1]:
                if not isinstance(row, dict) or row.get("value") is None:
                    continue
                country_obj = row.get("country")
                c_name = str(country_obj.get("value") if isinstance(country_obj, dict) else "")
                yr = str(row.get("date") or "")
                val = float(row["value"])
                if c_name and yr:
                    by_country.setdefault(c_name, {})[yr] = val
                    years_seen.add(yr)

            # Pick 4 evenly spaced years that have broad coverage
            sorted_years = sorted(years_seen)
            if len(sorted_years) < 2:
                raise OpenSourceFetchError(f"World Bank indicator {code} had insufficient non-null years.")

            if len(sorted_years) >= 4:
                step = (len(sorted_years) - 1) / 3
                chosen_years = [sorted_years[round(i * step)] for i in range(4)]
                # Deduplicate preserving order
                chosen_years = list(dict.fromkeys(chosen_years))
            else:
                chosen_years = sorted_years

            columns = ["Country", *chosen_years]
            rows: list[list[str]] = []
            for _, cname in WORLD_BANK_COUNTRIES:
                c_data = by_country.get(cname, {})
                vals: list[str] = []
                for y in chosen_years:
                    v = c_data.get(y)
                    if v is None:
                        vals = []
                        break
                    formatted = f"{v:.1f}%" if unit == "%" else f"{v:.1f}"
                    vals.append(formatted)
                if vals:
                    rows.append([cname, *vals])

            if len(rows) < 2:
                raise OpenSourceFetchError(f"World Bank indicator {code} lacked complete multi-country rows.")

            verified_url = _normalize_https_url(f"https://data.worldbank.org/indicator/{code}", source="worldbank")
            canonical_table = json.dumps({"indicator": code, "columns": columns, "rows": rows}, sort_keys=True)
            return {
                "source": "worldbank",
                "indicator_code": code,
                "title": f"{label} ({chosen_years[0]}–{chosen_years[-1]})",
                "caption": f"World Bank Real Data: {label}",
                "columns": columns,
                "rows": rows,
                "url": verified_url,
                "fetched_at": _utcnow_iso(),
                "content_sha256": _compute_sha256(canonical_table),
                "attribution": f"World Bank Open Data (CC BY 4.0) — Indicator {code} ({label})",
            }
    except OpenSourceFetchError:
        raise
    except Exception as exc:
        raise OpenSourceFetchError(f"Could not fetch World Bank data for '{topic}': {exc}") from exc
