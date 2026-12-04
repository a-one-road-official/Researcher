"""手順3：海外SaaSの顧客と同じ型の、日本の会社リスト（平塚市・横須賀市・静岡県・栃木県）。

依頼（2026-12-04 本人の自律実行の指示）：
- 手順2で出た「課題の業界・業態」を型にまとめ、その型に当てはまる日本の業界の会社を4地域で集める。
- 1社ずつ：会社名／公式URL／メールアドレス／業種／地域／どの海外SaaSの顧客と同じ型か。
- キーワード一致だけでタグを付けない → 公式サイト本文で「業種の語」と「地域の語」の両方を確かめた会社だけ「確認済み」、
  片方だけなら「要確認」と理由を残す。メールは公式サイト本文・mailto・会社概要/お問い合わせページから拾い、
  見つからなければ「確認できず（見たページ数）」。

流れ（無料の検索とHTTPだけ。AI・有料APIなし）
  A. 検索：型×業種×地域の検索語（Yahoo! JAPAN＋ddgs）。ポータル・求人・まとめサイトは除き、会社の公式らしいURLだけ候補にする。
  B. 確認：候補ごとにトップページ＋会社概要/お問い合わせ（同じホストのリンク）を最大3ページ読み、業種語・地域語・メール・社名を取る。
出力：out/jp_map_list/candidates.csv（A）、companies.csv（B、依頼の列＋確認状態・理由・根拠の検索語）、stats.md（型×地域の件数）。
時間切れでも途中から再開する（CSVのキャッシュ）。
"""
from __future__ import annotations

import csv
import re
import sys
import time
from collections import Counter
from urllib.parse import urlparse

from researcher.targets import ROOT

OUT = ROOT / "out" / "jp_map_list"
CAND = OUT / "candidates.csv"
COMP = OUT / "companies.csv"
STATS = OUT / "stats.md"

# 地域：検索に使う語と、本文で地域を確かめる語
REGIONS = {
    "平塚市": {"search": ["平塚市"], "check": ["平塚"]},
    "横須賀市": {"search": ["横須賀市"], "check": ["横須賀"]},
    "静岡県": {"search": ["静岡市", "浜松市", "沼津市", "富士市", "磐田市", "藤枝市", "富士宮市", "焼津市"],
               "check": ["静岡", "浜松", "沼津", "富士", "磐田", "藤枝", "焼津", "掛川", "三島", "島田", "袋井"]},
    "栃木県": {"search": ["宇都宮市", "小山市", "栃木市", "足利市", "佐野市", "那須塩原市", "鹿沼市", "真岡市"],
               "check": ["栃木", "宇都宮", "小山", "足利", "佐野", "那須", "鹿沼", "真岡", "大田原", "日光"]},
}

# 型（手順3_写像シートと対応）：業種ごとに検索語・本文で確かめる語・同じ型の海外SaaS
TYPES = [
    {"type": "T1 電話1本が売上になり、最初に出た会社が仕事を取る（現場作業中・時間外の取りこぼし）",
     "saas": "Retell AI／Avoca／Sameday AI／Broccoli AI",
     "trades": {
         "水道・給排水設備工事": {"q": ["水道工事 会社", "水漏れ 修理 業者", "給排水設備工事"], "check": ["水道", "給排水", "水漏れ", "配管"]},
         "空調設備工事": {"q": ["エアコン工事 会社", "空調設備工事"], "check": ["空調", "エアコン"]},
         "電気工事": {"q": ["電気工事 会社"], "check": ["電気工事"]},
         "住宅リフォーム": {"q": ["リフォーム会社 地元", "外壁塗装 会社", "屋根修理 会社"], "check": ["リフォーム", "外壁", "屋根", "塗装"]},
         "自動車整備・鈑金": {"q": ["自動車整備工場", "鈑金塗装 工場", "車検 整備工場"], "check": ["整備", "車検", "鈑金", "板金"]},
         "害虫・害獣駆除": {"q": ["害虫駆除 会社", "シロアリ駆除 業者"], "check": ["駆除", "シロアリ"]},
     }},
    {"type": "T6 対面で喜ばれても口コミが残らない（訪問・設置サービスの多拠点）",
     "saas": "Cheers",
     "trades": {
         "訪問設置・修理（家電・住設）": {"q": ["給湯器 交換 会社", "住宅設備 設置 会社"], "check": ["給湯器", "住宅設備", "設置"]},
     }},
]

PORTAL_HOSTS = [
    "yahoo.co.jp", "google.", "goo.ne.jp", "itp.ne.jp", "ekiten.jp", "curama.jp", "zehitomo.com", "minkabu", "homepro.jp",
    "suumo.jp", "lifull", "homes.co.jp", "rehome-navi", "reform-guide", "nuri-kae", "gaiheki", "mitsumori", "meetsmore",
    "goobike", "goo-net.com", "carsensor.net", "carview", "minkara", "seibii", "kurashi", "indeed", "townwork", "baitoru",
    "mynavi", "rikunabi", "doda", "en-japan", "hellowork", "kyujinbox", "stanby", "wantedly", "jmty.jp", "facebook.com",
    "instagram.com", "x.com", "twitter.com", "youtube.com", "tiktok.com", "line.me", "amazon.", "rakuten.", "wikipedia.org",
    "baseconnect", "houjin", "biz-maps", "bizmap", "jpnumber", "yelp.", "tabelog", "hotpepper", "navitime", "mapion",
    "lg.jp", "go.jp", "note.com", "ameblo.jp", "hatena", "fc2.com", "livedoor", "nikkei", "kanaloco", "at-s.com",
    "shimotsuke.co.jp", "pref.", "city.", "chamber", "cci.or.jp", "biglobe", "ocn.ne.jp", "prtimes.jp", "news.",
    "sumai-surfin", "ienakama", "tanomu", "pro-search", "suido-110", "suidou", "kanko", "jalan", "rentio",
]

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BAD_EMAIL = re.compile(r"(example|sentry|wixpress|\.png|\.jpg|\.gif|domain|yourname|xxx)", re.I)
ORG = re.compile(r"((?:株式会社|有限会社|合同会社)[^\s　|｜\-–—:：、。（(]{1,20}|[^\s　|｜\-–—:：、。（(]{1,20}(?:株式会社|有限会社|合同会社|工業|設備|電設|工務店|自動車|モータース))")

CAND_COLS = ["型", "業種", "地域", "検索の市", "検索語", "タイトル", "URL", "ホスト"]
COMP_COLS = ["会社名", "公式URL", "メールアドレス", "業種", "地域", "どの海外SaaSの顧客と同じ型か", "型",
             "確認状態", "理由", "本文で見つけた業種語", "本文で見つけた地域語", "見たページ数", "根拠の検索語"]


def _host(u: str) -> str:
    try:
        return urlparse(u).netloc.lower()
    except ValueError:
        return ""


def _is_portal(u: str) -> bool:
    h = _host(u)
    return (not h) or any(p in h for p in PORTAL_HOSTS)


def _read(path, cols):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write(path, cols, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})


def queries():
    for t in TYPES:
        for trade, spec in t["trades"].items():
            for region, rs in REGIONS.items():
                for city in rs["search"]:
                    for q in spec["q"]:
                        yield t, trade, region, city, f"{city} {q}"


def stage_a(deadline: float) -> None:
    from researcher.search import search
    rows = _read(CAND, CAND_COLS)
    done_q = {r["検索語"] for r in rows}
    seen = {(r["ホスト"], r["業種"], r["地域"]) for r in rows}
    for t, trade, region, city, q in queries():
        if time.monotonic() > deadline:
            break
        if q in done_q:
            continue
        got = 0
        for r in search(q, 10):
            u = r.get("url", "")
            if _is_portal(u):
                continue
            h = _host(u)
            if (h, trade, region) in seen:
                continue
            seen.add((h, trade, region))
            rows.append({"型": t["type"], "業種": trade, "地域": region, "検索の市": city, "検索語": q,
                         "タイトル": r.get("title", ""), "URL": f"{urlparse(u).scheme}://{h}/", "ホスト": h})
            got += 1
        # 結果0件の検索語も済みにする（印の行）
        if not got:
            rows.append({"検索語": q, "ホスト": "", "業種": trade, "地域": region, "型": t["type"]})
        _write(CAND, CAND_COLS, rows)


def _pages(url: str):
    from researcher.fetch import fetch
    first = fetch(url)
    pages = [first]
    links = first.get("links") or []
    host = _host(first.get("final_url") or url)
    extra = []
    for text, u in links:
        if _host(u) != host:
            continue
        if re.search(r"会社概要|会社案内|企業情報|お問い?合わせ|アクセス|about|company|contact|profile|gaiyou|inquiry", (text or "") + " " + u, re.I):
            if u not in extra and u.rstrip("/") != url.rstrip("/"):
                extra.append(u)
    for u in extra[:2]:
        pages.append(fetch(u))
    return pages


def _org_name(title: str, texts: list[str]) -> str:
    for s in [title] + texts:
        m = ORG.search(s or "")
        if m:
            return m.group(1).strip()
    return ""


def stage_b(deadline: float) -> None:
    trades = {trade: (t, spec) for t in TYPES for trade, spec in t["trades"].items()}
    cands = [r for r in _read(CAND, CAND_COLS) if r.get("ホスト")]
    comp = _read(COMP, COMP_COLS)
    done = {(r["公式URL"], r["業種"], r["地域"]) for r in comp}
    for c in cands:
        if time.monotonic() > deadline:
            break
        key = (c["URL"], c["業種"], c["地域"])
        if key in done:
            continue
        t, spec = trades[c["業種"]]
        pages = _pages(c["URL"])
        texts = [p.get("text", "") or "" for p in pages]
        body = "\n".join(texts)
        mails = []
        for p in pages:
            for _, u in p.get("links") or []:
                if u.lower().startswith("mailto:"):
                    mails.append(u[7:].split("?")[0])
        mails += EMAIL.findall(body)
        mails = [m for m in dict.fromkeys(mails) if not BAD_EMAIL.search(m)]
        tw = [w for w in spec["check"] if w in body]
        rw = [w for w in REGIONS[c["地域"]]["check"] if w in body]
        ok_pages = sum(1 for p in pages if p.get("status") == "ok")
        if not ok_pages:
            state, why = "要確認", "公式サイトを読めなかった（" + ",".join(p.get("status", "") for p in pages) + "）"
        elif tw and rw:
            state, why = "確認済み", "公式サイト本文に業種語と地域語の両方あり"
        elif tw:
            state, why = "要確認", "業種語はあるが地域語が本文に無い（別地域の会社の疑い）"
        elif rw:
            state, why = "要確認", "地域語はあるが業種語が本文に無い（業種違いの疑い）"
        else:
            state, why = "要確認", "業種語・地域語とも本文に無い"
        comp.append({"会社名": _org_name(pages[0].get("title", "") or c.get("タイトル", ""), texts) or c.get("タイトル", ""),
                     "公式URL": c["URL"],
                     "メールアドレス": "／".join(mails[:3]) if mails else f"確認できず（見たページ数{len(pages)}：トップ・会社概要・問い合わせ）",
                     "業種": c["業種"], "地域": c["地域"], "どの海外SaaSの顧客と同じ型か": t["saas"], "型": t["type"],
                     "確認状態": state, "理由": why, "本文で見つけた業種語": "・".join(tw), "本文で見つけた地域語": "・".join(rw),
                     "見たページ数": str(len(pages)), "根拠の検索語": c["検索語"]})
        done.add(key)
        if len(comp) % 10 == 0:
            _write(COMP, COMP_COLS, comp)
    _write(COMP, COMP_COLS, comp)
    cnt = Counter((r["型"][:2], r["業種"], r["地域"], r["確認状態"]) for r in comp)
    lines = ["# jp_map_list 件数（型×業種×地域×確認状態）", "", "| 型 | 業種 | 地域 | 確認状態 | 件数 |", "|---|---|---|---|---|"]
    for k, v in sorted(cnt.items()):
        lines.append(f"| {' | '.join(k)} | {v} |")
    STATS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def is_done() -> bool:
    qs = {q for *_, q in queries()}
    done_q = {r["検索語"] for r in _read(CAND, CAND_COLS)}
    if not qs <= done_q:
        return False
    cands = {(r["URL"], r["業種"], r["地域"]) for r in _read(CAND, CAND_COLS) if r.get("ホスト")}
    comp = {(r["公式URL"], r["業種"], r["地域"]) for r in _read(COMP, COMP_COLS)}
    return cands <= comp


def main(deadline_s: float = 3 * 3600) -> int:
    end = time.monotonic() + deadline_s
    stage_a(time.monotonic() + deadline_s * 0.45)
    stage_b(end)
    print("done" if is_done() else "partial", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 3 * 3600))
