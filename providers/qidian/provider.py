# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Qidian (起点中文网) metadata provider for Calibre-Web-Automated."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import html
import json
import re
from typing import Dict, List, Optional, Tuple

import requests

from cps import logger
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata

log = logger.create()

SEARCH_URL = "https://m.qidian.com/search"
BOOK_URL_TEMPLATE = "https://m.qidian.com/book/{book_id}/"
PC_BOOK_URL_TEMPLATE = "https://book.qidian.com/info/{book_id}/"
COVER_URL_TEMPLATE = "https://bookcover.yuewen.com/qdbimg/349573/{book_id}/{size}"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

REQUEST_TIMEOUT = (5, 20)
DIRECT_ID_RE = re.compile(r"^\s*(\d{5,12})\s*$")
BOOK_URL_RE = re.compile(r"(?:book|www|m)\.qidian\.com/(?:info|book)/(\d+)")
SSR_SCRIPT_RE = re.compile(
    r'<script[^>]*id=["\']vite-plugin-ssr_pageContext["\'][^>]*>(.*?)</script>',
    re.S,
)
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
TAG_RE = re.compile(r"<[^>]+>")
DATE_RE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})")
MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
TRAILING_SIZE_RE = re.compile(r"/\d+$")
TZ_CN = timezone(timedelta(hours=8))


class Qidian(Metadata):
    __name__ = "起点中文网"
    __id__ = "qidian"
    settings_help = (
        "默认仅请求一次移动端搜索页，速度最快且不易触发风控。"
        "支持直接输入起点书号或书籍链接直查详情页。"
    )
    settings_link = "https://www.qidian.com"
    settings_fields = [
        {
            "key": "limit",
            "label": "每次搜索返回条数",
            "type": "number",
            "default": 10,
            "placeholder": "1-20",
            "help": "可自定义填写 1 到 20 之间的整数（超出范围会自动限制在 1–20）。",
        },
        {
            "key": "cover_size",
            "label": "封面清晰度",
            "type": "choice",
            "choices": [
                ["600", "高清 (600px)"],
                ["300", "中等 (300px)"],
                ["180", "缩略图 (180px)"],
                ["0", "原图"],
            ],
            "default": "600",
        },
        {
            "key": "fetch_details",
            "label": "拉取详情页补充标签与简介",
            "type": "bool",
            "default": False,
            "help": "开启后会并发请求命中书籍的详情页以补充更完整的标签、简介与上架日期，但会增加请求次数。",
        },
    ]

    def _source(self) -> MetaSourceInfo:
        return MetaSourceInfo(
            id=self.__id__,
            description=self.__name__,
            link="https://www.qidian.com",
        )

    def _get_limit(self) -> int:
        raw = self.setting("limit")
        if isinstance(raw, bool) or raw is None:
            return 10
        try:
            value = int(float(raw))
        except (TypeError, ValueError):
            value = 10
        return max(1, min(20, value))

    def _get_cover_size(self) -> str:
        raw = self.setting("cover_size")
        size = str(raw).strip() if raw is not None else "600"
        return size if size in {"0", "180", "300", "600"} else "600"

    def _get_fetch_details(self) -> bool:
        raw = self.setting("fetch_details")
        if isinstance(raw, str):
            return raw.strip().lower() in {"1", "true", "yes", "on"}
        return bool(raw)

    @staticmethod
    def _extract_book_id(query: str) -> Optional[str]:
        if m := DIRECT_ID_RE.match(query):
            return m.group(1)
        if m := BOOK_URL_RE.search(query):
            return m.group(1)
        return None

    @staticmethod
    def _extract_page_data(page_html: str) -> Optional[Dict]:
        m = SSR_SCRIPT_RE.search(page_html)
        if not m:
            return None
        try:
            payload = json.loads(m.group(1))
        except (TypeError, ValueError) as exc:
            log.warning("Failed to parse Qidian SSR pageContext JSON: %s", exc)
            return None
        page_data = (
            payload.get("pageContext", {})
            .get("pageProps", {})
            .get("pageData")
        )
        return page_data if isinstance(page_data, dict) else None

    @staticmethod
    def _clean_description(raw: Optional[str]) -> str:
        if not raw:
            return ""
        text = BR_RE.sub("\n", str(raw))
        text = TAG_RE.sub("", text)
        text = html.unescape(text)
        lines = [line.replace("\u3000", "").strip() for line in text.splitlines()]
        cleaned = "\n".join(line for line in lines if line)
        return MULTI_NEWLINE_RE.sub("\n\n", cleaned).strip()

    @staticmethod
    def _normalize_date(raw) -> Optional[str]:
        if raw in (None, ""):
            return None
        if isinstance(raw, (int, float)):
            ts = float(raw)
            if ts > 1e11:
                ts /= 1000.0
            if ts <= 0:
                return None
            try:
                return datetime.fromtimestamp(ts, tz=TZ_CN).strftime("%Y-%m-%d")
            except (OverflowError, OSError, ValueError):
                return None
        text = str(raw).strip()
        if not text:
            return None
        if m := DATE_RE.search(text):
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1900 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31:
                return f"{year:04d}-{month:02d}-{day:02d}"
        if text.isdigit():
            return Qidian._normalize_date(int(text))
        return None

    @staticmethod
    def _normalize_status(raw: Optional[str]) -> str:
        if not raw:
            return ""
        text = str(raw).strip()
        if "完" in text:
            return "完结"
        if "连载" in text:
            return "连载"
        return text

    @staticmethod
    def _dedupe_tags(items: List[str]) -> List[str]:
        seen = set()
        result = []
        for item in items:
            if not item:
                continue
            tag = str(item).strip()
            if tag and tag not in seen:
                seen.add(tag)
                result.append(tag)
        return result

    def _build_cover(self, book_id: str, img_url: Optional[str], generic_cover: str) -> str:
        cover_size = self._get_cover_size()
        if book_id:
            return COVER_URL_TEMPLATE.format(book_id=book_id, size=cover_size)
        if img_url:
            url = str(img_url).strip()
            if url.startswith("//"):
                url = f"https:{url}"
            if TRAILING_SIZE_RE.search(url):
                url = TRAILING_SIZE_RE.sub(f"/{cover_size}", url)
            return url
        return generic_cover

    def _map_record(self, info: Dict, generic_cover: str, is_detail: bool = False) -> Optional[MetaRecord]:
        bid_raw = info.get("bookId") if is_detail else info.get("bid")
        if bid_raw in (None, ""):
            bid_raw = info.get("bid") if is_detail else info.get("bookId")
        book_id = str(bid_raw).strip() if bid_raw not in (None, "") else ""

        title = str(info.get("bookName") or info.get("bName") or "").strip()
        if not book_id or not title:
            return None

        author = str(info.get("authorName") or info.get("bAuth") or "").strip()
        authors = [author] if author else []

        raw_tags: List[str] = []
        main_cat = info.get("chanName") or info.get("cat")
        sub_cat = info.get("subCateName")
        if main_cat:
            raw_tags.append(str(main_cat))
        if sub_cat:
            raw_tags.append(str(sub_cat))

        book_tag = info.get("bookTag")
        if isinstance(book_tag, dict) and book_tag.get("tagName"):
            raw_tags.append(str(book_tag["tagName"]))

        book_labels = info.get("bookLabels")
        if isinstance(book_labels, list):
            for label in book_labels:
                if isinstance(label, dict):
                    name = label.get("tag") or label.get("name") or label.get("tagName")
                    if name:
                        raw_tags.append(str(name))
                elif isinstance(label, str) and label.strip():
                    raw_tags.append(label.strip())

        status = self._normalize_status(info.get("actionStatus") or info.get("state"))
        if status:
            raw_tags.append(status)

        if is_detail:
            published_date = self._normalize_date(info.get("joinTime")) or self._normalize_date(info.get("updTime"))
        else:
            published_date = self._normalize_date(info.get("lastUpdateTime")) or self._normalize_date(info.get("updateTime"))

        return MetaRecord(
            id=book_id,
            title=title,
            authors=authors,
            url=PC_BOOK_URL_TEMPLATE.format(book_id=book_id),
            source=self._source(),
            cover=self._build_cover(book_id, info.get("imgUrl"), generic_cover),
            description=self._clean_description(info.get("desc")),
            publisher="起点中文网",
            publishedDate=published_date,
            languages=["zh"],
            tags=self._dedupe_tags(raw_tags),
            identifiers={"qidian": book_id},
        )

    def _fetch_detail_record(self, book_id: str, generic_cover: str) -> Optional[MetaRecord]:
        url = BOOK_URL_TEMPLATE.format(book_id=book_id)
        try:
            response = requests.get(url, headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT)
            if response.status_code == 202:
                log.warning("Qidian detail page blocked by anti-bot (HTTP 202) for %s", book_id)
                return None
            response.raise_for_status()
        except Exception as exc:
            log.warning("Qidian detail request failed for %s: %s", book_id, exc)
            return None

        page_data = self._extract_page_data(response.text)
        if not page_data:
            log.warning("Qidian detail page missing SSR state for %s", book_id)
            return None

        book_info = page_data.get("bookInfo")
        if not isinstance(book_info, dict):
            return None
        return self._map_record(book_info, generic_cover, is_detail=True)

    def search(
        self,
        query: str,
        generic_cover: str = "",
        locale: str = "en",
    ) -> List[MetaRecord]:
        if not self.active or not query or not query.strip():
            return []

        cleaned_query = query.strip()
        if book_id := self._extract_book_id(cleaned_query):
            detail = self._fetch_detail_record(book_id, generic_cover)
            return [detail] if detail else []

        limit = self._get_limit()
        try:
            response = requests.get(
                SEARCH_URL,
                params={"kw": cleaned_query},
                headers=DEFAULT_HEADERS,
                timeout=REQUEST_TIMEOUT,
            )
            if response.status_code == 202:
                log.warning("Qidian search blocked by anti-bot (HTTP 202)")
                return []
            response.raise_for_status()
        except Exception as exc:
            log.warning("Qidian search request failed: %s", exc)
            return []

        page_data = self._extract_page_data(response.text)
        if not page_data:
            log.warning("Qidian search page missing SSR state")
            return []

        raw_records = (
            page_data.get("bookInfo", {}).get("records")
            if isinstance(page_data.get("bookInfo"), dict)
            else None
        )
        if not isinstance(raw_records, list) or not raw_records:
            return []

        records: List[MetaRecord] = []
        for item in raw_records[:limit]:
            if not isinstance(item, dict):
                continue
            record = self._map_record(item, generic_cover, is_detail=False)
            if record:
                records.append(record)

        if not records or not self._get_fetch_details():
            return records

        enriched: List[MetaRecord] = list(records)
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="qidian") as executor:
            futures = {
                executor.submit(self._fetch_detail_record, rec.id, generic_cover): idx
                for idx, rec in enumerate(records)
            }
            for future, idx in futures.items():
                try:
                    detail = future.result()
                except Exception as exc:
                    log.warning("Qidian detail enrichment error for %s: %s", records[idx].id, exc)
                    continue
                if detail:
                    enriched[idx] = detail

        return enriched

    def test_connection(self) -> Tuple[bool, str]:
        try:
            response = requests.get(
                SEARCH_URL,
                params={"kw": "诡秘之主"},
                headers=DEFAULT_HEADERS,
                timeout=REQUEST_TIMEOUT,
            )
            if response.status_code == 202:
                return False, "起点返回 HTTP 202 反爬校验，请稍后重试或检查网络出口 IP。"
            response.raise_for_status()
        except Exception as exc:
            return False, f"请求起点失败：{exc}"

        page_data = self._extract_page_data(response.text)
        if not page_data:
            return False, "起点搜索页未返回预期的 SSR 数据（可能触发反爬或页面改版）。"

        raw_records = (
            page_data.get("bookInfo", {}).get("records")
            if isinstance(page_data.get("bookInfo"), dict)
            else None
        )
        if not raw_records:
            return False, "起点搜索返回空结果，请检查网络或页面结构是否变更。"

        return True, f"连接正常，成功检索到 {len(raw_records)} 条结果。"
