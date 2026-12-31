from pathlib import Path

import requests

from cps.services import provider_settings
from provider import BOOK_URL_TEMPLATE, Qidian, SEARCH_URL

FIXTURES = Path(__file__).parent / "fixtures"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_identity():
    assert Qidian.__id__ == "qidian"
    assert Qidian().__name__ == "起点中文网"
    limit_field = next(f for f in Qidian.settings_fields if f["key"] == "limit")
    assert limit_field["type"] == "number"
    assert limit_field["default"] == 10
    assert "choices" not in limit_field


def test_search_maps_results(requests_mock):
    requests_mock.get(SEARCH_URL, text=_read("search.html"))
    records = Qidian().search("诡秘之主")
    assert len(records) == 2

    first = records[0]
    assert first.id == "1010868264"
    assert first.title == "诡秘之主"
    assert first.authors == ["爱潜水的乌贼"]
    assert first.url == "https://book.qidian.com/info/1010868264/"
    assert first.source.id == "qidian"
    assert first.cover == "https://bookcover.yuewen.com/qdbimg/349573/1010868264/600"
    assert first.description == "蒸汽与机械的浪潮中，谁能触及非凡？\n历史和黑暗的迷雾里，又是谁在耳语？"
    assert first.publisher == "起点中文网"
    assert first.publishedDate == "2022-11-25"
    assert first.languages == ["zh"]
    assert first.tags == ["玄幻", "异世大陆", "完结"]
    assert first.identifiers == {"qidian": "1010868264"}

    second = records[1]
    assert second.description == "诡秘世界第二部 & 新故事。"
    assert second.publishedDate == "2024-05-01"
    assert second.tags == ["玄幻", "异世大陆", "连载"]


def test_direct_book_id_and_urls(requests_mock):
    detail_url = BOOK_URL_TEMPLATE.format(book_id="1010868264")
    requests_mock.get(detail_url, text=_read("book_detail.html"))

    for query in (
        "1010868264",
        "https://book.qidian.com/info/1010868264/",
        "https://m.qidian.com/book/1010868264/",
    ):
        records = Qidian().search(query)
        assert len(records) == 1
        rec = records[0]
        assert rec.id == "1010868264"
        assert rec.publishedDate == "2018-04-01"
        assert rec.tags == ["玄幻", "异世大陆", "轻小说", "克苏鲁", "蒸汽朋克", "完结"]
        assert "这是一段“愚者”的传说。" in rec.description


def test_settings_limit_and_cover_size(requests_mock):
    requests_mock.get(SEARCH_URL, text=_read("search.html"))
    provider_settings.set_values("qidian", {"limit": 1, "cover_size": "300"})
    try:
        records = Qidian().search("诡秘之主")
        assert len(records) == 1
        assert records[0].cover == "https://bookcover.yuewen.com/qdbimg/349573/1010868264/300"

        provider_settings.set_values("qidian", {"limit": 1.0})
        assert len(Qidian().search("诡秘之主")) == 1

        provider_settings.set_values("qidian", {"limit": 0})
        assert Qidian()._get_limit() == 1
        assert len(Qidian().search("诡秘之主")) == 1

        provider_settings.set_values("qidian", {"limit": -3})
        assert Qidian()._get_limit() == 1

        provider_settings.set_values("qidian", {"limit": 99})
        assert Qidian()._get_limit() == 20
        assert len(Qidian().search("诡秘之主")) == 2

        provider_settings.set_values("qidian", {"limit": True})
        assert Qidian()._get_limit() == 10
    finally:
        provider_settings.set_values("qidian", {})


def test_fetch_details_enrichment_and_partial_failure(requests_mock):
    requests_mock.get(SEARCH_URL, text=_read("search.html"))
    requests_mock.get(BOOK_URL_TEMPLATE.format(book_id="1010868264"), text=_read("book_detail.html"))
    requests_mock.get(BOOK_URL_TEMPLATE.format(book_id="1036370336"), status_code=500)

    provider_settings.set_values("qidian", {"fetch_details": True})
    try:
        records = Qidian().search("诡秘之主")
        assert len(records) == 2
        assert records[0].publishedDate == "2018-04-01"
        assert "克苏鲁" in records[0].tags
        assert records[1].id == "1036370336"
        assert records[1].title == "宿命之环"
    finally:
        provider_settings.set_values("qidian", {})


def test_empty_inactive_antibot_and_network_error(requests_mock):
    provider = Qidian()
    provider.set_status(False)
    assert provider.search("诡秘之主") == []
    provider.set_status(True)
    assert provider.search("   ") == []

    requests_mock.get(SEARCH_URL, text=_read("empty.html"))
    assert provider.search("不存在的书") == []

    requests_mock.get(SEARCH_URL, status_code=202, text=_read("antibot_202.html"))
    assert provider.search("诡秘之主") == []

    requests_mock.get(SEARCH_URL, exc=requests.ConnectionError("boom"))
    assert provider.search("诡秘之主") == []


def test_test_connection(requests_mock):
    requests_mock.get(SEARCH_URL, text=_read("search.html"))
    ok, msg = Qidian().test_connection()
    assert ok is True
    assert "2" in msg

    requests_mock.get(SEARCH_URL, status_code=202, text=_read("antibot_202.html"))
    ok, msg = Qidian().test_connection()
    assert ok is False
    assert "202" in msg

    requests_mock.get(SEARCH_URL, text=_read("empty.html"))
    ok, msg = Qidian().test_connection()
    assert ok is False

    requests_mock.get(SEARCH_URL, exc=requests.Timeout("timed out"))
    ok, msg = Qidian().test_connection()
    assert ok is False
