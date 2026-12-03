"""日本の町工場の「自社ブランド」を洗い出す名簿づくり（依頼 2026-12-03）。

条件の正本：docs/tamra_craft_makers-spec-2026-12-03.md
やり方（AIなし・無料の複数検索エンジンと本文の機械的な抜き出しだけ）
  A. 検索語（加工法×製品名／自社ブランド系の語／PR TIMES／クラファン／ふるさと納税／オープンファクトリー／
     自治体の認定／Global Kitchen Japan など海外に売っている店の取扱メーカー／JETRO）で検索し、結果の題名・抜粋・本文から
     組織名・所在地（7地域）・自社ブランドの言い方・税込価格を抜く。キーワード一致だけでは確定しない（候補にするだけ）。
  B. summarize：組織名で束ね candidates.csv に並べ、inputs/tamra_craft_makers.csv に書く
     （第2段 topics/tamra_craft_makers.yaml が1社ずつ公式サイト・PDF・外部で三重確認）。
  C. export：第2段の結果（companies/*.json）と候補の証拠から、依頼書の12列で out/tamra_craft_makers/makers.csv を作る。
     「記載なし」は三重確認が済んだものだけ。迷う会社は外さず「要確認」＋理由を書く。
同名の別会社（社名だけで判定しない）・作る会社と売る会社が別・表記ゆれ（製作所/制作所）は aliases と照合列で扱う。
時間切れでも途中から再開する（done_queries.txt / done_urls.txt）。手動実行のみ。
使い方：python -m researcher.build_tamra_craft_makers [check|summarize|export|accept]
合格条件：種の社名・製品名を入力に入れず（検索語にも入れず）素で回して、accept が評価用2件とも PASS を出すこと。
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
import unicodedata

from researcher.targets import ROOT, slug

OUT = ROOT / "out" / "tamra_craft_makers"
EV_DIR = OUT / "evidence"
SHARD = int(os.environ.get("TC_SHARD", "0"))
SHARDS = int(os.environ.get("TC_SHARDS", "1"))
EVID = EV_DIR / f"{SHARD}.csv"
DONEQ = EV_DIR / f"done_queries_{SHARD}.txt"
DONEU = EV_DIR / f"done_urls_{SHARD}.txt"
INPUT = ROOT / "inputs" / "tamra_craft_makers.csv"
CANDS = OUT / "candidates.csv"
MAKERS = OUT / "makers.csv"
EV_FIELDS = ["org", "region", "own_brand", "price", "quote", "url", "query"]

# 対象の7地域（所在地の判定語）
REGIONS = {
    "神奈川県": ["神奈川県", "横浜市", "川崎市", "相模原市", "横須賀市", "藤沢市", "平塚市", "厚木市", "小田原市", "大和市"],
    "東京都大田区": ["大田区", "東京都大田"],
    "栃木県": ["栃木県", "宇都宮市", "足利市", "小山市", "佐野市", "栃木市", "鹿沼市", "日光市"],
    "静岡県": ["静岡県", "静岡市", "浜松市", "富士市", "沼津市", "磐田市", "掛川市", "島田市"],
    "京都府": ["京都府", "京都市", "宇治市", "亀岡市", "福知山市", "舞鶴市"],
    "三重県": ["三重県", "津市", "四日市市", "鈴鹿市", "伊勢市", "桑名市", "松阪市", "伊賀市"],
    "広島県": ["広島県", "広島市", "福山市", "呉市", "東広島市", "尾道市", "熊野町"],
}
BRAND_CUES = ["自社ブランド", "自社製品", "オリジナルブランド", "ファクトリーブランド", "産地ブランド", "ライフスタイルブランド",
              "脱下請け", "下請けから", "OEM脱却", "ブランドを立ち上げ", "ブランドを設立", "新ブランド", "直販", "自社EC", "オンラインストア"]
OEM_ONLY_CUES = ["OEM専門", "下請け専門", "受託専門"]
PRICE = re.compile(r"(?:[¥￥]\s?[\d,]{3,9}|[\d,]{3,9}\s?円)\s?[（(]?(?:税込|税抜)?[）)]?")

# 加工法 × 製品名（依頼書 §5-5・§7）
METHODS = ["ヘラ絞り", "摩擦圧接", "鍛造", "削り出し", "鎚起", "漆塗り", "研磨", "鋳造", "切削"]
PRODUCTS = ["おちょこ", "ぐい呑", "タンブラー", "フライパン", "包丁", "爪切り", "ペーパーナイフ", "カトラリー", "鍋", "万年筆"]
GENERIC = [
    "町工場 自社ブランド 立ち上げ プレスリリース", "町工場 脱下請け 自社ブランド 新商品", "OEM脱却 自社ブランド 町工場 製品",
    "ファクトリーブランド 町工場 発売", "産地ブランド 町工場 新商品 発売", "ライフスタイルブランド 製作所 発売 税込",
    "新商品 町工場 自社製品 税込 発売", "自社ブランド 製作所 酒器", "自社ブランド 工業 調理道具", "自社ブランド 鉄工所 キッチン",
    "自社ブランド 漆器 職人 町工場", "自社ブランド 刃物 町工場 直販", "自社ブランド 革製品 工房 町工場",
    ]
SOURCES = [
    "PR TIMES 町工場 自社ブランド", "prtimes.jp 製作所 ブランド 発売 税込", "ASCII.jp 町工場 自社ブランド", "VOIX 町工場 ブランド",
    "Makuake 町工場 自社ブランド 製造業", "CAMPFIRE 町工場 自社ブランド", "GREEN FUNDING 町工場 自社製品",
    "ふるさと納税 返礼品 製造元 町工場 酒器", "ふるさと納税 返礼品 製作所 調理道具", "オープンファクトリー 出展 一覧 自社ブランド",
    "ギフトショー 出展者 町工場 自社ブランド", "地場産品 ブランド認定 一覧 金属 製作所", "社長ブログ 自社ブランド 立ち上げ 町工場",
    "note 町工場 自社ブランド 社長", "楽天市場 製造元直販 町工場 ブランド", "Global Kitchen Japan 取扱メーカー", "Global Kitchen Japan makers",
    "JETRO 地域 BtoB マッチング 製品仕様書 町工場 小売価格", "Japanese craftsman metal brand made in Japan factory brand ship worldwide",
]

# 2026-12-03 追加：商工会議所・共同出店・ECを地域別に洗う（人手の検索でなく、このロボに回させる）
CITIES = {
    "神奈川": ["横浜", "川崎", "相模原", "藤沢", "平塚", "小田原", "厚木", "横須賀"],
    "東京都大田区": ["大田区"],
    "栃木": ["宇都宮", "足利", "小山", "佐野", "栃木市", "鹿沼"],
    "静岡": ["静岡市", "浜松", "富士市", "沼津", "磐田", "掛川"],
    "京都": ["京都市", "宇治", "久御山", "亀岡", "京丹後"],
    "三重": ["四日市", "鈴鹿", "津市", "桑名", "伊勢", "松阪", "伊賀"],
    "広島": ["広島市", "福山", "呉市", "東広島", "尾道", "府中市", "廿日市"],
}
CHAMBER = ["商工会議所 会員企業 自社ブランド 製品 紹介", "商工会議所 自社製品 開発 製造業 新商品 ブランド", "商工会 ものづくり 自社ブランド 認定 一覧",
           "地場産品 認定 ブランド 金属 木工 革 漆 製品", "ものづくり 優良 製品 認定 自社ブランド 町工場"]
COOP = ["合同展示会 町工場 共同ブランド 出展 製造業", "共同出店 ポップアップ 町工場 自社製品 一覧", "共同ブランド 町工場 複数社 ブランド 立ち上げ",
        "アンテナショップ 町工場 製品 取扱 一覧 出品企業", "オープンファクトリー 参加企業 一覧 自社製品 ショップ", "工場見学 工場直売 自社ブランド 製作所 ショップ"]
ECS = ["楽天市場 製作所 公式 直営 オンラインストア 自社ブランド 金属 日用品", "BASE 製作所 公式ショップ 自社ブランド 金属", "STORES 製作所 公式 自社ブランド 町工場",
       "Shopify 製作所 自社ブランド 公式 オンラインストア 削り出し OR 鍛造 OR ヘラ絞り", "Yahoo!ショッピング 工場直販 自社ブランド 町工場",
       "町工場 公式通販 自社ブランド 長く使える 修理 メンテナンス 対応", "町工場 自社ブランド 一生もの 修理対応 公式ストア"]
PREF_TERMS = ["神奈川", "東京都大田区", "栃木", "静岡", "京都", "三重", "広島"]
REGION_PRODUCTS = ["自社ブランド 町工場 酒器", "自社ブランド 町工場 調理道具", "自社ブランド 町工場 刃物", "自社ブランド 町工場 革製品",
                   "自社ブランド 町工場 漆器", "自社ブランド 町工場 食器 金属"]

ORG = re.compile(r"((?:株式会社|有限会社|合同会社)\s?[一-龥ぁ-んァ-ヶーA-Za-z0-9・&]{1,14}|[一-龥ぁ-んァ-ヶーA-Za-z0-9・&]{2,14}\s?(?:株式会社|有限会社|合同会社)|[一-龥ァ-ヶー]{2,8}(?:製作所|制作所|製造所|鉄工所|工業所|工業|工房|鍛冶|刃物))")
NOISE = re.compile(r"^(?:株式会社|有限会社|合同会社)?(?:https?|www|ASCII|PRTIMES|TIMES|プレスリリース|ニュース|運営|発行|提供|配信|関連|企業|会社|当社|同社|弊社|各|その他)")
# 町工場でない大手・媒体・EC運営の社名（候補から外す）
SKIP_ORG = re.compile(r"(PR\s?TIMES|ピーアールタイムズ|楽天|アマゾン|Amazon|ヤフー|LINE|マクアケ|Makuake|CAMPFIRE|GREEN FUNDING|ふるさとチョイス|さとふる|KADOKAWA|アスキー|日本経済新聞|朝日新聞|読売|共同通信|ジェトロ|日本貿易振興機構)")


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").replace("制作所", "製作所")


def _queries() -> list[str]:
    qs = [f"{m} {p} 自社ブランド" for m in METHODS for p in PRODUCTS]
    qs += GENERIC + SOURCES
    for reg, cs in CITIES.items():
        for c in cs:
            qs += [f"{c} 商工会議所 自社ブランド 製造業 製品", f"{c} 町工場 自社ブランド 公式ストア", f"{c} 製作所 自社ブランド 新商品 発売"]
        qs += [f"{reg} {q}" for q in CHAMBER + COOP + ECS]
    qs += [f"{pref} {t}" for pref in PREF_TERMS for t in REGION_PRODUCTS]
    seen, out = set(), []
    for q in qs:
        if q not in seen:
            seen.add(q)
            out.append(q)
    return out


def _read_set(p) -> set[str]:
    return set(p.read_text(encoding="utf-8").splitlines()) if p.exists() else set()


def _add_line(p, s: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(s + "\n")


def _orgs(s: str) -> list[str]:
    out = []
    for m in ORG.finditer(norm(s)):
        o = re.sub(r"\s+", "", m.group(1))
        if len(o) < 4 or NOISE.match(o) or SKIP_ORG.search(o):
            continue
        out.append(o)
    return out


def _region_of(s: str) -> str:
    s = norm(s)
    for reg, words in REGIONS.items():
        if any(w in s for w in words):
            return reg
    return ""


def _scan(url: str, title: str, text: str, query: str) -> list[dict]:
    """文（。と改行で区切り）ごとに、組織名があり、自社ブランドの言い方か税込価格か7地域の所在地のどれかがある文を証拠にする。"""
    rows = []
    for sent in re.split(r"[。\n]", norm(f"{title}。{text}"))[:4000]:
        if len(sent) < 8 or len(sent) > 600:
            continue
        orgs = _orgs(sent)
        if not orgs:
            continue
        cue = next((c for c in BRAND_CUES if c in sent), "")
        price = (PRICE.search(sent) or [""])[0] if "円" in sent or "¥" in sent or "￥" in sent else ""
        region = _region_of(sent)
        if not (cue or price or region):
            continue
        for o in dict.fromkeys(orgs):
            rows.append({"org": o, "region": region, "own_brand": cue, "price": price, "quote": sent[:300], "url": url, "query": query})
    return rows


def _append(rows: list[dict]) -> None:
    if not rows:
        return
    EV_DIR.mkdir(parents=True, exist_ok=True)
    new = not EVID.exists()
    with EVID.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=EV_FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def main(deadline_s: float = 3 * 3600) -> int:
    from researcher.fetch import fetch
    from researcher.search import search
    deadline = time.time() + deadline_s
    EV_DIR.mkdir(parents=True, exist_ok=True)
    done_q, done_u = _read_set(DONEQ), _read_set(DONEU)
    mine = _queries()[SHARD::SHARDS]
    for q in mine:
        if time.time() > deadline:
            break
        if q in done_q:
            continue
        try:
            results = search(q, 10)
        except Exception as e:
            print(f"search fail {q}: {e}", flush=True)
            continue
        for r in results:
            u = r["url"].split("#")[0]
            _append(_scan(u, r.get("title", ""), f"{r.get('title', '')}。{r.get('snippet', '')}", q))
            if u in done_u or time.time() > deadline:
                continue
            try:
                p = fetch(u)
            except Exception:
                p = {}
            _append(_scan(u, p.get("title", "") or r.get("title", ""), p.get("text", ""), q))
            _add_line(DONEU, u)
            done_u.add(u)
        _add_line(DONEQ, q)
        done_q.add(q)
        print(f"shard {SHARD}: q done {q} ({len(done_q)}/{len(mine)})", flush=True)
    return 0


def check_main() -> int:
    mine = _queries()[SHARD::SHARDS]
    return 0 if set(mine) <= _read_set(DONEQ) else 1


def _load_ev() -> list[dict]:
    rows = []
    for p in sorted(EV_DIR.glob("[0-9]*.csv")):
        with p.open(encoding="utf-8", newline="") as f:
            rows += list(csv.DictReader(f))
    return rows


def _summarize() -> int:
    by: dict[str, dict] = {}
    for r in _load_ev():
        o = r["org"]
        d = by.setdefault(o, {"regions": {}, "cues": set(), "prices": set(), "urls": set(), "quotes": []})
        if r["region"]:
            d["regions"][r["region"]] = d["regions"].get(r["region"], 0) + 1
        if r["own_brand"]:
            d["cues"].add(r["own_brand"])
        if r["price"]:
            d["prices"].add(r["price"].strip())
        d["urls"].add(r["url"])
        if len(d["quotes"]) < 3:
            d["quotes"].append(r["quote"])
    OUT.mkdir(parents=True, exist_ok=True)
    cand_rows = []
    for o, d in by.items():
        region = max(d["regions"], key=d["regions"].get) if d["regions"] else ""
        # 7地域の所在地が見つからない・自社ブランドの言い方がない会社は外さず「要確認」にする
        status = "候補" if region and d["cues"] else "要確認"
        why = "" if status == "候補" else ("7地域の所在地が文中に無い" if not region else "自社ブランドの言い方が文中に無い（価格のみ等）")
        cand_rows.append({"組織名": o, "状態": status, "要確認の理由": why, "地域(文中)": region, "自社ブランドの言い方": ";".join(sorted(d["cues"])),
                          "価格の出現": ";".join(sorted(d["prices"]))[:120], "出典ページ数": len(d["urls"]),
                          "最初の引用": d["quotes"][0] if d["quotes"] else "", "出典URL": " ".join(sorted(d["urls"])[:5])})
    cand_rows.sort(key=lambda r: (r["状態"] != "候補", -int(r["出典ページ数"])))
    with CANDS.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["組織名", "状態", "要確認の理由", "地域(文中)", "自社ブランドの言い方", "価格の出現", "出典ページ数", "最初の引用", "出典URL"])
        w.writeheader()
        w.writerows(cand_rows)
    # 第2段の入力。検索で出た組織だけ（種の社名・製品名は一切埋め込まない＝素で回して拾えるかを見る）。社名キーで重複を除く
    INPUT.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    rows = []
    for c in cand_rows:
        k = norm(c["組織名"])
        if k in seen:
            continue
        seen.add(k)
        rows.append({"name": c["組織名"], "url": "", "aliases": "", "context": f"tamra_craft_makers:{c['状態']} {c['地域(文中)']} {c['要確認の理由']}".strip()})
    with INPUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["name", "url", "aliases", "context"])
        w.writerows([{"name": "社名", "url": "公式URL", "aliases": "別名", "context": "文脈"}] + rows)
    print(f"orgs: {len(cand_rows)} / inputs: {len(rows)}", flush=True)
    return 0


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EXPORT_COLS = ["会社名（製造）", "販売会社名（別会社なら）", "ブランド名", "代表製品と日本の定価（税込）", "所在地", "都府県", "公式URL", "EC・ショップURL",
               "問い合わせメール", "創業年", "株主構成", "従業員数", "販路",
               "英語の公式サイト", "海外向けEC", "海外クラファン実績", "海外代理店・海外展示会", "世界判定", "世界判定の根拠URL",
               "一次情報の出典URL", "判定", "要確認の理由", "確認の回数と見た件数"]
WORLD_KEYS = [("英語の公式サイト", "英語サイト"), ("海外向けEC", "海外向けEC"), ("海外クラファン実績", "海外クラファン"), ("海外代理店・海外展示会", "海外代理店・展示会")]


def _first(rec: dict, section: str, key: str) -> dict:
    items = (rec.get(section) or {}).get(key) or []
    return items[0] if items else {}


def _quotes(rec: dict, key: str, n: int = 3) -> list[dict]:
    return ((rec.get("evidence") or {}).get(key) or [])[:n]


def accept_main() -> int:
    """合格判定：種を一切入れずに素で回して、評価用の2件が候補に出たか。検索語には入れていない（ここだけが知っている）。"""
    txt = ""
    for p in [CANDS] + sorted(EV_DIR.glob("[0-9]*.csv")):
        if p.exists():
            txt += p.read_text(encoding="utf-8")
    t = norm(txt)
    checks = {"OHYA": bool(re.search(r"OHYA|大矢製[作造]所", t)),
              "極薄フライパン": bool(re.search(r"極薄[^。\n]{0,20}フライパン|フライパン[^。\n]{0,20}極薄", t))}
    for k, v in checks.items():
        print(f"{k}: {'PASS' if v else 'FAIL'}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ACCEPT.md").write_text("\n".join(f"- {k}: {'PASS' if v else 'FAIL'}" for k, v in checks.items()) + "\n", encoding="utf-8")
    return 0 if all(checks.values()) else 1


def _export() -> int:
    """第2段の結果を依頼書の12列に整形する。値は第2段の引用のまま写し、解釈を足さない。
    「記載なし」は pass1〜3 が全部済んだ場合だけ。済んでいなければ「未確認」。迷いは「要確認」と理由。"""
    cdir = OUT / "companies"
    if not cdir.exists():
        cdir = ROOT / "out" / "tamra_craft_makers" / "companies"
    rows = []
    for p in sorted(cdir.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        checked = rec.get("checked") or {}
        n_pass = sum(1 for k in ("pass1", "pass2", "pass3") if k in checked)
        n_seen = sum(len(v) for v in checked.values() if isinstance(v, list))
        none = f"記載なし（{n_pass}回確認済み：見た件数{n_seen}）" if n_pass >= 3 else "未確認（三重確認が未完了）"
        prof = rec.get("profile") or {}
        loc = _first(rec, "profile", "所在地")
        seller = _first(rec, "profile", "販売会社")
        quotes_brand = _quotes(rec, "ブランド・自社製品")
        quotes_price = _quotes(rec, "製品名と価格", 4)
        quotes_route = _quotes(rec, "販路", 4)
        mails = sorted({m for q in _quotes(rec, "連絡先", 25) for m in EMAIL.findall(q.get("quote", ""))})
        shop = next((q["url"] for q in quotes_route if re.search(r"shop|store|ec|stores\.jp|base\.shop|thebase|shopify", q["url"], re.I)), "")
        official = rec.get("official_url", "")
        world, world_urls = {}, []
        for col, key in WORLD_KEYS:
            qs = _quotes(rec, key, 3)
            world[col] = ("あり（" + qs[0]["quote"][:50] + "）") if qs else none.replace("記載なし", "なし")
            world_urls += [q["url"] for q in qs]
        has_world = any(v.startswith("あり") for v in world.values())
        unchecked = n_pass < 3 and not has_world
        wj = "あり" if has_world else ("未確認" if unchecked else "なし")
        reasons = []
        if not loc:
            reasons.append("所在地の引用なし")
        if not quotes_brand:
            reasons.append("自社ブランドの言い方の引用なし（OEMのみの可能性を排除できていない）")
        if rec.get("identified_by") not in ("given", ""):
            reasons.append(f"公式URLは検索で推定（{rec.get('identified_by')}）。同名の別会社でないか法人番号・所在地・代表者で照合が必要")
        if not mails:
            reasons.append("メール記載なし" if n_pass >= 3 else "メール未確認")
        rows.append({
            "会社名（製造）": rec.get("name", ""), "販売会社名（別会社なら）": seller.get("value", "") or none,
            "ブランド名": "; ".join(q["quote"][:60] for q in quotes_brand[:1]) or none,
            "代表製品と日本の定価（税込）": " / ".join(q["quote"][:80] for q in quotes_price[:2]) or none,
            "所在地": loc.get("value", "") or none, "都府県": _region_of(loc.get("value", "")) or "不明",
            "公式URL": official, "EC・ショップURL": shop or none, "問い合わせメール": "; ".join(mails) or none,
            "創業年": _first(rec, "profile", "創業年").get("value", "") or none,
            "株主構成": _first(rec, "profile", "株主構成").get("value", "") or none,
            "従業員数": _first(rec, "profile", "従業員数").get("value", "") or none,
            "販路": " / ".join(q["quote"][:60] for q in quotes_route[:2]) or none,
            **world, "世界判定": wj, "世界判定の根拠URL": " ".join(dict.fromkeys(world_urls)),
            "一次情報の出典URL": " ".join(dict.fromkeys(q["url"] for q in quotes_brand + quotes_price + quotes_route)),
            "判定": "要確認" if reasons else "確認済み", "要確認の理由": " / ".join(reasons), "確認の回数と見た件数": f"{n_pass}回・{n_seen}件",
        })
    OUT.mkdir(parents=True, exist_ok=True)
    honmei = [r for r in rows if r["世界判定"] != "あり"]   # 本命（世界なし。未確認も本命側に残し、判定列で分かる）
    world = [r for r in rows if r["世界判定"] == "あり"]     # 既に世界あり（消さない）
    for path, rs in ((OUT / "makers_honmei.csv", honmei), (OUT / "makers_world.csv", world), (MAKERS, rows)):
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=EXPORT_COLS)
            w.writeheader()
            w.writerows(rs)
    from collections import Counter
    cnt = Counter((r["都府県"], r["世界判定"]) for r in rows)
    lines = ["# 件数（都府県別 × 世界判定）", "", "| 都府県 | なし | 未確認 | あり | 計 |", "|---|---|---|---|---|"]
    for reg in list(REGIONS) + ["不明"]:
        a, b2, c = cnt[(reg, "なし")], cnt[(reg, "未確認")], cnt[(reg, "あり")]
        lines.append(f"| {reg} | {a} | {b2} | {c} | {a + b2 + c} |")
    lines.append(f"| 計 | {sum(v for (_, k2), v in cnt.items() if k2 == 'なし')} | {sum(v for (_, k2), v in cnt.items() if k2 == '未確認')} | {sum(v for (_, k2), v in cnt.items() if k2 == 'あり')} | {len(rows)} |")
    (OUT / "counts.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"makers.csv: {len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(check_main() if "check" in a else accept_main() if "accept" in a else _summarize() if "summarize" in a else _export() if "export" in a
             else main(float(os.environ.get("TC_DEADLINE_S", 3 * 3600))))
