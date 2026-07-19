"""Google Play：用 google-play-scraper 套件（純 Python，非官方但公開資料）搜尋對應 App，
再抓評論。找不到對應 App 或套件本身失敗時一律優雅 skip。
"""
import re
from urllib.parse import quote

from .common import SourceResult, make_item, is_relevant_title, polite_get


def _resolve_app_id_from_web(query, config):
    """從 Play 商店搜尋頁 HTML 解析第一個 package id（置頂結果 appId 缺失時的備援）。"""
    try:
        resp = polite_get(
            f"https://play.google.com/store/search?q={quote(query)}&c=apps&hl=zh-TW&gl=tw",
            config,
        )
        if resp.status_code != 200:
            return None
        m = re.search(r"/store/apps/details\?id=([a-zA-Z0-9._]+)", resp.text)
        return m.group(1) if m else None
    except Exception:
        return None


def fetch(query, config, limit=50):
    try:
        from google_play_scraper import search, reviews, Sort
    except Exception as e:
        return SourceResult("GooglePlay", status=f"skipped: google-play-scraper 套件無法載入（{e}）")

    try:
        candidates = search(query, lang="zh_TW", country="tw")
    except Exception as e:
        return SourceResult("GooglePlay", status=f"skipped: 搜尋失敗（{e}）")

    if not candidates:
        return SourceResult("GooglePlay", status="skipped: 找不到對應 App（可能是實體商品，非 App 產品）")

    # google-play-scraper 的「置頂結果」卡片有時抓不到 appId（已知套件行為），先濾掉；
    # 再用共同詞過濾掉搜尋模糊比對出的不相關 App（例如查「Owala」水壺可能比對到
    # 拼字類似但完全無關的「Walaa」叫車 App）。
    relevant = [c for c in candidates if c.get("appId") and is_relevant_title(query, c.get("title", ""))]

    # 置頂卡片 appId 為 None 但標題最相關時（例如查 Line Bank 時的「LINE Bank Taiwan」），
    # 改抓 Play 搜尋頁 HTML 解析出 package id，避免退而選到次相關 App（如企業版 Biz）。
    top = candidates[0]
    if not top.get("appId") and is_relevant_title(query, top.get("title", "")):
        resolved = _resolve_app_id_from_web(query, config)
        if resolved:
            relevant = [{"appId": resolved, "title": top.get("title", query)}]

    if not relevant:
        return SourceResult("GooglePlay", status="skipped: 找不到對應 App（可能是實體商品，非 App 產品）")
    app = relevant[0]
    app_id = app.get("appId")
    app_title = app.get("title", "")

    try:
        result, _ = reviews(app_id, lang="zh_TW", country="tw", sort=Sort.NEWEST, count=limit)
    except Exception as e:
        return SourceResult("GooglePlay", status=f"skipped: 找到 App（{app_title}）但抓取評論失敗（{e}）")

    items = []
    for r in result[:limit]:
        content = r.get("content", "") or ""
        score = r.get("score", "")
        date = r.get("at")
        items.append(make_item(
            source=f"GooglePlay/{app_title}",
            title=content[:30],
            text=f"[{score}星] {content}" if score else content,
            url=f"https://play.google.com/store/apps/details?id={app_id}",
            date=str(date) if date else "",
        ))

    if not items:
        return SourceResult("GooglePlay", status="ok", items=[],
                             note=f"找到 App：{app_title}（{app_id}），但目前無評論")

    return SourceResult("GooglePlay", status="ok", items=items,
                         note=f"找到 App：{app_title}（{app_id}）")
