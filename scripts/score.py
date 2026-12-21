# -*- coding: utf-8 -*-
"""稳健底仓 · 工序 3–7：回撤入围 → 四维打分 → 排序 → 进出场位 → 技术分类。

整理自「稳健底仓」SOP v1.0 生产脚本 sop_run.py，供 skill `steady-base` 使用。

用法：
  python score.py --csv screen_20261221.csv --kline-dir /path/to/data/kline
  python score.py --csv screen_20261221.csv --pct pe_pct.json --final 12
  python score.py --csv screen_20261221.csv --out sop_result.json
输入：screen_<date>.csv（code,name,mcap,roe,rev3,np3,pe）+ 本地日线 data/kline/<6位代码>.json
     每根 K 线格式：[日期YYYYMMDD, 开, 收, 高, 低, 量]（前复权）
输出：漏斗、Top 表、每只的进场/止损/止盈位，写入 --out（默认 ./sop_result.json）
"""
import argparse, csv, json, math, os, sys

BASE = os.path.dirname(os.path.abspath(__file__))


def resolve_kline_dir(explicit=None):
    """定位本地 K 线目录：--kline-dir > 环境变量 STEADY_BASE_KLINE_DIR > 常见相对路径。"""
    cands = [
        explicit,
        os.environ.get("STEADY_BASE_KLINE_DIR"),
        os.path.join(os.getcwd(), "data", "kline"),
        os.path.join(os.getcwd(), "steady_base_data", "data", "kline"),
        os.path.abspath(os.path.join(os.getcwd(), "三板分歧日回测", "data", "kline")),
        os.path.abspath(os.path.join(BASE, "..", "三板分歧日回测", "data", "kline")),
        os.path.abspath(os.path.join(BASE, "..", "..", "三板分歧日回测", "data", "kline")),
    ]
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return explicit or ""


KDIR = resolve_kline_dir()

# 行业映射（用于「同行业 ≤2 只」；未覆盖的落到「其他」）
SECTOR = {
    "600012": "公路", "600323": "环保", "603259": "医药", "600285": "医药", "002262": "医药", "000423": "中药",
    "002901": "医疗器械", "600763": "医疗服务",
    "002415": "电子", "002138": "电子", "002156": "电子", "002475": "电子",
    "000938": "计算机", "000977": "计算机", "000997": "计算机", "002315": "计算机",
    "603236": "通信", "600487": "通信", "600345": "通信", "603618": "通信", "605196": "通信",
    "600519": "白酒", "603369": "白酒", "000729": "啤酒", "600288": "食品",
    "603288": "食品", "603317": "食品", "002946": "食品", "605499": "饮料",
    "600926": "银行", "601336": "保险", "601628": "保险",
    "600999": "券商", "600909": "券商", "601995": "券商",
    "002648": "化工", "600309": "化工", "600160": "化工", "603379": "化工",
    "605020": "化工", "600989": "化工", "002001": "化工", "002497": "化工",
    "002738": "化工", "000792": "化工", "600711": "化工",
    "601233": "化纤", "603225": "化纤", "000703": "化纤",
    "600428": "航运", "601872": "航运", "601919": "航运", "600026": "航运", "601083": "航运",
    "600233": "物流", "002468": "物流", "603871": "物流",
    "000333": "家电", "600690": "家电", "002668": "家电",
    "603195": "电工", "002056": "电工", "600885": "电工", "601126": "电工",
    "002832": "服装", "002003": "服装", "603605": "化妆品",
    "600066": "汽车", "603129": "汽车", "600660": "汽车零部件", "601058": "汽车零部件",
    "603596": "汽车零部件", "603730": "汽车零部件", "601702": "汽车零部件",
    "601899": "有色", "603993": "有色", "000807": "有色", "002532": "有色",
    "000630": "有色", "600362": "有色", "000960": "有色", "600497": "有色",
    "000878": "有色", "601168": "有色", "600961": "有色", "000688": "有色",
    "002379": "有色", "000933": "有色", "000657": "有色", "600549": "有色",
    "002378": "有色", "600301": "有色", "601958": "有色", "600988": "黄金",
    "601069": "黄金", "000975": "黄金", "002155": "黄金", "001337": "黄金",
    "600489": "黄金", "000426": "有色", "600603": "有色",
    "002027": "传媒", "603444": "游戏", "002558": "游戏", "002602": "游戏", "002517": "游戏",
    "600176": "建材", "002043": "建材",
    "601138": "电子制造", "002463": "电子制造", "002384": "电子制造", "600183": "电子制造",
    "002636": "电子制造", "603186": "电子制造", "603629": "电子制造", "001389": "电子制造",
    "603296": "电子制造", "001287": "电子制造", "001309": "电子制造", "603986": "半导体",
    "603929": "建筑", "603979": "建筑", "600499": "机械", "603338": "机械",
    "002595": "机械", "000680": "机械", "601038": "机械", "603298": "机械",
    "603766": "机械", "603699": "机械", "600710": "商贸", "600415": "商贸",
    "601872_": "航运",
}


def load_kline(code6):
    p = os.path.join(KDIR, code6 + ".json")
    if not os.path.exists(p):
        return None
    d = json.load(open(p))
    return [dict(date=r[0], o=float(r[1]), c=float(r[2]), h=float(r[3]), l=float(r[4]), v=float(r[5])) for r in d]


def ma(vals, n):
    out = [None] * len(vals); s = 0.0
    for i, x in enumerate(vals):
        s += x
        if i >= n: s -= vals[i - n]
        if i >= n - 1: out[i] = s / n
    return out


def ema(vals, n):
    k = 2.0 / (n + 1); out = [vals[0]]
    for x in vals[1:]: out.append(out[-1] + k * (x - out[-1]))
    return out


def stats(rows):
    if not rows or len(rows) < 260:
        return None
    c = [r["c"] for r in rows]; h = [r["h"] for r in rows]; lo = [r["l"] for r in rows]; v = [r["v"] for r in rows]
    n = len(c); i = n - 1
    ma20, ma60, ma120, ma250 = (ma(c, k) for k in (20, 60, 120, 250))
    rets = [c[j] / c[j - 1] - 1 for j in range(n - 243, n)]
    mean = sum(rets) / len(rets)
    sd = math.sqrt(sum((x - mean) ** 2 for x in rets) / (len(rets) - 1))
    vol = sd * math.sqrt(252) * 100
    peak = c[n - 244]; dd = 0.0
    for j in range(n - 244, n):
        peak = max(peak, c[j]); dd = min(dd, c[j] / peak - 1)
    # 月K阳线数（近12个月）
    months = {}
    for r in rows[-250:]:
        months[r["date"][:6]] = (months.get(r["date"][:6], [None, None]))
        if months[r["date"][:6]][0] is None: months[r["date"][:6]][0] = r["o"]
        months[r["date"][:6]][1] = r["c"]
    up = sum(1 for o, cl in months.values() if cl is not None and cl > o)
    # MACD / KDJ / RSI / ATR
    e12, e26 = ema(c, 12), ema(c, 26)
    dif = [e12[j] - e26[j] for j in range(n)]
    dea = ema(dif, 9)
    K = [50.0]; D = [50.0]
    for j in range(n):
        a = max(0, j - 8); hh = max(h[a:j + 1]); ll = min(lo[a:j + 1])
        rsv = 50.0 if hh == ll else (c[j] - ll) / (hh - ll) * 100
        K.append(2 / 3 * K[-1] + 1 / 3 * rsv); D.append(2 / 3 * D[-1] + 1 / 3 * K[-1])
    K, D = K[1:], D[1:]; J = 3 * K[-1] - 2 * D[-1]
    g = [max(c[j] - c[j - 1], 0) for j in range(1, n)]
    lz = [max(c[j - 1] - c[j], 0) for j in range(1, n)]
    ag = sum(g[:14]) / 14; al = sum(lz[:14]) / 14
    for j in range(14, len(g)):
        ag = (ag * 13 + g[j]) / 14; al = (al * 13 + lz[j]) / 14
    rsi = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    tr = [max(h[j] - lo[j], abs(h[j] - c[j - 1]), abs(lo[j] - c[j - 1])) for j in range(n - 14, n)]
    atr = sum(tr) / 14
    hi20 = max(h[-21:-1]); lo20 = min(lo[-21:-1])
    hi60 = max(h[-61:-1]); hi120 = max(h[-121:-1]); hi250 = max(h[-251:-1])
    return dict(
        cur=c[i], ret1=(c[i] / c[n - 244] - 1) * 100, vol=vol, dd=dd * 100, up=up,
        ma20=ma20[i], ma60=ma60[i], ma120=ma120[i], ma250=ma250[i],
        dif=dif[i], dea=dea[i], j=J, rsi=rsi, atr=atr,
        bull=(c[i] > ma20[i] > ma60[i] > ma120[i]), above250=c[i] > ma250[i],
        hi20=hi20, lo20=lo20, hi60=hi60, hi120=hi120, hi250=hi250,
        above=c[i] > ma20[i],
    )


def score(r, pe_pct):
    roe, pe, vol, dd, ret1, up, above = r["roe"], r["pe"], r["vol"], r["dd"], r["ret1"], r["up"], r["above250"]
    q = 25 if roe >= 25 else 22 if roe >= 20 else 19 if roe >= 15 else 16
    vs = 30 if vol < 15 else 24 if vol < 20 else 18 if vol < 25 else 12 if vol < 30 else 6
    ds = 30 if dd > -10 else 24 if dd > -15 else 18 if dd > -20 else 10 if dd > -25 else 4
    low = (vs + ds) / 2
    if pe_pct is not None:
        p = pe_pct
        v = 25 if p < 30 else 18 if p < 50 else 11 if p < 70 else 6
    else:
        v = 25 if pe < 10 else 21 if pe < 15 else 16 if pe < 20 else 11 if pe < 25 else 7
    rs = 20 if ret1 > 30 else 16 if ret1 > 10 else 12 if ret1 > 0 else 4
    us = 20 if up >= 9 else 17 if up >= 7 else 11 if up >= 5 else 5
    ms = 20 if above else 8
    trend = rs * 0.5 + us * 0.3 + ms * 0.2
    return q, low, v, trend, q + low + v + trend


def targets(r):
    cur, atr = r["cur"], r["atr"]
    cands = sorted({x for x in (r["hi60"], r["hi120"], r["hi250"]) if x > cur * 1.04})
    t1 = cands[0] if cands else cur + 2.5 * atr
    t2 = cands[1] if len(cands) >= 2 else max(t1 * 1.08, cur + 3.5 * atr)
    t3 = cands[2] if len(cands) >= 3 else max(t2 * 1.08, cur + 5 * atr)
    if t2 <= t1 * 1.02: t2 = t1 * 1.08
    if t3 <= t2 * 1.02: t3 = t2 * 1.08
    stop = max(r["lo20"] * 0.99, cur - 2 * atr)
    near = sorted({x for x in (r["hi20"], r["hi60"], r["hi120"], r["hi250"]) if x > cur * 1.005})
    return stop, t1, t2, t3, (near[0] if near else None)


def main():
    ap = argparse.ArgumentParser(description="稳健底仓 工序3–7：回撤入围 / 四维打分 / 排名 / 进出场位")
    ap.add_argument("--csv", required=True, help="财务初筛后的 screen_<date>.csv")
    ap.add_argument("--pct", help="可选：真实 PE 5 年分位表 json（未提供则退回 PE 绝对值代理）")
    ap.add_argument("--top", type=int, default=24, help="取总分前 N（默认 24）")
    ap.add_argument("--final", type=int, default=0, help=">0 时启用「同行业 ≤2 只」取前 N 只")
    ap.add_argument("--kline-dir", help="本地日线目录（data/kline/*.json）")
    ap.add_argument("--out", help="sop_result.json 输出路径（默认 ./sop_result.json）")
    a = ap.parse_args()

    global KDIR
    if a.kline_dir:
        KDIR = resolve_kline_dir(a.kline_dir)
    if not KDIR or not os.path.isdir(KDIR):
        raise SystemExit("FAIL 未找到 K 线目录，请用 --kline-dir 指定 data/kline")
    print("K 线目录: %s" % KDIR)

    pct = {}
    if a.pct and os.path.exists(a.pct):
        pct = {k: v for k, v in json.load(open(a.pct)).items()}
    rows, seen = [], set()
    for d in csv.DictReader(open(a.csv, encoding="utf-8-sig")):
        code = d["code"].strip()
        if code in seen: continue
        seen.add(code)
        rows.append(dict(code=code, code6=code[2:], name=d["name"].strip(),
                         mcap=float(d["mcap"]), roe=float(d["roe"]),
                         pe=float(d["pe"]) if d["pe"] else 0.0))
    print("工序1 候选（去重）: %d 只" % len(rows))

    bad = [r for r in rows if r["pe"] <= 0]
    rows = [r for r in rows if r["pe"] > 0]
    print("  剔除 PE 异常(≤0): %d 只  %s" % (len(bad), [b["name"] for b in bad]))

    miss, ok = [], []
    for r in rows:
        k = load_kline(r["code6"])
        s = stats(k) if k else None
        if not s: miss.append(r["name"]); continue
        r.update(s); ok.append(r)
    print("工序0 K线覆盖率: %d/%d = %.1f%%  缺: %s" % (len(ok), len(ok) + len(miss),
          len(ok) / (len(ok) + len(miss)) * 100, ",".join(miss) if miss else "无"))

    pool = [r for r in ok if r["dd"] >= -30]
    print("工序3 回撤≤30%% 入围: %d 只（剔 %d 只）" % (len(pool), len(ok) - len(pool)))

    if pct:
        hit = sum(1 for r in pool if r["code6"] in pct or r["code"] in pct)
        print("工序4 估值分位命中: %d/%d 只" % (hit, len(pool)))
        if hit == 0:
            raise SystemExit("X 估值分位表与候选代码未对齐（0 命中），排名会静默退回 PE 代理，拒绝继续")
        if hit < len(pool) * 0.8:
            print("  ! 命中不足 80%%，未命中的 %d 只退回 PE 代理口径" % (len(pool) - hit))

    for r in pool:
        q, low, v, tr, tot = score(r, pct.get(r["code6"], pct.get(r["code"])))
        r.update(q=q, low=low, val=v, trend=tr, tot=tot,
                 sector=SECTOR.get(r["code6"], "其他"))
    pool.sort(key=lambda x: -x["tot"])

    n = a.final if a.final else a.top
    sel, cnt = [], {}
    for r in pool:
        if len(sel) >= n: break
        if a.final and cnt.get(r["sector"], 0) >= 2: continue
        sel.append(r); cnt[r["sector"]] = cnt.get(r["sector"], 0) + 1

    print("\n工序5 排名（%s估值） Top %d" % ("真实分位" if pct else "PE代理", n))
    print("%-3s %-6s %-9s %-6s %5s %5s %5s %5s %6s %6s %6s %4s %5s" % (
        "#", "代码", "名称", "行业", "总分", "质", "低", "估", "趋", "ROE", "波动", "回撤", "阳月"))
    for i, r in enumerate(sel, 1):
        print("%-3d %-6s %-9s %-6s %5.1f %5.0f %5.0f %5.0f %6.1f %5.0f%% %5.1f%% %5.1f%% %3d" % (
            i, r["code6"], r["name"][:9], r["sector"], r["tot"], r["q"], r["low"], r["val"], r["trend"],
            r["roe"], r["vol"], r["dd"], r["up"]))

    print("\n工序6-7 技术面与进出场位")
    print("%-9s %8s %6s %-8s %8s %8s %8s %6s %6s %5s" % (
        "名称", "现价", "距20高", "形态", "止损", "T1", "T2", "盈亏比", "ATR%", "RSI"))
    out = []
    for r in sel:
        stop, t1, t2, t3, near = targets(r)
        rr = (t1 - r["cur"]) / (r["cur"] - stop) if r["cur"] > stop else 0
        mode = "突破" if r["cur"] > r["hi20"] else ("多头" if r["bull"] else ("回踩" if r["above"] else "偏弱"))
        print("%-9s %8.2f %+5.1f%% %-8s %8.2f %8.2f %8.2f %5.1f:1 %5.2f%% %5.1f" % (
            r["name"][:9], r["cur"], (r["cur"] / r["hi20"] - 1) * 100, mode,
            stop, t1, t2, rr, r["atr"] / r["cur"] * 100, r["rsi"]))
        out.append(dict(code=r["code"], name=r["name"], sector=r["sector"], tot=round(r["tot"], 1),
                        cur=round(r["cur"], 2), stop=round(stop, 2), t1=round(t1, 2), t2=round(t2, 2),
                        t3=round(t3, 2), rr=round(rr, 2), mode=mode, near=near,
                        ma20=round(r["ma20"], 2), ma60=round(r["ma60"], 2),
                        bull=bool(r["bull"]), above=bool(r["above"]), hi20=round(r["hi20"], 2),
                        roe=r["roe"], pe=r["pe"], vol=round(r["vol"], 1), dd=round(r["dd"], 1),
                        up=r["up"], ret1=round(r["ret1"], 1), rsi=round(r["rsi"], 1),
                        j=round(r["j"], 1), dif=round(r["dif"], 2), dea=round(r["dea"], 2)))

    outp = a.out or os.path.join(os.getcwd(), "sop_result.json")
    os.makedirs(os.path.dirname(os.path.abspath(outp)), exist_ok=True)
    json.dump(out, open(outp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n已写 %s（%d 只）" % (outp, len(out)))


if __name__ == "__main__":
    main()
