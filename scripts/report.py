# -*- coding: utf-8 -*-
"""稳健底仓 · 工序 7：技术面诊断报告渲染（K 线 + 进出场位）。

整理自「稳健底仓」SOP v1.0 生产脚本 diag_report.py，供 skill `steady-base` 使用。
用法：
  python report.py --date 20261221 --data-dir ./steady_base_data \
      --kline-dir /path/to/data/kline --out 稳健底仓_选股与技术诊断_20261221.html
数据来源：只读 <data-dir>/p5_<date>.json 与本地日线，不联网。
"""
import argparse, json, math, os

BASE = os.path.dirname(os.path.abspath(__file__))


def resolve_kline_dir(explicit=None):
    """定位本地 K 线目录：--kline-dir > STEADY_BASE_KLINE_DIR > 常见相对路径。"""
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
_ap = argparse.ArgumentParser(description="稳健底仓 工序7：渲染技术面诊断 HTML 报告")
_ap.add_argument("--date")
_ap.add_argument("--data-dir", help="p5_<date>.json 所在目录（默认 $STEADY_BASE_DATA 或 ./steady_base_data）")
_ap.add_argument("--kline-dir", help="本地日线目录 data/kline")
_ap.add_argument("--out", help="HTML 输出路径")
_a = _ap.parse_args()
if _a.kline_dir:
    KDIR = resolve_kline_dir(_a.kline_dir)
DATA_DIR = os.path.abspath(_a.data_dir or os.environ.get("STEADY_BASE_DATA")
                           or os.path.join(os.getcwd(), "steady_base_data"))
DATE = _a.date or (sorted(f[3:11] for f in os.listdir(DATA_DIR)
                          if f.startswith("p5_") and f.endswith(".json")) or [""])[-1]
if not DATE:
    raise SystemExit("X 缺 p5_<date>.json（先跑 screen.py，或用 --data-dir 指定目录）")
P5 = json.load(open(os.path.join(DATA_DIR, "p5_%s.json" % DATE), encoding="utf-8"))
OUT = _a.out or os.path.join(DATA_DIR, "稳健底仓_选股与技术诊断_%s.html" % DATE)
Q = P5.get("q") or "2026Q3"

# 数据全部来自 p5_<date>.json（screen.py 生成），本文件只做渲染

CSS = """
*{box-sizing:border-box}
body{margin:0;background:#F5F7FB;color:#0F172A;line-height:1.65;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif;
  -webkit-font-smoothing:antialiased}
.wrap{max-width:900px;margin:0 auto;padding:0 18px 56px}
.hero{background:linear-gradient(135deg,#0B2350 0%,#153F9E 48%,#2563EB 100%);color:#fff;
  padding:34px 26px 26px;border-radius:0 0 22px 22px;margin:0 -18px 22px}
.hero .k{font-size:10.5px;letter-spacing:2.2px;font-weight:700;opacity:.62;margin-bottom:7px}
.hero h1{margin:0 0 7px;font-size:24px;font-weight:800;line-height:1.32}
.hero p{margin:0;font-size:13px;opacity:.86}
.hero .meta{margin-top:14px;display:flex;flex-wrap:wrap;gap:8px}
.hero .meta span{background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.22);
  padding:4px 11px;border-radius:99px;font-size:11.5px;font-weight:600}
.k4{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin-top:16px}
.k4 div{background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.18);border-radius:10px;padding:9px 12px}
.k4 b{display:block;font-size:19px;font-weight:800}
.k4 i{font-style:normal;font-size:10.5px;opacity:.8}
h2{font-size:16px;font-weight:800;margin:26px 0 12px;padding-left:10px;border-left:3px solid #1D4ED8}
h2 small{font-weight:500;color:#64748B;font-size:11.5px;margin-left:8px}
.tblwrap{overflow-x:auto;border-radius:12px}
.tbl{width:100%;table-layout:fixed;border-collapse:collapse;background:#fff;border-radius:12px;
  overflow:hidden;box-shadow:0 1px 3px rgba(16,24,40,.06);font-size:12.5px}
.tbl col.c1{width:6%}.tbl col.c2{width:20%}.tbl col.c3{width:9%}
.tbl col.c4{width:11%}.tbl col.c5{width:13%}.tbl col.c6{width:14%}
.tbl col.c7{width:15%}.tbl col.c8{width:12%}
.tbl th{background:#EEF2FD;color:#334155;font-weight:700;padding:9px 8px;text-align:left;font-size:11.5px;white-space:nowrap}
.tbl td{padding:9px 8px;border-top:1px solid #EEF2FC;word-break:break-word}
.tbl tr:hover td{background:#FAFBFF}
.num{font-variant-numeric:tabular-nums;font-weight:700}
.pos{color:#DC2626}.neg{color:#16A34A}
.pill{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;font-weight:700;white-space:nowrap}
.p-buy{background:#FEF2F2;color:#B91C1C;border:1px solid #FBD5D5}
.p-wait{background:#FFFBEB;color:#B45309;border:1px solid #FDE68A}
.p-hold{background:#EFF6FF;color:#1D4ED8;border:1px solid #D3E0FB}
.card{background:#fff;border:1px solid #E8EDF7;border-radius:14px;padding:16px;margin-bottom:14px;
  box-shadow:0 1px 3px rgba(16,24,40,.05)}
.chead{display:flex;align-items:center;gap:9px;margin-bottom:10px;flex-wrap:wrap}
.chead .rk{width:26px;height:26px;border-radius:8px;background:#EEF2FD;color:#1D4ED8;
  display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:800;flex:none}
.chead h3{margin:0;font-size:16px;font-weight:800}
.chead h3 small{font-weight:500;color:#8A94A6;font-size:11.5px;margin-left:6px}
.chead .sc{margin-left:auto;font-size:11.5px;color:#64748B;font-weight:700}
.chead .pill{margin-left:8px}
.chart{border:1px solid #F1F5FB;border-radius:10px;overflow:hidden;margin-bottom:10px}
.chint{display:none}
.g3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}
.blk{background:#FAFBFE;border:1px solid #EDF1F8;border-radius:10px;padding:10px 11px}
.blk h4{margin:0 0 7px;font-size:11.5px;font-weight:800;color:#475569;letter-spacing:.4px}
.kv{display:flex;justify-content:space-between;font-size:12px;padding:3px 0;border-bottom:1px dashed #EDF0F6;gap:8px}
.kv:last-child{border-bottom:none}
.kv span{color:#64748B;flex:none}
.kv b{font-weight:700;font-variant-numeric:tabular-nums;text-align:right}
.judge{margin-top:10px;background:#F8FAFF;border-left:3px solid #1D4ED8;border-radius:0 8px 8px 0;
  padding:9px 12px;font-size:12.5px;color:#334155}
.judge b{color:#0F172A}
.drop{background:#FFFCFC;border:1px solid #FBD5D5;border-radius:12px;padding:14px;font-size:12px;margin-top:6px}
.drop .row{display:flex;gap:10px;padding:6px 0;border-bottom:1px dashed #F8DDDD;align-items:baseline}
.drop .row:last-child{border-bottom:none}
.drop .nm{font-weight:800;flex:none;min-width:88px}
.drop .why{color:#7F1D1D}
.foot{margin-top:24px;padding:16px;background:#fff;border:1px solid #E8EDF7;border-radius:12px;
  font-size:11.5px;color:#64748B;line-height:1.8}
.foot b{color:#DC2626}
@media(max-width:760px){
  .wrap{padding:0 12px 40px}
  .hero{padding:26px 16px 20px;margin:0 -12px 18px;border-radius:0 0 16px 16px}
  .hero h1{font-size:20px}
  .k4{grid-template-columns:repeat(2,1fr)}
  .g3{grid-template-columns:1fr}
  .tbl{font-size:11.5px;min-width:620px}
  .chart{overflow-x:auto}
  .chart svg{min-width:560px}
  .chint{display:block;font-size:10.5px;color:#A3ADBE;text-align:center;margin:-4px 0 8px}
}
"""


def load(code):
    d = json.load(open(os.path.join(KDIR, code + ".json")))
    return [dict(date=r[0], o=float(r[1]), c=float(r[2]), h=float(r[3]), l=float(r[4]), v=float(r[5])) for r in d]


def ma(v, n):
    o = [None] * len(v); s = 0.0
    for i, x in enumerate(v):
        s += x
        if i >= n: s -= v[i - n]
        if i >= n - 1: o[i] = s / n
    return o


def ema(v, n):
    k = 2.0 / (n + 1); o = [v[0]]
    for x in v[1:]: o.append(o[-1] + k * (x - o[-1]))
    return o


def ind(rows):
    c = [r["c"] for r in rows]; h = [r["h"] for r in rows]; lo = [r["l"] for r in rows]; v = [r["v"] for r in rows]
    n = len(c); i = n - 1
    ma5, ma10, ma20, ma60, ma120, ma250 = (ma(c, k) for k in (5, 10, 20, 60, 120, 250))
    e12, e26 = ema(c, 12), ema(c, 26)
    dif = [e12[j] - e26[j] for j in range(n)]; dea = ema(dif, 9)
    K = [50.0]; D = [50.0]
    for j in range(n):
        a = max(0, j - 8); hh = max(h[a:j + 1]); ll = min(lo[a:j + 1])
        rsv = 50.0 if hh == ll else (c[j] - ll) / (hh - ll) * 100
        K.append(2 / 3 * K[-1] + 1 / 3 * rsv); D.append(2 / 3 * D[-1] + 1 / 3 * K[-1])
    K, D = K[1:], D[1:]; J = 3 * K[-1] - 2 * D[-1]
    g = [max(c[j] - c[j - 1], 0) for j in range(1, n)]; lz = [max(c[j - 1] - c[j], 0) for j in range(1, n)]
    ag = sum(g[:14]) / 14; al = sum(lz[:14]) / 14
    for j in range(14, len(g)):
        ag = (ag * 13 + g[j]) / 14; al = (al * 13 + lz[j]) / 14
    rsi = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    tr = [max(h[j] - lo[j], abs(h[j] - c[j - 1]), abs(lo[j] - c[j - 1])) for j in range(n - 14, n)]
    atr = sum(tr) / 14
    hi20, lo20 = max(h[-21:-1]), min(lo[-21:-1])
    hi60, hi120, hi250 = max(h[-61:-1]), max(h[-121:-1]), max(h[-251:-1])
    vma5 = sum(v[-5:]) / 5
    return dict(cur=c[i], ma5=ma5[i], ma10=ma10[i], ma20=ma20[i], ma60=ma60[i], ma120=ma120[i],
                ma250=ma250[i], dif=dif[i], dea=dea[i], k=K[-1], d=D[-1], j=J, rsi=rsi, atr=atr,
                hi20=hi20, lo20=lo20, hi60=hi60, hi120=hi120, hi250=hi250,
                bull=(c[i] > ma20[i] > ma60[i] > ma120[i]), above=c[i] > ma20[i],
                above250=c[i] > ma250[i], vr=v[-1] / vma5 if vma5 else 1.0,
                ret1=(c[i] / c[n - 244] - 1) * 100, pos120=(c[i] - min(lo[-121:-1])) / (hi120 - min(lo[-121:-1])) * 100)


def plan(r):
    cur, atr = r["cur"], r["atr"]
    stop = max(r["lo20"] * 0.99, cur - 2 * atr)
    cands = sorted({x for x in (r["hi60"], r["hi120"], r["hi250"]) if x > cur * 1.04})
    t1 = cands[0] if cands else cur + 2.5 * atr
    t2 = cands[1] if len(cands) >= 2 else max(t1 * 1.08, cur + 3.5 * atr)
    t3 = cands[2] if len(cands) >= 3 else max(t2 * 1.08, cur + 5 * atr)
    if t2 <= t1 * 1.02: t2 = t1 * 1.08
    if t3 <= t2 * 1.02: t3 = t2 * 1.08
    near = sorted({x for x in (r["hi20"], r["hi60"], r["hi120"], r["hi250"]) if x > cur * 1.005})
    return stop, t1, t2, t3, (near[0] if near else None)


def candle(code, rows, r, stop, t1, name, bars=110):
    rows = rows[-bars:]
    cl = [x["c"] for x in rows]
    m20, m60 = ma(cl, 20), ma(cl, 60)
    hi = max(x["h"] for x in rows); lo = min(x["l"] for x in rows)
    for arr in (m20, m60):
        vs = [v for v in arr if v]
        if vs: hi = max(hi, max(vs)); lo = min(lo, min(vs))
    for lv in (stop, t1):
        if lo * 0.9 < lv < hi * 1.12: hi = max(hi, lv); lo = min(lo, lv)
    pad = (hi - lo) * 0.09 or 1
    hi += pad; lo -= pad
    X0, X1, PT, PB, VT, VB = 10, 612, 52, 240, 254, 332
    n = len(rows); w = (X1 - X0) / n
    px = lambda i: X0 + (i + 0.5) * w
    py = lambda v: PT + (hi - v) / (hi - lo) * (PB - PT)
    vmax = max(x["v"] for x in rows) or 1
    vy = lambda v: VB - (v / vmax) * (VB - VT)
    s = ['<svg viewBox="0 0 680 352" preserveAspectRatio="none" style="width:100%;height:auto;display:block">',
         '<rect width="680" height="352" fill="#fff"/>',
         '<text x="10" y="20" font-size="13" font-weight="700" fill="#0F172A">%s</text>' % name,
         '<text x="10" y="35" font-size="10.5" fill="#64748B">%s</text>' % code,
         '<text x="612" y="20" text-anchor="end" font-size="13" font-weight="700" fill="#0F172A">%.2f</text>' % r["cur"]]
    chg = (rows[-1]["c"] / rows[-2]["c"] - 1) * 100
    cc = "#DC2626" if chg >= 0 else "#16A34A"
    s.append('<text x="612" y="35" text-anchor="end" font-size="10.5" font-weight="700" fill="%s">%+.2f%%</text>' % (cc, chg))
    s.append('<g font-size="9.5" fill="#64748B"><rect x="86" y="14" width="14" height="2" fill="#2563EB"/><text x="104" y="19">MA20 %.2f</text>' % r["ma20"])
    s.append('<rect x="86" y="29" width="14" height="2" fill="#F59E0B"/><text x="104" y="34">MA60 %.2f</text></g>' % r["ma60"])
    for k in range(5):
        v = lo + (hi - lo) * k / 4; y = py(v)
        s.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#EDF1F7"/>' % (X0, y, X1, y))
        s.append('<text x="%d" y="%.1f" font-size="9" fill="#94A3B8">%.2f</text>' % (X1 + 6, y + 3, v))
    for lv, col, lab in ((stop, "#DC2626", "止损"), (t1, "#059669", "T1")):
        if lo < lv < hi:
            y = py(lv)
            s.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" stroke-dasharray="4 3" opacity=".85"/>' % (X0, y, X1, y, col))
            s.append('<text x="%d" y="%.1f" font-size="9" font-weight="700" fill="%s">%s %.2f</text>' % (X0 + 3, y - 3, col, lab, lv))
    for i, x in enumerate(rows):
        col = "#DC2626" if x["c"] >= x["o"] else "#16A34A"
        bw = max(w * 0.62, 1.6); cx = px(i)
        s.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s"/>' % (cx, py(x["h"]), cx, py(x["l"]), col))
        y1, y2 = py(max(x["o"], x["c"])), py(min(x["o"], x["c"]))
        s.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>' % (cx - bw / 2, y1, bw, max(y2 - y1, 1.1), col))
        s.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" opacity=".55"/>' % (cx - bw / 2, vy(x["v"]), bw, VB - vy(x["v"]), col))
    for arr, col in ((m20, "#2563EB"), (m60, "#F59E0B")):
        seg = ["%.1f,%.1f" % (px(i), py(v)) for i, v in enumerate(arr) if v]
        if seg: s.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="1.5" opacity=".9"/>' % (" ".join(seg), col))
    y = py(r["cur"])
    s.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#0F172A" stroke-dasharray="2 2" opacity=".45"/>' % (X0, y, X1, y))
    s.append('<text x="%d" y="%d" font-size="8" fill="#94A3B8">成交量</text>' % (X0 + 3, VT + 10))
    for idx, anc, xx in ((0, "start", X0), (n // 2, "middle", px(n // 2)), (n - 1, "end", X1)):
        d = rows[idx]["date"]
        s.append('<text x="%.1f" y="348" text-anchor="%s" font-size="9" fill="#94A3B8">%s-%s-%s</text>' % (xx, anc, d[:4], d[4:6], d[6:]))
    s.append('</svg>')
    return "".join(s)


def main():
    res = []
    for p in P5["picks"]:
        code = p["code"][-6:]
        rows = load(code)
        r = ind(rows)
        r.update({k: p.get(k) for k in ("name", "tot", "rev", "np", "ex", "roe", "pe", "pct",
                                        "dy", "mcap", "gm", "sector", "label", "cls", "judge",
                                        "entry")})
        r["code"] = code
        stop, t1, t2, t3, near = plan(r)
        r.update(stop=stop, t1=t1, t2=t2, t3=t3, near=near,
                 rr=(t1 - r["cur"]) / (r["cur"] - stop) if r["cur"] > stop else 0,
                 rows=rows)
        res.append(r)

    buy = sum(1 for r in res if r["cls"] == "buy")
    wait = sum(1 for r in res if r["cls"] == "wait")
    hold = sum(1 for r in res if r["cls"] == "hold")

    # 汇总表
    trs = []
    for i, r in enumerate(res, 1):
        nm, sec = r["name"], r["sector"] or "其他"
        lab, cls = r["label"], r["cls"]
        trs.append(
            '<tr><td class="num">%d</td><td><b>%s</b><br><span style="color:#94A3B8;font-size:10.5px">%s · %s</span></td>'
            '<td class="num">%.1f</td><td class="num">%.2f</td>'
            '<td><span class="pill p-%s">%s</span></td>'
            '<td class="num neg">%.2f<br><span style="font-size:10px;color:#94A3B8">%+.1f%%</span></td>'
            '<td class="num pos">%.2f<br><span style="font-size:10px;color:#94A3B8">%+.1f%%</span></td>'
            '<td class="num">%.1f</td></tr>' % (
                i, nm, r["code"], sec, r["tot"], r["cur"], cls, lab,
                r["stop"], (r["stop"] / r["cur"] - 1) * 100,
                r["t1"], (r["t1"] / r["cur"] - 1) * 100, r["rr"]))

    cards = []
    for i, r in enumerate(res, 1):
        nm, sec = r["name"], r["sector"] or "其他"
        lab, cls, judge, entry = r["label"], r["cls"], r["judge"], r["entry"]
        gmv = "%.1f%%" % r["gm"] if r["gm"] is not None else "—（银行）"
        gex = "%+.1f%%" % r["ex"] if r["ex"] is not None else "未取"
        gpct = "%.0f%%" % r["pct"] if r["pct"] is not None else "未取"
        cards.append("""
<div class="card">
  <div class="chead"><div class="rk">%02d</div>
    <h3>%s<small>%s · %s</small></h3>
    <span class="sc">总分 %.1f</span><span class="pill p-%s">%s</span></div>
  <div class="chart">%s</div>
  <div class="chint">← 左右滑动查看完整 K 线 →</div>
  <div class="g3">
    <div class="blk"><h4>技术面</h4>
      <div class="kv"><span>收盘</span><b>%.2f</b></div>
      <div class="kv"><span>MA20 / MA60</span><b>%.2f / %.2f</b></div>
      <div class="kv"><span>MA250（年线）</span><b>%.2f %s</b></div>
      <div class="kv"><span>均线排列</span><b>%s</b></div>
      <div class="kv"><span>MACD</span><b>%+.2f / %+.2f</b></div>
      <div class="kv"><span>KDJ (J)</span><b>%.0f / %.0f / %.0f</b></div>
      <div class="kv"><span>RSI14 / ATR</span><b>%.1f / %.2f%%</b></div>
      <div class="kv"><span>量比 / 近1年</span><b>%.2f / %+.1f%%</b></div>
    </div>
    <div class="blk"><h4>基本面（2026Q3）</h4>
      <div class="kv"><span>营收同比</span><b class="pos">%+.1f%%</b></div>
      <div class="kv"><span>归母同比</span><b class="pos">%+.1f%%</b></div>
      <div class="kv"><span>扣非同比</span><b class="%s">%s</b></div>
      <div class="kv"><span>毛利率</span><b>%s</b></div>
      <div class="kv"><span>ROE（2025加权）</span><b>%.1f%%</b></div>
      <div class="kv"><span>PE / 分位</span><b>%s</b></div>
      <div class="kv"><span>股息 / 市值</span><b>%.2f%% / %s</b></div>
      <div class="kv"><span>季报复核</span><b style="color:#047857">通过</b></div>
    </div>
    <div class="blk"><h4>进出场位</h4>
      <div class="kv"><span>信号</span><b>%s</b></div>
      <div class="kv"><span>近端压力</span><b>%s</b></div>
      <div class="kv"><span>建仓区</span><b>%s</b></div>
      <div class="kv"><span>止损</span><b class="neg">%.2f（%+.1f%%）</b></div>
      <div class="kv"><span>T1 止盈</span><b class="pos">%.2f（%+.1f%%）</b></div>
      <div class="kv"><span>T2 止盈</span><b class="pos">%.2f（%+.1f%%）</b></div>
      <div class="kv"><span>盈亏比</span><b>%.1f : 1</b></div>
      <div class="kv"><span>止损上移</span><b>T1 后 → %.2f</b></div>
    </div>
  </div>
  <div class="judge"><b>判断：</b>%s</div>
</div>""" % (i, nm, r["code"], sec, r["tot"], cls, lab,
             candle(r["code"], r["rows"], r, r["stop"], r["t1"], nm),
             r["cur"], r["ma20"], r["ma60"], r["ma250"],
             "上方" if r["above250"] else "下方",
             "多头" if r["bull"] else ("价格在上但均线未多头" if r["above"] else "均线下方"),
             r["dif"], r["dea"], r["k"], r["d"], r["j"], r["rsi"], r["atr"] / r["cur"] * 100,
             r["vr"], r["ret1"],
             r["rev"], r["np"], ("pos" if (r["ex"] or 0) >= 0 else "neg"), gex, gmv,
             r["roe"], "%.1f倍 / %s" % (r["pe"], gpct), r["dy"], r["mcap"],
             lab,
             ("%.2f（%+.1f%%）" % (r["near"], (r["near"] / r["cur"] - 1) * 100)) if r["near"] else "—（新高附近）",
             entry, r["stop"], (r["stop"] / r["cur"] - 1) * 100,
             r["t1"], (r["t1"] / r["cur"] - 1) * 100,
             r["t2"], (r["t2"] / r["cur"] - 1) * 100, r["rr"], r["t1"] * 0.97, judge))

    drops = "".join('<div class="row"><span class="nm">%s</span><span class="num" style="color:#94A3B8;flex:none">%.1f</span><span class="why">%s —— %s</span></div>' % (d["name"], d["tot"], d["why"], d["reason"]) for d in P5["dropped"]) or '<div class="row"><span class="why">今日无剔除（全部通过季报复核）</span></div>'

    html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>稳健底仓 · 选股结果与技术诊断 __D8__</title><style>__CSS__</style></head><body><div class="wrap">
<div class="hero">
  <div class="k">SCREENING RESULT &amp; TECHNICAL DIAGNOSIS</div>
  <h1>稳健底仓 · 选股结果与技术诊断</h1>
  <p>按 SOP 跑完工序 1–7：__SN__ 只财务初筛 → 回撤≤30% 入围打分 → 取 Top__TN__ → <b>季报复核剔除 __DN__ 只</b> → 最终 __N__ 只。下面逐只给技术面与进出场位。</p>
  <div class="meta"><span>数据 __D8__ 收盘</span><span>前复权日线</span><span>财务 __Q__</span><span>估值 当日快照</span></div>
  <div class="k4"><div><b>__SN__</b><i>财务初筛</i></div><div><b>__TN__</b><i>打分 Top</i></div>
  <div><b>__DN__</b><i>季报剔除</i></div><div><b>__N__</b><i>最终留用</i></div></div>
</div>

<h2>最终名单 <small>按总分降序 · 已全部通过 2026Q3 季报复核</small></h2>
<div class="tblwrap"><table class="tbl">
<colgroup><col class="c1"><col class="c2"><col class="c3"><col class="c4"><col class="c5"><col class="c6"><col class="c7"><col class="c8"></colgroup>
<thead><tr><th>#</th><th>股票</th><th>总分</th><th>现价</th><th>信号</th><th>止损</th><th>止盈 T1</th><th>盈亏比</th></tr></thead>
<tbody>__TRS__</tbody></table></div>

<h2>被季报复核剔除的 __DN__ 只 <small>打分不低，但最新季报已经恶化</small></h2>
<div class="drop">__DROPS__</div>

<h2>逐只技术诊断 <small>K 线 110 日 · 红涨绿跌 · 蓝 MA20 / 橙 MA60 / 红虚线止损 / 绿虚线 T1</small></h2>
__CARDS__

<div class="foot">
<b>说明</b>：① 总分 = 质量 25 + 低波 30 + 估值 25 + 趋势 20（低波含年化波动与最大回撤，趋势含近 1 年涨幅/月 K 阳线/年线）；② 季报复核口径为「2026Q3 营收同比 &gt; 0 且扣非同比 &gt; 0」，任一为负即剔除；③ 止损 = max(近 20 日低 ×0.99, 现价 − 2×ATR)，目标位要求距现价 ≥4%；④ 盈亏比 =（T1 − 现价）/（现价 − 止损），&lt;1 表示赔率不足，应减仓或不做。<br>
<b>边界</b>：Beta 因指数日线不完整未计算，低风险用 ATR% + 回撤替代；<b>PE 5 年分位、负债率行业中位、5 年分红、审计意见 / 质押 / 立案为本轮自动口径未取项</b>（分位缺失时按 PE 绝对值判定）；<b>信号与判断由规则引擎按固定阈值生成，非人工逐只复核</b>；全套规则尚未做历史回测。<br><br>
<span style="color:#DC2626;font-weight:700">⚠️ 本页基于通达信金融数据与本地行情整理，仅供研究参考，不构成任何投资建议。投资有风险，决策需谨慎。</span>
</div>
</div></body></html>"""
    kd = P5.get("kline_date") or DATE
    d8 = "%s-%s-%s" % (kd[:4], kd[4:6], kd[6:])
    for k, v in (("__CSS__", CSS), ("__N__", str(len(res))), ("__TRS__", "".join(trs)),
                 ("__DROPS__", drops), ("__CARDS__", "".join(cards)),
                 ("__SN__", str(P5.get("screen_n", "—"))), ("__TN__", str(P5.get("top_n", "—"))),
                 ("__DN__", str(len(P5.get("dropped") or []))), ("__D8__", d8), ("__Q__", Q)):
        html = html.replace(k, v)

    open(OUT, "w", encoding="utf-8").write(html)
    print("written", OUT, len(html), "bytes /", len(res), "只")
    for r in res:
        print("%-9s 总分%5.1f 现价%8.2f 止损%8.2f(%+5.1f%%) T1%8.2f(%+5.1f%%) RR %4.1f" % (
            r["name"], r["tot"], r["cur"], r["stop"], (r["stop"] / r["cur"] - 1) * 100,
            r["t1"], (r["t1"] / r["cur"] - 1) * 100, r["rr"]))


main()
