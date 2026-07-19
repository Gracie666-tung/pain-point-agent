"""共用工具：統一的抓取結果格式、禮貌性 HTTP 請求（真實 UA + 延遲）。"""
import re
import time
import requests

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[一-鿿]")


def _tokens(text):
    return set(t.lower() for t in _TOKEN_RE.findall(text or ""))


def is_relevant_title(query, title):
    """判斷 App 名稱是否真的跟查詢的產品名有關，避免商店的模糊搜尋回傳完全不相關的
    結果（例如查「Owala」水壺，App Store 模糊比對回傳「Amazon Shopping」）。
    規則：至少要有一個共同詞（英數詞或中文單字）；若只有單一中文字重疊，則要求
    重疊涵蓋查詢詞彙的一半以上，避免「國」「泰」這種太籠統的字就通過。
    """
    q_tokens, t_tokens = _tokens(query), _tokens(title)
    shared = q_tokens & t_tokens
    if not shared:
        return False
    if any(len(t) >= 2 for t in shared):
        return True
    return len(shared) / max(1, len(q_tokens)) >= 0.5

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


class SourceResult:
    """單一資料源的抓取結果：items 是收集到的內容，status 說明成功/略過原因。"""

    def __init__(self, source, status="ok", items=None, note=""):
        self.source = source
        self.status = status  # "ok" | "skipped: <原因>" | "error: <原因>"
        self.items = items or []
        self.note = note

    def to_dict(self):
        return {
            "source": self.source,
            "status": self.status,
            "note": self.note,
            "item_count": len(self.items),
            "items": self.items,
        }


def make_item(source, title, text, url, date=None):
    return {
        "source": source,
        "title": title.strip() if title else "",
        "text": text.strip() if text else "",
        "url": url or "",
        "date": date or "",
    }


def polite_get(url, config, **kwargs):
    """帶真實瀏覽器 UA、timeout 的 GET，呼叫前先 sleep 避免過於頻繁。"""
    headers = kwargs.pop("headers", {})
    headers.setdefault("User-Agent", config.get("user_agent", DEFAULT_UA))
    timeout = config.get("request_timeout_seconds", 15)
    delay = config.get("request_delay_seconds", 1.0)
    time.sleep(delay)
    return requests.get(url, headers=headers, timeout=timeout, **kwargs)
