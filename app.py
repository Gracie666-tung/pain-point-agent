#!/usr/bin/env python3
"""輿情痛點分析 - 本機網頁介面。

用法：
    python3 app.py

啟動後會印出網址（預設 http://127.0.0.1:8787/），並自動開啟瀏覽器。
只用 Python 標準函式庫（http.server）+ 專案既有的 src/analyze.py，沒有新增依賴。
"""
import glob
import json
import os
import re
import sys
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ROOT, "src")
sys.path.insert(0, SRC_DIR)

import analyze  # noqa: E402

PORT = int(os.environ.get("PAIN_POINT_PORT", "8787"))
ALL_SOURCES = ["ptt", "dcard", "reddit", "appstore", "googleplay"]


def source_summary(results):
    return [
        {"source": r.source, "status": r.status, "count": len(r.items), "note": r.note}
        for r in results
    ]


def flatten_items(results):
    out = []
    for r in results:
        out.extend(r.items)
    return out


SUPPLEMENT_DATE_RE = re.compile(r"_(\d{8})_supplement\.json$")


def find_supplement(product):
    """尋找 Claude Code 間接蒐集（WebSearch/WebFetch）產出的補充語料檔
    reports/<slug>_<YYYYMMDD>_supplement.json。若有多份，取檔名日期最新的一份。
    找不到、或檔案損毀時回傳 None（不視為錯誤，網頁照常運作）。
    """
    slug = analyze.slugify(product)
    pattern = os.path.join(analyze.REPORTS_DIR, f"{slug}_*_supplement.json")
    matches = glob.glob(pattern)
    if not matches:
        return None
    matches.sort(key=lambda p: SUPPLEMENT_DATE_RE.search(os.path.basename(p)).group(1)
                 if SUPPLEMENT_DATE_RE.search(os.path.basename(p)) else "")
    latest = matches[-1]
    try:
        with open(latest, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[web] 補充語料檔讀取失敗（{latest}）：{e}")
        return None

    items = data.get("items", []) or []
    counts = {}
    for item in items:
        prefix = (item.get("source") or "").split("（")[0].strip() or "其他"
        counts[prefix] = counts.get(prefix, 0) + 1

    return {
        "collected_by": data.get("collected_by", ""),
        "counts": counts,
        "items": items,
        "file": os.path.basename(latest),
    }


def format_supplement_corpus(supplement):
    """把補充語料整理成可附加在分析 prompt 最後的文字區塊。"""
    if not supplement:
        return ""
    items = supplement.get("items", [])
    lines = []
    for item in items:
        lines.append(
            f"- 來源：{item.get('source', '')} | 日期：{item.get('date', '')} | 連結：{item.get('url', '')}\n"
            f"  標題：{item.get('title', '')}\n"
            f"  內容：{item.get('text', '')}"
        )
    body = "\n".join(lines) if lines else "（無補充語料）"
    return (
        "\n---\n"
        "## 補充語料（Claude Code 間接蒐集，Threads 原句已查證、Dcard 為搜尋轉述）\n"
        f"蒐集方式：{supplement.get('collected_by', '')}\n"
        f"共 {len(items)} 筆：\n\n"
        f"{body}\n"
    )


def run_analyze(payload):
    """核心邏輯：蒐集主產品 + 各競品資料，嘗試 LLM 分析，回傳可序列化成 JSON 的 dict。"""
    product = (payload.get("product") or "").strip()
    if not product:
        raise ValueError("請輸入產品名稱")

    competitors_raw = (payload.get("competitors") or "").strip()
    competitor_names = [c.strip() for c in competitors_raw.split(",") if c.strip()] if competitors_raw else []
    # 最多 5 個競品，避免單次請求時間過長
    competitor_names = competitor_names[:5]

    try:
        limit = int(payload.get("limit") or 30)
    except (TypeError, ValueError):
        limit = 30
    limit = max(5, min(limit, 100))

    config = analyze.load_config()
    slug = analyze.slugify(product)
    today = date.today().strftime("%Y%m%d")

    print(f"[web] 開始蒐集「{product}」（每源上限 {limit} 筆）...", flush=True)
    results = analyze.collect(product, ALL_SOURCES, limit, config)

    competitors = []
    for cname in competitor_names:
        print(f"[web] 開始蒐集競品「{cname}」...", flush=True)
        c_results = analyze.collect(cname, ALL_SOURCES, limit, config)
        competitors.append({"name": cname, "results": c_results})

    # 主產品若有 Claude Code（WebSearch/WebFetch）間接蒐集的補充語料（Threads/Dcard 等），
    # 併入分析 prompt。僅套用在主產品，不套用在競品。
    supplement = find_supplement(product)
    supplement_out = None
    if supplement:
        print(f"[web] 找到補充語料檔：{supplement['file']}（{len(supplement['items'])} 筆）", flush=True)
        supplement_out = {
            "collected_by": supplement["collected_by"],
            "counts": supplement["counts"],
            "items": supplement["items"],
        }
    extra_section = format_supplement_corpus(supplement)

    ok, report_text = analyze.try_llm_analysis(
        product, results, slug, today, config, competitors=competitors, extra_section=extra_section
    )
    if ok:
        mode = "llm"
        prompt_text = None
    else:
        analyze.write_no_llm_outputs(
            product, results, slug, today, competitors=competitors, extra_section=extra_section
        )
        mode = "prompt"
        prompt_text = analyze.build_prompt(product, results, competitors=competitors, extra_section=extra_section)

    response = {
        "mode": mode,
        "product": product,
        "collected_at": today,
        "sources": source_summary(results),
        "total_items": sum(len(r.items) for r in results),
        "supplement": supplement_out,
        "competitors": [
            {
                "name": c["name"],
                "sources": source_summary(c["results"]),
                "total_items": sum(len(r.items) for r in c["results"]),
            }
            for c in competitors
        ],
        "report_markdown": report_text,
        "prompt": prompt_text,
        "items": flatten_items(results) if mode == "prompt" else None,
        "competitor_items": (
            [{"name": c["name"], "items": flatten_items(c["results"])} for c in competitors]
            if mode == "prompt" else None
        ),
    }
    return response


INDEX_HTML = """<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>輿情痛點分析</title>
<style>
:root {
  --bg: #f7f8fa;
  --fg: #16181d;
  --muted: #6b7280;
  --border: #e3e5e9;
  --card-bg: #ffffff;
  --accent: #2563eb;
  --accent-fg: #ffffff;
  --chip-bg: #f0f1f4;
  --chip-fg: #374151;
  --chip-active-bg: #2563eb;
  --chip-active-fg: #ffffff;
  --ok: #16a34a;
  --warn: #b45309;
  --code-bg: #f0f1f4;
  --shadow: none;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0b0d12;
    --fg: #e6e8ec;
    --muted: #9aa1ac;
    --border: #262a33;
    --card-bg: #12151c;
    --accent: #3b82f6;
    --accent-fg: #ffffff;
    --chip-bg: #1a1e28;
    --chip-fg: #cbd2dc;
    --chip-active-bg: #3b82f6;
    --chip-active-fg: #ffffff;
    --ok: #4ade80;
    --warn: #fbbf24;
    --code-bg: #1a1e28;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 32px 20px 80px;
  background: var(--bg);
  color: var(--fg);
  font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Helvetica Neue", "Segoe UI", Arial, sans-serif;
  line-height: 1.6;
}
.wrap { max-width: 880px; margin: 0 auto; }
header h1 { font-size: 22px; font-weight: 700; margin: 0 0 6px; }
header p.subtitle { color: var(--muted); font-size: 14px; margin: 0 0 28px; }

.search-row { display: flex; gap: 10px; }
.search-row input[type=text] {
  flex: 1;
  font-size: 16px;
  padding: 13px 18px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--card-bg);
  color: var(--fg);
}
.search-row input[type=text]:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
button.primary {
  background: var(--accent);
  color: var(--accent-fg);
  border: none;
  border-radius: 12px;
  padding: 0 24px;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}
button.primary:disabled { opacity: .55; cursor: not-allowed; }

.chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 22px; }
.chip {
  border: 1px solid var(--border);
  background: var(--chip-bg);
  color: var(--chip-fg);
  border-radius: 999px;
  padding: 6px 16px;
  font-size: 13px;
  cursor: pointer;
}
.chip.active { background: var(--chip-active-bg); color: var(--chip-active-fg); border-color: transparent; }

.options-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 8px;
}
.field { display: flex; flex-direction: column; gap: 4px; }
.field label { font-size: 12px; color: var(--muted); }
.field input[type=text] {
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--card-bg);
  color: var(--fg);
  font-size: 14px;
  min-width: 260px;
}
.field select {
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--card-bg);
  color: var(--fg);
  font-size: 14px;
}

#status-note { color: var(--muted); font-size: 13px; margin: 10px 0 0; min-height: 18px; }
#error-note { color: #dc2626; font-size: 13px; margin: 10px 0 0; min-height: 18px; }

#results { display: none; margin-top: 34px; }
.result-heading h2 { font-size: 20px; margin: 0 0 2px; }
.result-heading .meta { color: var(--muted); font-size: 13px; margin-bottom: 16px; }

.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}
.stat-card {
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 14px 16px;
  background: var(--card-bg);
}
.stat-card .label { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .03em; }
.stat-card .num { font-size: 26px; font-weight: 700; margin: 4px 0 2px; }
.stat-card .status-line { font-size: 12px; color: var(--muted); }
.stat-card .status-line.ok { color: var(--ok); }
.stat-card .status-line.warn { color: var(--warn); }
.stat-card .status-line.muted { color: var(--muted); }

.competitor-block { margin-top: 22px; }
.competitor-block h3 { font-size: 15px; margin: 0 0 10px; color: var(--muted); font-weight: 600; }

.card {
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 24px 28px;
  background: var(--card-bg);
  margin-top: 20px;
}
.card h4 { margin-top: 0; font-size: 14px; color: var(--muted); font-weight: 600; }

.report-md h1, .report-md h2, .report-md h3 { margin-top: 1.4em; }
.report-md h1:first-child, .report-md h2:first-child { margin-top: 0; }
.report-md table { border-collapse: collapse; width: 100%; margin: 12px 0; font-size: 14px; }
.report-md th, .report-md td { border: 1px solid var(--border); padding: 8px 10px; text-align: left; }
.report-md blockquote {
  margin: 12px 0;
  padding: 8px 16px;
  border-left: 3px solid var(--accent);
  color: var(--muted);
  background: var(--code-bg);
  border-radius: 0 8px 8px 0;
}
.report-md ul, .report-md ol { padding-left: 22px; }
.report-md code { background: var(--code-bg); padding: 1px 6px; border-radius: 6px; font-size: .92em; }

.copy-btn {
  background: var(--accent);
  color: var(--accent-fg);
  border: none;
  border-radius: 10px;
  padding: 10px 18px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  margin: 6px 0 14px;
}
.copy-hint { font-size: 13px; color: var(--muted); margin-bottom: 16px; }

.voice-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.voice-table th, .voice-table td { border-bottom: 1px solid var(--border); padding: 8px 6px; text-align: left; vertical-align: top; }
.voice-table th { color: var(--muted); font-weight: 600; font-size: 12px; }
.voice-table td.src { white-space: nowrap; color: var(--muted); }
.voice-table td.rate { white-space: nowrap; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>輿情痛點分析｜產品用戶痛點與競品洞察</h1>
    <p class="subtitle">輸入產品名稱，自動蒐集 PTT / Google Play / App Store 用戶回饋，解析痛點與競品定位</p>
  </header>

  <form id="analyze-form">
    <div class="search-row">
      <input type="text" id="product" placeholder="輸入產品名稱（如 國泰CUBE卡、Owala）" autocomplete="off" />
      <button type="submit" class="primary" id="submit-btn">查詢</button>
    </div>

    <div class="chips" id="chips">
      <button type="button" class="chip active" data-name="國泰CUBE卡">國泰CUBE卡</button>
      <button type="button" class="chip" data-name="Owala">Owala</button>
      <button type="button" class="chip" data-name="Line Bank">Line Bank</button>
      <button type="button" class="chip" data-name="街口支付">街口支付</button>
    </div>

    <div class="options-row">
      <div class="field">
        <label for="competitors">競品（選填，逗號分隔）</label>
        <input type="text" id="competitors" placeholder="例如：台新豐商卡, 玉山Pi卡" autocomplete="off" />
      </div>
      <div class="field">
        <label for="limit">每源筆數</label>
        <select id="limit">
          <option value="10">10</option>
          <option value="30" selected>30</option>
          <option value="50">50</option>
        </select>
      </div>
    </div>

    <div id="status-note"></div>
    <div id="error-note"></div>
  </form>

  <div id="results"></div>
</div>

<script>
function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, function (c) {
    return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
  });
}

// ---- 極簡 Markdown -> HTML 轉換（標題／粗體／清單／表格／引言／行內 code） ----
function inlineMd(s) {
  s = escapeHtml(s);
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\\*\\*([^*]+)\\*\\*/g, "<strong>$1</strong>");
  return s;
}

function mdToHtml(md) {
  var lines = (md || "").replace(/\\r\\n/g, "\\n").split("\\n");
  var html = [];
  var i = 0;
  var listBuf = null; // { tag: 'ul'|'ol', items: [] }

  function flushList() {
    if (listBuf) {
      html.push("<" + listBuf.tag + ">" + listBuf.items.map(function (it) {
        return "<li>" + inlineMd(it) + "</li>";
      }).join("") + "</" + listBuf.tag + ">");
      listBuf = null;
    }
  }

  while (i < lines.length) {
    var line = lines[i];

    if (/^\\s*$/.test(line)) { flushList(); i++; continue; }

    var h = line.match(/^(#{1,6})\\s+(.*)$/);
    if (h) { flushList(); html.push("<h" + h[1].length + ">" + inlineMd(h[2]) + "</h" + h[1].length + ">"); i++; continue; }

    if (/^\\s*\\|.*\\|\\s*$/.test(line) && lines[i + 1] && /^\\s*\\|?[\\s:|-]+\\|?\\s*$/.test(lines[i + 1])) {
      flushList();
      var header = line.trim().replace(/^\\||\\|$/g, "").split("|").map(function (c) { return c.trim(); });
      var rows = [];
      i += 2;
      while (i < lines.length && /^\\s*\\|.*\\|\\s*$/.test(lines[i])) {
        rows.push(lines[i].trim().replace(/^\\||\\|$/g, "").split("|").map(function (c) { return c.trim(); }));
        i++;
      }
      var t = "<table><thead><tr>" + header.map(function (c) { return "<th>" + inlineMd(c) + "</th>"; }).join("") + "</tr></thead><tbody>";
      rows.forEach(function (r) { t += "<tr>" + r.map(function (c) { return "<td>" + inlineMd(c) + "</td>"; }).join("") + "</tr>"; });
      t += "</tbody></table>";
      html.push(t);
      continue;
    }

    var bq = line.match(/^>\\s?(.*)$/);
    if (bq) { flushList(); html.push("<blockquote>" + inlineMd(bq[1]) + "</blockquote>"); i++; continue; }

    var ol = line.match(/^\\s*\\d+\\.\\s+(.*)$/);
    if (ol) {
      if (!listBuf || listBuf.tag !== "ol") { flushList(); listBuf = { tag: "ol", items: [] }; }
      listBuf.items.push(ol[1]); i++; continue;
    }
    var ul = line.match(/^\\s*[-*]\\s+(.*)$/);
    if (ul) {
      if (!listBuf || listBuf.tag !== "ul") { flushList(); listBuf = { tag: "ul", items: [] }; }
      listBuf.items.push(ul[1]); i++; continue;
    }

    flushList();
    html.push("<p>" + inlineMd(line) + "</p>");
    i++;
  }
  flushList();
  return html.join("\\n");
}

// ---- UI 邏輯 ----
var chipsEl = document.getElementById("chips");
chipsEl.addEventListener("click", function (e) {
  var btn = e.target.closest(".chip");
  if (!btn) return;
  Array.prototype.forEach.call(chipsEl.querySelectorAll(".chip"), function (c) { c.classList.remove("active"); });
  btn.classList.add("active");
  document.getElementById("product").value = btn.dataset.name;
});

function statusClass(status) {
  return status === "ok" ? "ok" : "warn";
}

function renderStatCards(sources) {
  var order = ["PTT", "Dcard", "Reddit", "AppStore", "GooglePlay"];
  var bySource = {};
  sources.forEach(function (s) { bySource[s.source] = s; });
  var html = '<div class="stat-grid">';
  order.forEach(function (name) {
    var s = bySource[name];
    if (!s) return;
    var cls = statusClass(s.status);
    var statusText = s.status === "ok" ? "正常" : s.status;
    html += '<div class="stat-card">'
      + '<div class="label">' + name + '</div>'
      + '<div class="num">' + s.count + '</div>'
      + '<div class="status-line ' + cls + '">' + escapeHtml(statusText) + '</div>'
      + '</div>';
  });
  html += '</div>';
  return html;
}

function statCard(label, count, statusText, cls) {
  return '<div class="stat-card">'
    + '<div class="label">' + label + '</div>'
    + '<div class="num">' + count + '</div>'
    + '<div class="status-line ' + cls + '">' + escapeHtml(statusText) + '</div>'
    + '</div>';
}

// 主產品專用：PTT / THREADS / DCARD / Reddit / AppStore / GooglePlay 六張卡。
// THREADS 一律顯示（本工具無法直連，需 Claude Code 補充語料）；
// DCARD 若有補充語料則顯示補充後的筆數與來源，否則回退顯示直接爬取的略過原因。
function renderMainStatCards(sources, supplement) {
  var bySource = {};
  sources.forEach(function (s) { bySource[s.source] = s; });
  var cards = [];

  var ptt = bySource['PTT'];
  if (ptt) cards.push(statCard('PTT', ptt.count, ptt.status === 'ok' ? '正常' : ptt.status, statusClass(ptt.status)));

  if (supplement) {
    var threadsCount = (supplement.counts && supplement.counts['Threads']) || 0;
    cards.push(statCard('THREADS', threadsCount, '由 Claude Code 補充', 'ok'));
  } else {
    cards.push(statCard('THREADS', 0, '需 Claude Code 補充（工具無法直連）', 'muted'));
  }

  if (supplement) {
    var dcardCount = (supplement.counts && supplement.counts['Dcard']) || 0;
    cards.push(statCard('DCARD', dcardCount, '由 Claude Code 補充', 'ok'));
  } else {
    var dcard = bySource['Dcard'];
    if (dcard) cards.push(statCard('DCARD', dcard.count, dcard.status === 'ok' ? '正常' : dcard.status, statusClass(dcard.status)));
  }

  ['Reddit', 'AppStore', 'GooglePlay'].forEach(function (name) {
    var s = bySource[name];
    if (!s) return;
    cards.push(statCard(name, s.count, s.status === 'ok' ? '正常' : s.status, statusClass(s.status)));
  });

  return '<div class="stat-grid">' + cards.join('') + '</div>';
}

function renderVoiceTable(items) {
  if (!items || !items.length) return '<p class="copy-hint">（本次未蒐集到任何語料）</p>';
  var rows = items.map(function (it) {
    var m = (it.text || "").match(/^\\[(\\d+)星\\]\\s*/);
    var rate = m ? m[1] + " 星" : "-";
    var text = m ? it.text.slice(m[0].length) : it.text;
    return '<tr><td class="src">' + escapeHtml(it.source) + '</td>'
      + '<td class="rate">' + rate + '</td>'
      + '<td>' + escapeHtml(text) + '</td></tr>';
  }).join("");
  return '<div style="overflow-x:auto"><table class="voice-table"><thead><tr><th>來源</th><th>星等</th><th>內容</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
}

function render(data) {
  var el = document.getElementById("results");
  var html = '';

  html += '<div class="result-heading"><h2>' + escapeHtml(data.product) + '</h2>'
    + '<div class="meta">蒐集時間：' + escapeHtml(data.collected_at) + '　｜　主產品共 ' + data.total_items + ' 筆語料</div></div>';

  html += renderMainStatCards(data.sources, data.supplement);

  (data.competitors || []).forEach(function (c) {
    html += '<div class="competitor-block"><h3>競品：' + escapeHtml(c.name) + '（共 ' + c.total_items + ' 筆）</h3>'
      + renderStatCards(c.sources) + '</div>';
  });

  if (data.mode === "llm") {
    html += '<div class="card"><h4>分析報告（Claude 產出）</h4><div class="report-md">' + mdToHtml(data.report_markdown) + '</div></div>';
  } else {
    html += '<div class="card">'
      + '<h4>本機未偵測到可用的 ANTHROPIC_API_KEY，改為產出分析 Prompt</h4>'
      + '<button class="copy-btn" id="copy-prompt-btn">複製分析 Prompt</button>'
      + '<div class="copy-hint">貼到 Claude 或 Claude Code 即可生成報告。以下為本次蒐集到的原聲清單，供先行瀏覽：</div>'
      + '<h4>主產品：' + escapeHtml(data.product) + '</h4>'
      + renderVoiceTable(data.items)
      + (data.supplement
          ? '<h4 style="margin-top:22px">補充語料（' + escapeHtml(data.supplement.collected_by) + '）</h4>' + renderVoiceTable(data.supplement.items)
          : '')
      + (data.competitor_items || []).map(function (c) {
          return '<h4 style="margin-top:22px">競品：' + escapeHtml(c.name) + '</h4>' + renderVoiceTable(c.items);
        }).join('')
      + '</div>';
  }

  el.innerHTML = html;
  el.style.display = "block";

  if (data.mode === "prompt") {
    document.getElementById("copy-prompt-btn").addEventListener("click", function () {
      navigator.clipboard.writeText(data.prompt).then(function () {
        var btn = document.getElementById("copy-prompt-btn");
        var orig = btn.textContent;
        btn.textContent = "已複製！";
        setTimeout(function () { btn.textContent = orig; }, 1500);
      });
    });
  }
}

document.getElementById("analyze-form").addEventListener("submit", function (e) {
  e.preventDefault();
  var product = document.getElementById("product").value.trim();
  var errorNote = document.getElementById("error-note");
  var statusNote = document.getElementById("status-note");
  errorNote.textContent = "";
  if (!product) {
    errorNote.textContent = "請輸入產品名稱";
    return;
  }
  var competitors = document.getElementById("competitors").value.trim();
  var limit = document.getElementById("limit").value;
  var btn = document.getElementById("submit-btn");
  btn.disabled = true;
  statusNote.textContent = "蒐集中…約需 1-3 分鐘（來源較多時更久）";

  fetch("/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product: product, competitors: competitors, limit: limit }),
  })
    .then(function (res) {
      return res.json().then(function (data) { return { ok: res.ok, data: data }; });
    })
    .then(function (r) {
      btn.disabled = false;
      statusNote.textContent = "";
      if (!r.ok) {
        errorNote.textContent = r.data.error || "發生未知錯誤";
        return;
      }
      render(r.data);
    })
    .catch(function (err) {
      btn.disabled = false;
      statusNote.textContent = "";
      errorNote.textContent = "連線錯誤：" + err;
    });
});
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body_bytes, content_type="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body_bytes)))
        self.end_headers()
        self.wfile.write(body_bytes)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if self.path != "/analyze":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._send(400, json.dumps({"error": "無效的請求內容"}, ensure_ascii=False).encode("utf-8"))
            return
        try:
            result = run_analyze(payload)
            self._send(200, json.dumps(result, ensure_ascii=False).encode("utf-8"))
        except ValueError as e:
            self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            self._send(500, json.dumps({"error": f"伺服器錯誤：{e}"}, ensure_ascii=False).encode("utf-8"))

    def log_message(self, fmt, *args):
        sys.stderr.write("[http] " + (fmt % args) + "\n")


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"輿情痛點分析網頁已啟動：{url}")
    print("按 Ctrl+C 結束。")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n伺服器已停止。")


if __name__ == "__main__":
    main()
