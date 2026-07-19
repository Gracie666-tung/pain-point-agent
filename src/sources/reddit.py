"""Reddit 公開搜尋 JSON 端點：/search.json?q=<query>。實測雲端主機 IP 常被 403，
擋下時同樣老實回報 skipped，不嘗試繞過。
"""
from .common import SourceResult, make_item, polite_get

URL = "https://www.reddit.com/search.json"


def fetch(query, config, limit=50):
    try:
        resp = polite_get(
            URL, config,
            params={"q": query, "limit": min(limit, 50)},
            headers={"Accept": "application/json"},
        )
    except Exception as e:
        return SourceResult("Reddit", status=f"skipped: 連線失敗（{e}）")

    if resp.status_code == 403:
        return SourceResult("Reddit", status="skipped: 被 Reddit 擋下（HTTP 403，可能是雲端主機 IP 被封鎖），未使用任何規避手段")
    if resp.status_code != 200:
        return SourceResult("Reddit", status=f"skipped: HTTP {resp.status_code}")

    try:
        data = resp.json()
    except Exception:
        return SourceResult("Reddit", status="skipped: 回應非 JSON")

    items = []
    for child in data.get("data", {}).get("children", [])[:limit]:
        d = child.get("data", {})
        items.append(make_item(
            source=f"Reddit/r/{d.get('subreddit', '')}",
            title=d.get("title", ""),
            text=d.get("selftext", "") or d.get("title", ""),
            url="https://www.reddit.com" + d.get("permalink", ""),
            date=str(d.get("created_utc", "")),
        ))
    return SourceResult("Reddit", status="ok", items=items)
