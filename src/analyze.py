#!/usr/bin/env python3
"""輿情用戶痛點分析 CLI。
用法：python src/analyze.py "產品名" [--sources ptt,dcard,reddit,appstore,googleplay] [--limit N] [--no-llm]
"""
import argparse
import json
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sources import ptt, dcard, reddit, appstore, googleplay  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config.json")
REPORTS_DIR = os.path.join(ROOT, "reports")

SOURCE_MODULES = {
    "ptt": ptt,
    "dcard": dcard,
    "reddit": reddit,
    "appstore": appstore,
    "googleplay": googleplay,
}


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def slugify(name):
    slug = re.sub(r"[^\w一-鿿-]+", "_", name.strip())
    return slug.strip("_") or "product"


def collect(query, sources, limit, config):
    results = []
    for name in sources:
        mod = SOURCE_MODULES.get(name)
        if mod is None:
            print(f"[{name}] 未知資料源，略過")
            continue
        print(f"[{name}] 搜尋中...", flush=True)
        try:
            result = mod.fetch(query, config, limit=limit)
        except Exception as e:
            from sources.common import SourceResult
            result = SourceResult(name, status=f"error: 未預期例外（{e}）")
        results.append(result)
        note = f"（{result.note}）" if result.note else ""
        print(f"[{result.source}] status={result.status} 筆數={len(result.items)} {note}")
    return results


def build_prompt(query, results):
    corpus_lines = []
    for r in results:
        if r.status != "ok" or not r.items:
            continue
        for item in r.items:
            corpus_lines.append(
                f"- 來源：{item['source']} | 日期：{item.get('date', '')} | 連結：{item['url']}\n"
                f"  標題：{item['title']}\n"
                f"  內容：{item['text']}"
            )
    corpus_text = "\n".join(corpus_lines) if corpus_lines else "（本次未蒐集到任何語料）"

    skipped_notes = []
    for r in results:
        if r.status != "ok":
            skipped_notes.append(f"- {r.source}：{r.status}")
    skipped_text = "\n".join(skipped_notes) if skipped_notes else "（無）"

    prompt = f"""你是一位資深產品經理，請針對「{query}」這項產品，根據以下使用者真實回饋語料，
做一份繁體中文（zh-TW）的痛點分析報告，格式為 Markdown，需包含以下四個部分：

## 1. 痛點聚類排名
將語料中的抱怨/痛點歸納成幾個群集，依「估計提及頻率」由高到低排序。每個群集附上：
- 痛點名稱與一句話描述
- 估計提及頻率（用語料中出現的比例或次數估計，誠實標註這是粗估）
- 2-3 條代表性原句引用，並附上來源（例如 PTT/CreditCard、AppStore/國泰世華）

## 2. 需求定義（User Stories）
針對每個主要痛點，寫一條 user story：「作為 [使用者角色]，我想要 [需求]，以便 [效益]」。

## 3. Now / Next / Later 產品路線圖建議
依優先順序把改善建議分成 Now（立即可做）、Next（短期規劃）、Later（長期規劃）三欄，每項建議簡述理由。

## 4. 資料侷限說明
誠實說明本次分析的資料侷限，例如：哪些資料源被官方防護機制擋下而未能取得資料、樣本數是否足夠、
資料是否僅涵蓋特定平台的使用者、時間範圍限制等。以下是實際的資料源狀態，請據此撰寫：
{skipped_text}

---
以下是蒐集到的原始語料（共 {len(corpus_lines)} 筆）：

{corpus_text}
"""
    return prompt


def write_no_llm_outputs(query, results, slug, today):
    os.makedirs(REPORTS_DIR, exist_ok=True)
    corpus_path = os.path.join(REPORTS_DIR, f"{slug}_{today}_corpus.json")
    prompt_path = os.path.join(REPORTS_DIR, f"{slug}_{today}_prompt.md")

    corpus_data = {
        "query": query,
        "collected_at": today,
        "sources": [r.to_dict() for r in results],
    }
    with open(corpus_path, "w", encoding="utf-8") as f:
        json.dump(corpus_data, f, ensure_ascii=False, indent=2)

    prompt_text = build_prompt(query, results)
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(prompt_text)

    print("\n未使用 Claude API 分析（見下方原因）。已產出：")
    print(f"  - 語料檔：{corpus_path}")
    print(f"  - 分析提示詞檔（可直接餵給 Claude）：{prompt_path}")
    print("\n如需完整分析報告，有兩個選項：")
    print("  (a) 設定環境變數 ANTHROPIC_API_KEY 後重新執行（不加 --no-llm）")
    print("  (b) 把上述 prompt.md 內容直接貼給 Claude Code 分析")
    return corpus_path, prompt_path


def try_llm_analysis(query, results, slug, today, config):
    try:
        import anthropic
    except Exception:
        print("[llm] 找不到 anthropic 套件，改用 --no-llm 模式")
        return False

    try:
        client = anthropic.Anthropic()
        # 用極小請求測試憑證是否可用
        client.messages.create(
            model=config.get("claude_model", "claude-opus-4-8"),
            max_tokens=1,
            messages=[{"role": "user", "content": "hi"}],
        )
    except anthropic.AuthenticationError:
        print("[llm] 未偵測到可用的 ANTHROPIC_API_KEY，改用 --no-llm 模式")
        return False
    except Exception as e:
        print(f"[llm] 憑證檢查失敗（{e}），改用 --no-llm 模式")
        return False

    prompt = build_prompt(query, results)
    print("[llm] 呼叫 Claude API 進行分析...")
    try:
        with client.messages.stream(
            model=config.get("claude_model", "claude-opus-4-8"),
            max_tokens=16000,
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            for _ in stream.text_stream:
                pass
            final = stream.get_final_message()
        report_text = "".join(
            block.text for block in final.content if block.type == "text"
        )
    except Exception as e:
        print(f"[llm] 分析過程發生錯誤（{e}），改用 --no-llm 模式")
        return False

    os.makedirs(REPORTS_DIR, exist_ok=True)
    report_path = os.path.join(REPORTS_DIR, f"{slug}_{today}.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(f"# {query} 使用者痛點分析報告\n\n")
        f.write(report_text)
    print(f"[llm] 分析完成，報告已寫入：{report_path}")
    return True


def main():
    parser = argparse.ArgumentParser(description="輿情用戶痛點分析 CLI")
    parser.add_argument("product", help="產品名稱，例如「國泰CUBE」或「Owala」")
    parser.add_argument("--sources", default="ptt,dcard,reddit,appstore,googleplay",
                         help="逗號分隔的資料源清單，預設全部")
    parser.add_argument("--limit", type=int, default=50, help="每個資料源最多蒐集筆數")
    parser.add_argument("--no-llm", action="store_true", help="只蒐集資料，不呼叫 Claude 分析")
    args = parser.parse_args()

    config = load_config()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    slug = slugify(args.product)
    today = date.today().strftime("%Y%m%d")

    print(f"開始蒐集「{args.product}」的使用者回饋（資料源：{', '.join(sources)}，"
          f"每源上限 {args.limit} 筆）\n")
    results = collect(args.product, sources, args.limit, config)

    total = sum(len(r.items) for r in results)
    print(f"\n共蒐集到 {total} 筆語料。")

    if args.no_llm:
        write_no_llm_outputs(args.product, results, slug, today)
        return

    ok = try_llm_analysis(args.product, results, slug, today, config)
    if not ok:
        write_no_llm_outputs(args.product, results, slug, today)


if __name__ == "__main__":
    main()
