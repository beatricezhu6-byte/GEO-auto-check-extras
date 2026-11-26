"""Free-quota guarded client for Doubao Custom web search."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Callable


SEARCH_URL = "https://open.feedcoopapi.com/search_api/web_search"


class SearchQuotaExceeded(RuntimeError):
    """Raised before a provider call when the local monthly cap is exhausted."""


def _default_transport(url: str, headers: dict, payload: dict, timeout: float) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class DoubaoSearchClient:
    def __init__(
        self,
        *,
        api_key: str,
        db_path: str,
        monthly_limit: int = 480,
        timeout: float = 6,
        transport: Callable | None = None,
    ) -> None:
        self.api_key = str(api_key or "").strip()
        self.db_path = db_path
        self.monthly_limit = max(0, min(int(monthly_limit), 500))
        self.timeout = max(1.0, min(float(timeout), 8.0))
        self.transport = transport or _default_transport

    def _reserve_call(self) -> None:
        month = datetime.now().strftime("%Y-%m")
        conn = sqlite3.connect(self.db_path, timeout=10)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS doubao_search_usage (
                    usage_month TEXT PRIMARY KEY,
                    used_calls INTEGER NOT NULL DEFAULT 0 CHECK (used_calls >= 0),
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT used_calls FROM doubao_search_usage WHERE usage_month=?",
                (month,),
            ).fetchone()
            used = int(row[0]) if row else 0
            if used >= self.monthly_limit:
                raise SearchQuotaExceeded("monthly free search quota reached")
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                """
                INSERT INTO doubao_search_usage(usage_month, used_calls, updated_at)
                VALUES (?, 1, ?)
                ON CONFLICT(usage_month) DO UPDATE SET
                    used_calls=used_calls+1,
                    updated_at=excluded.updated_at
                """,
                (month, now),
            )
            conn.commit()
        finally:
            conn.close()

    async def search(self, query: str, count: int = 6) -> list[dict]:
        if not self.api_key:
            raise ValueError("Doubao search API key is not configured")
        query = " ".join(str(query or "").split()).strip()
        if not query:
            raise ValueError("Search query is empty")
        self._reserve_call()
        payload = {
            "Query": query[:500],
            "SearchType": "web",
            "Count": max(1, min(int(count), 10)),
            "Filter": {"NeedContent": True, "NeedUrl": True},
            "QueryControl": {"QueryRewrite": False},
        }
        response = await asyncio.to_thread(
            self.transport,
            SEARCH_URL,
            {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            payload,
            self.timeout,
        )
        raw_results = ((response or {}).get("Result") or {}).get("WebResults") or []
        results = []
        for item in raw_results[:10]:
            if not isinstance(item, dict):
                continue
            url = str(item.get("Url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            results.append(
                {
                    "title": str(item.get("Title") or "")[:200],
                    "url": url[:1000],
                    "snippet": str(item.get("Summary") or item.get("Snippet") or item.get("Content") or "")[:1200],
                }
            )
        return results


def format_search_context(results: list[dict]) -> str:
    blocks = []
    for index, item in enumerate(results[:6], 1):
        blocks.append(
            f"[{index}] {item.get('title', '')}\nURL: {item.get('url', '')}\n摘要: {item.get('snippet', '')}"
        )
    return "\n\n".join(blocks)


_MERCHANT_CATEGORY_WORDS = (
    "藤椒",
    "骨汤",
    "老式",
    "麻辣烫",
    "麻辣拌",
    "冒菜",
)


def _merchant_name_key(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(value or "").lower())


def merchant_name_matches(candidate_name: str, requested_name: str) -> bool:
    """Accept exact names and conservative category-word variations."""
    candidate_key = _merchant_name_key(candidate_name)
    requested_key = _merchant_name_key(requested_name)
    if not candidate_key or not requested_key:
        return False

    requested_core = requested_key
    candidate_core = candidate_key
    for word in _MERCHANT_CATEGORY_WORDS:
        requested_core = requested_core.replace(word, "")
        candidate_core = candidate_core.replace(word, "")
    if not requested_core:
        return candidate_key == requested_key
    if requested_key in candidate_key:
        return True
    if requested_core == requested_key or len(requested_core) < 2:
        return False
    return requested_core == candidate_core or requested_core in candidate_core


def merchant_brand_core(merchant_name: str) -> str:
    name = " ".join(str(merchant_name or "").split()).strip()
    core = name
    for word in _MERCHANT_CATEGORY_WORDS:
        core = core.replace(word, "")
    core = core.strip(" -_·（）()")
    return core if len(_merchant_name_key(core)) >= 2 else name


def build_merchant_search_queries(
    legal_name: str,
    industry: str,
    location: str,
    street: str,
) -> list[str]:
    """Build at most three local, free-search queries from official input."""
    core = merchant_brand_core(legal_name)
    suffix = "门店 地址 电话 地图"
    combinations = (
        (legal_name, location, street, suffix),
        (core, industry, location, suffix),
        (core, location, street, suffix),
    )
    queries = []
    for parts in combinations:
        query = " ".join(str(part or "").strip() for part in parts if str(part or "").strip())
        if query and query not in queries:
            queries.append(query)
    return queries[:3]


def merge_merchant_candidates(candidate_batches: list[list[dict]]) -> list[dict]:
    merged = []
    seen_urls = set()
    seen_addresses = set()
    for batch in candidate_batches or []:
        for candidate in batch or []:
            url_key = str(candidate.get("platform_url") or candidate.get("source") or "").strip().lower()
            address_key = _merchant_name_key(candidate.get("address") or "")
            if (url_key and url_key in seen_urls) or (address_key and address_key in seen_addresses):
                continue
            if url_key:
                seen_urls.add(url_key)
            if address_key:
                seen_addresses.add(address_key)
            merged.append(candidate)
            if len(merged) >= 4:
                return merged
    return merged


def _required_area_key(location: str) -> str:
    areas = re.findall(r"[^省市区县]{1,12}[省市区县]", str(location or ""))
    return _merchant_name_key(areas[-1] if areas else location)


def extract_merchant_candidates(
    results: list[dict],
    brand_name: str,
    *,
    required_location: str = "",
) -> list[dict]:
    """Extract bounded, source-backed storefront candidates from search results."""
    brand_key = re.sub(r"\s+", "", str(brand_name or "")).lower()
    candidates = []
    seen_urls = set()
    seen_addresses = set()
    for item in results or []:
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title") or "").split())
        snippet = " ".join(str(item.get("snippet") or "").split())
        url = str(item.get("url") or "").strip()
        combined_key = re.sub(r"\s+", "", f"{title}{snippet}").lower()
        if not brand_key or not merchant_name_matches(combined_key, brand_name):
            continue
        if not re.match(r"^https?://[^\s]+$", url, re.I):
            continue
        hostname = (urllib.parse.urlparse(url).hostname or "").lower()
        if any(marker in hostname for marker in ("news", "xinwen", "daily")):
            continue
        if re.search(r"(?:品牌介绍|品牌故事|招商加盟|加盟介绍|企业介绍)", title):
            continue
        address_match = re.search(
            r"(?:详细地址|地址(?:为)?)\s*[：:]\s*(.{6,120}?)(?=\s*(?:联系电话|电话|类型|地理坐标|公交指南|您可以|$))",
            snippet,
        )
        address = address_match.group(1).strip(" ，,。；;") if address_match else ""
        if not address:
            title_parts = re.split(r"\s*[|｜]\s*", title, maxsplit=1)
            if len(title_parts) == 2:
                title_address = title_parts[1].strip(" ，,。；;")
                if (
                    re.search(r"(?:省|市|区|县)", title_address)
                    and re.search(r"(?:路|街|道|号|广场|中心|商场|城|层)", title_address)
                ):
                    address = title_address
        if not address:
            continue
        address = re.split(
            r"[。；;\n]|\s+(?:具体位置|查看地图|地图导航|导航|路线|点评|评论|人均|口味|环境|服务|营业时间)\s*[:：]?",
            address,
            maxsplit=1,
        )[0].strip(" ，,。；;")
        if len(address) < 6:
            continue
        required_area = _required_area_key(required_location)
        if required_area and required_area not in _merchant_name_key(address):
            continue
        name_match = re.match(r"^(.{2,80}?)\s+(?:详细地址|地址(?:为)?)\s*[：:]", snippet)
        storefront_name = (name_match.group(1) if name_match else title).strip()
        storefront_name = re.split(
            r"(?:\s*[|｜]\s*|地址|电话|[_—]|\s+-\s+)", storefront_name, maxsplit=1
        )[0].strip()
        storefront_name = re.sub(r"^[\[【]\s*", "", storefront_name)
        storefront_name = re.sub(r"[\]】]\s*(?:详情|详细)?\s*$", "", storefront_name)
        storefront_name = re.sub(r"(?:详情|详细)\s*$", "", storefront_name).strip()
        storefront_name = re.sub(
            r"([)）])\s+[\u4e00-\u9fff]{2,}(?:省|市|区|县).*$",
            r"\1",
            storefront_name,
        ).strip()
        storefront_name = re.sub(
            r"\s*[-_—]?\s*(?:高德地图|百度地图|美团|大众点评|Amap)\s*$",
            "",
            storefront_name,
            flags=re.I,
        ).strip()
        storefront_name = re.split(
            r"\s+(?:人均|口味|环境|服务|营业时间|评分|地址|电话)\s*[:：]",
            storefront_name,
            maxsplit=1,
        )[0].strip()
        storefront_name = re.sub(
            r"\s*(?:攻略|地址电话|电话地址|门店信息|商户信息)\s*$",
            "",
            storefront_name,
        ).strip()
        storefront_name = re.sub(r"\([^)]*(?:市|区|县)[^)]*\)$", "", storefront_name).strip()
        if not merchant_name_matches(storefront_name, brand_name):
            continue
        phone_match = re.search(
            r"(?:联系电话|电话)\s*[：:]\s*((?:\+?86[- ]?)?(?:1\d{10}|0\d{2,3}[- ]?\d{7,8})(?:[-转]\d{1,6})?)",
            snippet,
        )
        phone = phone_match.group(1).strip() if phone_match else ""
        address_key = re.sub(r"[\s，,。]", "", address).lower()
        if url in seen_urls or address_key in seen_addresses:
            continue
        seen_urls.add(url)
        seen_addresses.add(address_key)
        source_storefront_name = storefront_name[:80]
        requested_key = _merchant_name_key(brand_name)
        source_key = _merchant_name_key(source_storefront_name)
        official_storefront_name = (
            source_storefront_name
            if requested_key and requested_key in source_key
            else str(brand_name or "")[:80]
        )
        candidates.append(
            {
                "storefront_name": official_storefront_name,
                "source_storefront_name": source_storefront_name,
                "address": address[:180],
                "store_phone": phone[:30],
                "platform_url": url[:500],
                "source": url[:500],
            }
        )
        if len(candidates) >= 4:
            break
    return candidates
