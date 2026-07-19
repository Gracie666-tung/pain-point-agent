"""PTT 看板搜尋：逐板呼叫 /bbs/<board>/search?q=<query>，解析文章列表（含 over18 cookie）。
不用 bs4，用正則擷取每篇 <div class="r-ent"> 區塊的標題／連結／日期即可，PTT 列表頁結構穩定。
"""
import re
from .common import SourceResult, make_item, polite_get

BASE = "https://www.ptt.cc"
# r-ent 區塊內部有巢狀 <div>，無法用正則做到平衡配對，改用「切到下一個 r-ent
# 開始處」的方式取區塊範圍，比對「</div></div>」平衡結尾更穩定。
ENTRY_SPLIT_RE = re.compile(r'<div class="r-ent">')
TITLE_RE = re.compile(r'<div class="title">\s*(?:<a href="([^"]+)">([^<]+)</a>)?', re.S)
DATE_RE = re.compile(r'<div class="date">\s*([^<]+)</div>')


def fetch(query, config, limit=50):
    boards = config.get("ptt_boards", ["CreditCard", "Bank_Service", "MobileComm", "Lifeismoney", "e-shopping"])
    items = []
    errors = []
    cookies = {"over18": "1"}
    for board in boards:
        if len(items) >= limit:
            break
        url = f"{BASE}/bbs/{board}/search"
        try:
            resp = polite_get(url, config, params={"q": query}, cookies=cookies)
        except Exception as e:
            errors.append(f"{board}: {e}")
            continue
        if resp.status_code != 200:
            errors.append(f"{board}: HTTP {resp.status_code}")
            continue
        for block in ENTRY_SPLIT_RE.split(resp.text)[1:]:
            tm = TITLE_RE.search(block)
            if not tm or not tm.group(1):
                continue  # 已刪除文章沒有連結，略過
            href, title = tm.group(1), tm.group(2)
            dm = DATE_RE.search(block)
            date = dm.group(1).strip() if dm else ""
            items.append(make_item(
                source=f"PTT/{board}",
                title=title,
                text=title,  # 搜尋結果頁只有標題，正文需另外抓文章頁；先以標題作為語料
                url=BASE + href,
                date=date,
            ))
            if len(items) >= limit:
                break

    if items:
        status = "ok"
        note = f"已搜尋看板：{', '.join(boards)}"
        if errors:
            note += f"；部分看板失敗：{'; '.join(errors)}"
    elif errors:
        status = f"skipped: 全部看板請求失敗（{'; '.join(errors)}）"
        note = ""
    else:
        status = "ok"
        note = "所有看板均無符合結果"
    return SourceResult("PTT", status=status, items=items[:limit], note=note)
