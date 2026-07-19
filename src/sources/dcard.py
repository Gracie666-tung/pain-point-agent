"""Dcard 公開搜尋 API：實測常被 Cloudflare 擋下（403），依規範不做任何規避手段，
擋下時老實回報 status = "skipped: <原因>"，不視為程式錯誤。
"""
from .common import SourceResult, make_item, polite_get

URL = "https://www.dcard.tw/service/api/v2/search/posts"


def fetch(query, config, limit=50):
    try:
        resp = polite_get(URL, config, params={"query": query, "limit": min(limit, 30)})
    except Exception as e:
        return SourceResult("Dcard", status=f"skipped: 連線失敗（{e}）")

    if resp.status_code == 403:
        return SourceResult("Dcard", status="skipped: 被 Cloudflare 擋下（HTTP 403），未使用任何規避手段")
    if resp.status_code != 200:
        return SourceResult("Dcard", status=f"skipped: HTTP {resp.status_code}")

    try:
        data = resp.json()
    except Exception:
        return SourceResult("Dcard", status="skipped: 回應非 JSON（可能是 Cloudflare 攔截頁）")

    items = []
    for post in data[:limit] if isinstance(data, list) else []:
        items.append(make_item(
            source="Dcard",
            title=post.get("title", ""),
            text=post.get("excerpt", "") or post.get("title", ""),
            url=f"https://www.dcard.tw/f/{post.get('forumAlias', '')}/p/{post.get('id', '')}",
            date=post.get("createdAt", ""),
        ))
    return SourceResult("Dcard", status="ok", items=items)
