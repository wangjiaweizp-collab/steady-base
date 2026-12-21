#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""稳健底仓 · 买入评级建议引擎（个股规则 × 当日行情）

定位：skill `steady-base` 的「给建议」环节。
上游 p5_<date>.json 只回答「按规则今天有哪些符合底仓条件的票、各自什么信号」；
本脚本把「当日行情层」（market_<date>.json：情绪门禁 / 涨跌结构 / 主线题材）叠加上去，
输出**有据可查、可复现**的买入评级顺位，供模型组织成最终答复。

用法：
  python advice.py --p5 ../examples/sample_p5_20261221.json \
                   --market ../examples/market_20261221.json --top 5
  python advice.py --p5 ./steady_base_data/p5_20261221.json \
                   --market ./market_20261221.json --kline-dir ./data/kline --json-out advice.json

输入：
  --p5          p5_<date>.json（screen.py 产出；格式见 references/data-fields.md）
  --market      ？！market_<date>.json（可选）：情绪门禁与当日主线。不给则只按个股规则分层。
  --kline-dir   （可选）本地日线目录，用于计算当日涨跌幅/量比；也可在 p5 的 pick 上预置 day_chg。
  --top         要给出的买入评级只数（默认 5）
输出：
  stdout 打印：情绪门禁 → 严格买入 → 条件买入候选（持有不追）→ 条件买入候选（等待企稳）
              → 最终顺位 → 落选说明；--json-out 输出结构化 JSON。

重要原则（写进脚本而不是提示词）：
  1. 情绪双红灯日 → 冻结，不给任何买入评级（只列观察）。
  2. 「回踩买入」才是严格买入；「持有不追 / 等待企稳」是**条件触发**，不是已触发。
     严格买入不足 N 只时，允许用条件候选补位，但必须逐只标明触发条件与"尚未触发"。
  3. 条件候选的硬门槛：持有不追 → 季报归母/扣非不为负 且 现价盈亏比 ≥0.95 且 触发价盈亏比 ≥1.0；
     等待企稳 → 只认「当日主线共振+走强」或「距 MA20 在 -2%~+1% 且当日非弱势」两类。
  4. 季报归母为负、现价赔率不足、J>80 超买、当日大跌/弱势 —— 全部要显式打标，不允许隐藏。
  5. 缺测（没有 market 文件、没有 kline、字段为 None）必须明说，不能当成好消息或 0。
"""
import argparse, json, math, os, sys

MODE_LABEL = {
    "freeze": "双红灯 → 冻结，禁止新开仓（只观察，不给买入评级）",
    "allow_light": "单红灯 → 允许挂单，单票 ≤2 成",
    "allow": "非红灯（双灯未亮）→ 可参与，逐票复核并控制仓位",
    "unknown": "当日情绪门禁未提供 → 不做仓位/门禁结论，仅按个股规则分层",
}


def resolve_kline_dir(explicit=None):
    cands = [
        explicit,
        os.environ.get("STEADY_BASE_KLINE_DIR"),
        os.path.join(os.getcwd(), "data", "kline"),
        os.path.join(os.getcwd(), "steady_base_data", "data", "kline"),
        os.path.abspath(os.path.join(os.getcwd(), "三板分歧日回测", "data", "kline")),
    ]
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return explicit or ""


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def gate_of(market):
    """把 market JSON 归到四种门禁之一。"""
    if not market:
        return dict(mode="unknown", mood="", label=MODE_LABEL["unknown"], position="—", warnings=[])
    mood = str(market.get("mood") or "").strip()
    warnings = []
    if "双红灯" in mood:
        mode = "freeze"
        position = "禁止新开仓（仓位 0），已持仓按止损纪律执行"
    elif "单红灯" in mood:
        mode = "allow_light"
        position = "单票 ≤2 成（20%），总仓 ≤5 成；只在触发价挂单，不追高"
    elif any(k in mood for k in ("非红灯", "双灯未亮", "中性", "未触发")):
        mode = "allow"
        position = "单票 ≤15%，同行业 ≤2 只，分 2–3 批建仓；总仓随情绪"
    else:
        mode = "unknown"
        position = "—"
    dt = market.get("dt")
    up, down = market.get("advancers"), market.get("decliners")
    if isinstance(dt, (int, float)) and dt >= 50:
        warnings.append("跌停 %d 家（≥50）→ 总仓 ≤5 成（弱势）" % int(dt))
    if isinstance(up, (int, float)) and isinstance(down, (int, float)) and down > up * 3:
        warnings.append("涨跌家数极端失衡（涨 %d / 跌 %d）→ 降低总仓、只做最强确认" % (int(up), int(down)))
    return dict(mode=mode, mood=mood, label=MODE_LABEL.get(mode, MODE_LABEL["unknown"]),
                position=position, warnings=warnings)


def enrich(p, market, kline_dir):
    """给单只票补充建议所需字段：距 MA20、触发价、触发价赔率、当日涨跌、主线命中、警示标签。"""
    cur = p.get("cur")
    ma20 = p.get("ma20")
    stop = p.get("stop")
    t1 = p.get("t1")
    cls = p.get("cls") or {"回踩买入": "buy", "持有不追": "hold"}.get(p.get("label"), "wait")
    dist = (cur / ma20 - 1.0) if (cur and ma20) else None              # 相对 MA20 偏离（小数）
    rr_now = p.get("rr")
    rr_trigger = None
    if cur and ma20 and stop and t1 and ma20 > stop:
        rr_trigger = (t1 - ma20) / (ma20 - stop)                      # 在 MA20 触发价上的盈亏比
    day_chg = p.get("day_chg")
    day_vr = p.get("day_vr")
    if kline_dir and p.get("code"):
        kp = os.path.join(kline_dir, str(p["code"])[-6:] + ".json")
        try:
            k = load_json(kp)
            if len(k) >= 7 and float(k[-2][2]) > 0:
                day_chg = (float(k[-1][2]) / float(k[-2][2]) - 1) * 100
                v5 = sum(float(r[5]) for r in k[-6:-1]) / 5.0
                day_vr = float(k[-1][5]) / v5 if v5 > 0 else None
        except Exception:
            pass

    hot_themes = (market or {}).get("hot_themes") or []
    hot_stocks = set((market or {}).get("hot_stocks") or [])
    sec = p.get("sector") or ""
    theme_hit = bool(p.get("name") in hot_stocks or any(t and (t in sec or sec in t) for t in hot_themes))
    weak_day = isinstance(day_chg, (int, float)) and day_chg <= -1.5
    strong_theme = cls == "wait" and (theme_hit or (isinstance(day_chg, (int, float)) and day_chg >= 1.5))
    near_trigger = dist is not None and -0.02 <= dist <= 0.01 and not weak_day

    flags = []
    if p.get("np") is not None and p.get("np") < 0:
        flags.append("季报归母 %+.1f%%" % p["np"])
    if p.get("ex") is not None and p.get("ex") < 0:
        flags.append("季报扣非 %+.1f%%" % p["ex"])
    if p.get("rev") is not None and p.get("rev") <= 0:
        flags.append("季报营收 %+.1f%%" % p["rev"])
    if p.get("j") is not None and p["j"] > 80:
        flags.append("J=%.0f 超买" % p["j"])
    if rr_now is not None and rr_now < 0.95:
        flags.append("现价盈亏比 %.2f<1" % rr_now)
    if not p.get("bull"):
        flags.append("均线未多头")
    if dist is not None and dist > 0.06:
        flags.append("偏离MA20 %+.1f%%" % (dist * 100))
    if theme_hit:
        flags.append("当日主线")
    if isinstance(day_chg, (int, float)):
        if day_chg >= 1.5:
            flags.append("当日强势 %+.1f%%" % day_chg)
        elif day_chg <= -1.5:
            flags.append("当日弱势 %+.1f%%" % day_chg)

    return {
        "code": p.get("code"), "name": p.get("name"), "sector": sec,
        "label": p.get("label"), "cls": cls, "tot": p.get("tot"),
        "cur": cur, "ma20": ma20, "stop": stop, "t1": t1,
        "dist20_pct": round(dist * 100, 2) if dist is not None else None,
        "rr_now": round(rr_now, 2) if isinstance(rr_now, (int, float)) else None,
        "rr_trigger": round(rr_trigger, 2) if isinstance(rr_trigger, (int, float)) else None,
        "trigger": ma20,
        "trigger_side": ("回踩" if cls == "hold" else "站回") if cls != "buy" else "当前价附近分批",
        "day_chg": round(day_chg, 2) if isinstance(day_chg, (int, float)) else None,
        "day_vr": round(day_vr, 2) if isinstance(day_vr, (int, float)) else None,
        "roe": p.get("roe"), "pe": p.get("pe"), "rev": p.get("rev"), "np": p.get("np"),
        "ex": p.get("ex"), "j": p.get("j"), "rsi": p.get("rsi"),
        "theme_hit": theme_hit, "weak_day": weak_day,
        "near_trigger": near_trigger, "strong_theme": bool(strong_theme),
        "flags": flags,
    }


def build_advice(p5, market, kline_dir, top_n):
    gate = gate_of(market)
    picks = [enrich(p, market, kline_dir) for p in (p5.get("picks") or [])]

    strict = sorted([x for x in picks if x["cls"] == "buy"], key=lambda x: -(x["tot"] or 0))

    hold_all = [x for x in picks if x["cls"] == "hold"]
    hold_ok, hold_bad = [], []
    for x in hold_all:
        q_ok = (x["np"] is None or x["np"] >= 0) and (x["ex"] is None or x["ex"] >= 0)
        rr_ok = (x["rr_now"] is not None and x["rr_now"] >= 0.95) and \
                (x["rr_trigger"] is not None and x["rr_trigger"] >= 1.0)
        if q_ok and rr_ok:
            hold_ok.append(x)
        else:
            why = []
            if not q_ok:
                why.append("季报归母/扣非为负")
            if x["rr_now"] is not None and x["rr_now"] < 0.95:
                why.append("现价盈亏比 %.2f<0.95" % x["rr_now"])
            if x["rr_trigger"] is not None and x["rr_trigger"] < 1.0:
                why.append("触发价盈亏比 %.2f<1" % x["rr_trigger"])
            x = dict(x, reject_reason="；".join(why) or "不符合条件")
            hold_bad.append(x)
    hold_ok.sort(key=lambda x: -(x["tot"] or 0))

    waits = [x for x in picks if x["cls"] == "wait"]
    theme_play = sorted([x for x in waits if x["strong_theme"]],
                        key=lambda x: (1 if (x["j"] or 0) > 80 else 0, -(x["tot"] or 0)))
    near_play = sorted([x for x in waits if x["near_trigger"] and not x["strong_theme"]],
                       key=lambda x: -(x["tot"] or 0))
    wait_other = [x for x in waits if x not in theme_play and x not in near_play]

    # 顺位：严格买入 → 持有不追(条件) → 等待企稳·主线共振 → 等待企稳·近触发位
    order, seen = [], set()
    for group in (strict, hold_ok, theme_play, near_play):
        for x in group:
            if x["code"] in seen:
                continue
            seen.add(x["code"])
            order.append(x)

    selected = order[:top_n]

    rationale = []
    if gate["mode"] == "freeze":
        rationale.append("情绪双红灯：本日不给买入评级，以下仅作为观察名单。")
    n_strict = len(strict)
    if n_strict < len(selected):
        rationale.append("严格「回踩买入」只有 %d 只，其余 %d 只为**条件触发候选**（尚未触发），必须逐只写明触发价与'未触发'字样。"
                         % (n_strict, len(selected) - n_strict))
    if gate["mode"] == "unknown":
        rationale.append("未提供 market 文件：不判断情绪门禁与主线共振，仅按个股规则排序；给建议时须说明这一缺口。")
    return dict(date=p5.get("date"), kline_date=p5.get("kline_date"), gate=gate,
                counts=dict(total=len(picks), buy=len(strict), hold_ok=len(hold_ok),
                            hold_bad=len(hold_bad), wait_theme=len(theme_play),
                            wait_near=len(near_play)),
                strict=strict, hold_ok=hold_ok, hold_bad=hold_bad,
                theme_play=theme_play, near_play=near_play, wait_other=wait_other,
                order=order, selected=selected, rationale=rationale)


def fmt_row(i, x):
    trg = ("%.2f(%s %+.1f%%)" % (x["trigger"], x["trigger_side"], (x["trigger"] / x["cur"] - 1) * 100)
           if x["trigger"] and x["cur"] else "—")
    dc = "%+.2f%%" % x["day_chg"] if x["day_chg"] is not None else "—"
    return ("| %s | %s | %s | %s | %.1f | %+.1f%% | %s | %.2f | %.2f | %s | %s |" % (
        i, x["code"], x["name"], x["label"], x["tot"] or 0,
        x["dist20_pct"] if x["dist20_pct"] is not None else float("nan"),
        trg, x["rr_now"] if x["rr_now"] is not None else float("nan"),
        x["rr_trigger"] if x["rr_trigger"] is not None else float("nan"),
        dc, "；".join(x["flags"]) or "—"))


HEAD = ("| 顺位 | 代码 | 名称 | 规则信号 | 总分 | 距MA20 | 触发价(方向) | 现价RR | 触发价RR | 当日 | 警示/标记 |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|")


def print_report(res, top_n):
    g = res["gate"]
    print("== 稳健底仓 · 买入评级建议（%s）==" % (res.get("date") or "日期未知"))
    print("情绪门禁：%s | 建议仓位：%s" % (g["label"], g["position"]))
    for w in g["warnings"]:
        print("  ! " + w)
    print("候选池：%d 只（严格买入 %d / 持有不追·合规 %d / 持有不追·不合规 %d / 等待企稳·主线 %d / 等待企稳·近触发 %d）"
          % (res["counts"]["total"], res["counts"]["buy"], res["counts"]["hold_ok"],
             res["counts"]["hold_bad"], res["counts"]["wait_theme"], res["counts"]["wait_near"]))
    print()
    if g["mode"] == "freeze":
        print("【红灯冻结】双红灯日不出具买入评级。仅列观察：严格买入档 %d 只（如有）也不执行。" % res["counts"]["buy"])
        print()
    print("【最终顺位 · 建议给出前 %d 只】" % top_n)
    print(HEAD)
    for i, x in enumerate(res["selected"], 1):
        tag = "" if x["cls"] == "buy" else "条件触发"
        print(fmt_row(i, x).replace("| %s |" % x["label"], "| %s%s |" % (x["label"], ("·" + tag) if tag else "")))
    print()
    if res["hold_bad"]:
        print("【持有不追 · 未入选（硬门槛未过）】")
        for x in sorted(res["hold_bad"], key=lambda y: -(y["tot"] or 0)):
            print("  - %s %s 总分%.1f 距MA20 %+.1f%% | 原因：%s | 标记：%s" % (
                x["code"], x["name"], x["tot"] or 0, x["dist20_pct"] or 0,
                x.get("reject_reason", ""), "；".join(x["flags"]) or "—"))
        print()
    # 落选说明：让"最高分为何不在名单"可解释
    sel_codes = {x["code"] for x in res["selected"]}
    out_high = sorted([x for x in res["wait_other"] if x["code"] not in sel_codes],
                      key=lambda y: -(y["tot"] or 0))[:3]
    if out_high:
        print("【高分但未入（左侧/未触发）】")
        for x in out_high:
            print("  - %s %s 总分%.1f 距MA20 %+.1f%% 信号=%s | %s" % (
                x["code"], x["name"], x["tot"] or 0, x["dist20_pct"] or 0, x["label"],
                "；".join(x["flags"]) or "—"))
        print()
    print("【使用须知】")
    for r in res["rationale"]:
        print("  - " + r)
    print("  - 以上为规则与公开数据的量化排序，仅供研究参考，不构成投资建议。")


def main():
    ap = argparse.ArgumentParser(description="稳健底仓：结合当日行情的买入评级建议引擎")
    ap.add_argument("--p5", required=True, help="p5_<date>.json 路径")
    ap.add_argument("--market", help="market_<date>.json：情绪门禁与当日主线（可选）")
    ap.add_argument("--kline-dir", help="本地日线目录（算当日涨跌/量比）")
    ap.add_argument("--top", type=int, default=5, help="给出前 N 只（默认 5）")
    ap.add_argument("--json-out", help="结构化结果输出路径")
    a = ap.parse_args()

    p5 = load_json(a.p5)
    market = load_json(a.market) if a.market else None
    if market and market.get("date") and p5.get("date") and str(market["date"]) != str(p5["date"]):
        raise SystemExit("FAIL 日期不一致：p5=%s market=%s —— 拒绝混用不同交易日数据" % (p5["date"], market["date"]))
    kline_dir = resolve_kline_dir(a.kline_dir) if (a.kline_dir or os.environ.get("STEADY_BASE_KLINE_DIR")) else None

    res = build_advice(p5, market, kline_dir, a.top)
    print_report(res, a.top)
    if a.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(a.json_out)), exist_ok=True)
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("\n已写 %s" % a.json_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
