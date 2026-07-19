"""App Store：先用 iTunes Search API 判斷產品是否有對應 App，有的話再用 RSS 評論端點抓評論。
若查無對應 App（例如實體商品），視為正常情況直接 skip，不算錯誤。
"""
from .common import SourceResult, make_item, polite_get, is_relevant_title

SEARCH_URL = "https://itunes.apple.com/search"
RSS_URL_TMPL = "https://itunes.apple.com/tw/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json"


def _find_app(query, config):
    resp = polite_get(SEARCH_URL, config, params={
        "term": query, "country": "tw", "entity": "software", "limit": 5,
    })
    resp.raise_for_status()
    data = resp.json()
    results = data.get("results", [])
    # iTunes Search API 是模糊比對，查無真正對應 App 時仍可能回傳完全不相關的結果
    # （例如查「Owala」水壺會回傳「Amazon Shopping」）。用共同詞過濾掉不相關結果。
    relevant = [r for r in results if is_relevant_title(query, r.get("trackName", ""))]
    if not relevant:
        return None
    return relevant[0]


def fetch(query, config, limit=50):
    try:
        app = _find_app(query, config)
    except Exception as e:
        return SourceResult("AppStore", status=f"skipped: 查詢 iTunes Search API 失敗（{e}）")

    if not app:
        return SourceResult("AppStore", status="skipped: 找不到對應 App（可能是實體商品，非 App 產品）")

    app_id = app.get("trackId")
    app_name = app.get("trackName", "")
    items = []
    page = 1
    try:
        while len(items) < limit and page <= 10:
            url = RSS_URL_TMPL.format(page=page, app_id=app_id)
            resp = polite_get(url, config)
            if resp.status_code != 200:
                break
            data = resp.json()
            entries = data.get("feed", {}).get("entry", [])
            if not entries:
                break
            for e in entries:
                title = e.get("title", {}).get("label", "")
                content = e.get("content", {}).get("label", "")
                rating = e.get("im:rating", {}).get("label", "")
                author = e.get("author", {}).get("name", {}).get("label", "")
                updated = e.get("updated", {}).get("label", "")
                link = e.get("link", {}).get("attributes", {}).get("href", "")
                text = f"[{rating}星] {content}" if rating else content
                items.append(make_item(
                    source=f"AppStore/{app_name}",
                    title=title,
                    text=text,
                    url=link,
                    date=updated,
                ))
                if len(items) >= limit:
                    break
            page += 1
    except Exception as e:
        if items:
            return SourceResult("AppStore", status="ok", items=items[:limit],
                                 note=f"找到 App：{app_name}（id={app_id}）；抓取中途發生錯誤已略過：{e}")
        return SourceResult("AppStore", status=f"skipped: 找到 App（{app_name}）但抓取評論失敗（{e}）")

    if not items:
        return SourceResult("AppStore", status="ok", items=[],
                             note=f"找到 App：{app_name}（id={app_id}），但目前台灣區無評論")

    return SourceResult("AppStore", status="ok", items=items[:limit],
                         note=f"找到 App：{app_name}（id={app_id}）")
