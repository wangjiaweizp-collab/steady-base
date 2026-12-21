# -*- coding: utf-8 -*-
"""稳健底仓 · 工序 0–6 全链（取数 → 财务初筛 → 打分 → 季报复核 → 信号）。

整理自「稳健底仓」SOP v1.0 生产脚本 make_p5.py，供 skill `steady-base` 使用。

用法：
  python screen.py --date 20261221 --kline-dir /path/to/data/kline --out-dir ./steady_base_data
链路：腾讯全市场快照（现价/总市值/PE）
      + 东财业绩报表（5 个年报 2021–2025 + 两个三季报 2025Q3/2026Q3）
      → 财务初筛 → <out>/screen_<date>.csv
      → score.py（回撤入围 + 四维打分 + 排序 + 进出场位）→ <out>/sop_result.json
      → 季报复核剔除（营收同比>0 且 扣非同比>0）
      → 三档信号（回踩买入 / 持有不追 / 等待企稳）
      → <out>/p5_<date>.json
      → report.py 渲染 HTML → <out>/稳健底仓_选股与技术诊断_<date>.html

口径声明（与人工 SOP 的差异，报告内同步标注）：
  ✔ 市值>100亿 / 主板非ST / 连续5年 ROE≥12 / 3年营收·净利 CAGR>0 / 0<PE<30
  ✔ 回撤≤30% 入围、多因子 Top、季报复核（营收同比>0 且扣非同比>0）
  ✘ PE 5年分位、负债率<行业中位、5年分红、质押/审计意见 → 接口不可得，标未取/人工复核
"""
import argparse, csv, json, os, sys, subprocess, datetime, time
from concurrent.futures import ThreadPoolExecutor

import requests

SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def resolve_kline_dir(explicit=None):
    """定位本地 K 线目录：--kline-dir > STEADY_BASE_KLINE_DIR > 常见相对路径。"""
    cands = [
        explicit,
        os.environ.get("STEADY_BASE_KLINE_DIR"),
        os.path.join(os.getcwd(), "data", "kline"),
        os.path.join(os.getcwd(), "steady_base_data", "data", "kline"),
        os.path.abspath(os.path.join(os.getcwd(), "三板分歧日回测", "data", "kline")),
        os.path.abspath(os.path.join(SCRIPTS, "..", "三板分歧日回测", "data", "kline")),
        os.path.abspath(os.path.join(SCRIPTS, "..", "..", "三板分歧日回测", "data", "kline")),
    ]
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return explicit or ""


KDIR = resolve_kline_dir()
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
      'Referer': 'https://quote.eastmoney.com/'}
TX = 'https://qt.gtimg.cn/q='
RPT = 'https://datacenter-web.eastmoney.com/api/data/v1/get'

# 需要的报告期：5 个年报（ROE 连续性 + 3年CAGR）+ 两个三季报（季报复核同比）
ANN = ['2021-12-31', '2022-12-31', '2023-12-31', '2024-12-31', '2025-12-31']
Q3 = ['2025-09-30', '2026-09-30']
COLS = ('SECURITY_CODE,SECURITY_NAME_ABBR,SECUCODE,REPORTDATE,TOTAL_OPERATE_INCOME,'
        'PARENT_NETPROFIT,DEDUCT_BASIC_EPS,WEIGHTAVG_ROE,YSTZ,SJLTZ,XSMLL,MGJYXJJE,ZXGXL,BOARD_NAME')


def _get(url, params, tries=4):
    """带退避重试；失败返回 {} —— 但调用方必须自己校验条数，缺测不得当「0 只」用。"""
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=25)
            if r.status_code == 200:
                return r.json()
        except Exception:
            time.sleep(0.8 * (i + 1))
    return {}


def snapshot():
    """全市场快照（腾讯批量）：现价 / 总市值 / PE(TTM)。
    代码全集取自本地 K 线目录（每日由 sanban update_kline 补齐），不再依赖东财 clist。"""
    codes = sorted(f[:-5] for f in os.listdir(KDIR) if f.endswith('.json'))
    out = {}

    def one(batch):
        q = ','.join(('sh' if c.startswith('6') else 'sz') + c for c in batch)
        try:
            r = requests.get(TX + q, headers=UA, timeout=20)
            r.encoding = 'gbk'
            return r.text
        except Exception:
            return ''

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=6) as ex:
        for txt in ex.map(one, [codes[i:i + 60] for i in range(0, len(codes), 60)]):
            for line in txt.split(';'):
                if '="' not in line:
                    continue
                f = line.split('="', 1)[1].rstrip('"').split('~')
                if len(f) < 46:
                    continue
                mc = num(f[45])
                out[f[2]] = dict(price=num(f[3]), pe=num(f[39]),
                                 mcap=mc * 1e8 if mc else None,  # 亿 → 元
                                 name=f[1], sector='')
    if len(out) < 3000:
        raise RuntimeError('全市场快照取数不全（%d 只），拒绝继续（缺测不等于 0 只）' % len(out))
    return out


def _pages(rpt_date):
    """拉一个报告期的全市场业绩报表（分页并发）。"""
    def one(pn):
        d = _get(RPT, {'reportName': 'RPT_LICO_FN_CPD', 'columns': COLS,
                       'filter': "(REPORTDATE='%s')" % rpt_date,
                       'pageNumber': pn, 'pageSize': 500,
                       'sortColumns': 'SECURITY_CODE', 'sortTypes': 1})
        return ((d.get('result') or {}).get('data')) or []
    first = one(1)
    if not first:
        return rpt_date, []
    total = _get(RPT, {'reportName': 'RPT_LICO_FN_CPD', 'columns': 'SECURITY_CODE',
                       'filter': "(REPORTDATE='%s')" % rpt_date, 'pageNumber': 1, 'pageSize': 1})
    cnt = ((total.get('result') or {}).get('count')) or len(first)
    pages = max(1, -(-cnt // 500))
    rows = list(first)
    with ThreadPoolExecutor(max_workers=8) as ex:
        for part in ex.map(one, range(2, pages + 1)):
            rows.extend(part)
    return rpt_date, rows


def reports():
    """返回 {报告期: {6位代码: 行}}，只保留沪深A股。"""
    out = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for d, rows in ex.map(_pages, ANN + Q3):
            m = {}
            for r in rows:
                sc = (r.get('SECUCODE') or '')
                if not (sc.endswith('.SH') or sc.endswith('.SZ')):
                    continue
                c = r.get('SECURITY_CODE')
                if not c or not (c.startswith('60') or c.startswith('00')):
                    continue
                m[c] = r
            out[d] = m
            if len(m) < 2500:
                raise RuntimeError('报告期 %s 只取到 %d 只主板，缺测，拒绝继续' % (d, len(m)))
            print('  报告期 %s: %d 只主板A股' % (d, len(m)))
    return out


def cagr(a, b, years):
    """a→b 的复合增速（%）；a<=0 时按线性差处理并返回 None 表示不可算。"""
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return None
    if a <= 0 or b <= 0:
        return None
    return ((b / a) ** (1.0 / years) - 1) * 100


def screen(date):
    print('工序0 取数：快照 + 年报/季报')
    snap = snapshot()
    reps = reports()
    ann = {d: m for d, m in reps.items() if d in ANN}
    q = {d: m for d, m in reps.items() if d in Q3}

    rows = []
    for code, s in snap.items():
        if not (code.startswith('60') or code.startswith('00')):
            continue
        nm = s.get('name') or ''
        if 'ST' in nm.upper() or '退' in nm:
            continue
        mcap = s.get('mcap')
        pe = s.get('pe')
        if not mcap or mcap / 1e8 <= 100:
            continue
        if pe in (None, '-') or not (0 < float(pe) < 30):
            continue
        # 连续 5 年 ROE ≥ 12（年报加权口径）
        roes = []
        for d in ANN:
            r = ann.get(d, {}).get(code)
            if not r or r.get('WEIGHTAVG_ROE') is None:
                roes = []
                break
            roes.append(float(r['WEIGHTAVG_ROE']))
        if len(roes) != 5 or min(roes) < 12:
            continue
        r25, r22 = ann['2025-12-31'][code], ann['2022-12-31'][code]
        rev3 = cagr(r22.get('TOTAL_OPERATE_INCOME'), r25.get('TOTAL_OPERATE_INCOME'), 3)
        np3 = cagr(r22.get('PARENT_NETPROFIT'), r25.get('PARENT_NETPROFIT'), 3)
        if rev3 is None or np3 is None or rev3 <= 0 or np3 <= 0:
            continue
        # 季报复核字段（2026Q3 营收/归母同比 + 扣非EPS同比）
        c3 = q.get('2026-09-30', {}).get(code) or {}
        c3p = q.get('2025-09-30', {}).get(code) or {}
        ex = None
        if c3.get('DEDUCT_BASIC_EPS') and c3p.get('DEDUCT_BASIC_EPS'):
            a, b = float(c3p['DEDUCT_BASIC_EPS']), float(c3['DEDUCT_BASIC_EPS'])
            ex = (b / a - 1) * 100 if a != 0 else None
        rows.append(dict(code=code, name=nm, sector=(r25.get('BOARD_NAME') or '').strip(),
                         mcap=mcap / 1e8, roe=roes[-1], rev3=rev3, np3=np3, pe=float(pe),
                         rev_yoy=c3.get('YSTZ'), np_yoy=c3.get('SJLTZ'), ex_yoy=ex,
                         gm=c3.get('XSMLL', r25.get('XSMLL')),
                         dy=r25.get('ZXGXL'), kyfz=r25.get('MGJYXJJE'),
                         pe_pct=None, price=s.get('price')))
    # MCG 现金流含量（每股经营现金流 / 每股收益）——仅作参考列，不参与一票否决
    rows.sort(key=lambda x: x['code'])
    print('工序1 财务初筛: %d 只（主板·市值>100亿·连续5年ROE≥12·3年双CAGR>0·0<PE<30）' % len(rows))
    return rows


def main():
    ap = argparse.ArgumentParser(description="稳健底仓 工序0–6：取数 / 财务初筛 / 打分 / 季报复核 / 信号")
    ap.add_argument('--date')
    ap.add_argument('--kline-dir', help='本地日线目录（data/kline/*.json）')
    ap.add_argument('--out-dir', help='输出目录（默认 $STEADY_BASE_OUT 或 ./steady_base_data）')
    ap.add_argument('--top', type=int, default=24)
    ap.add_argument('--no-report', action='store_true', help='只产出 json/csv，不渲染 HTML')
    ap.add_argument('--report-out', help='HTML 报告输出路径')
    a = ap.parse_args()
    date = a.date or datetime.date.today().strftime('%Y%m%d')

    global KDIR
    if a.kline_dir:
        KDIR = resolve_kline_dir(a.kline_dir)
    if not KDIR or not os.path.isdir(KDIR):
        print('FAIL 未找到 K 线目录，请用 --kline-dir 指定 data/kline')
        return 1
    work = os.path.abspath(a.out_dir or os.environ.get('STEADY_BASE_OUT')
                           or os.path.join(os.getcwd(), 'steady_base_data'))
    os.makedirs(work, exist_ok=True)

    try:
        rows = screen(date)
    except RuntimeError as e:
        print('FAIL %s' % e)
        return 1
    if len(rows) < 20:
        print('FAIL 初筛仅 %d 只，链路异常，不做后续' % len(rows))
        return 1

    csvp = os.path.join(work, 'screen_%s.csv' % date)
    with open(csvp, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['code', 'name', 'mcap', 'roe', 'rev3', 'np3', 'pe'])
        for r in rows:
            pre = 'sh' if r['code'].startswith('6') else 'sz'
            w.writerow([pre + r['code'], r['name'], '%.2f' % r['mcap'], '%.2f' % r['roe'],
                        '%.4f' % r['rev3'], '%.4f' % r['np3'], '%.2f' % r['pe']])
    print('  → %s' % csvp)

    print('工序3–5 技术面与打分（score.py）')
    sop_path = os.path.join(work, 'sop_result.json')
    rc = subprocess.run([sys.executable, '-u', os.path.join(SCRIPTS, 'score.py'),
                         '--csv', csvp, '--top', str(a.top),
                         '--kline-dir', KDIR, '--out', sop_path], cwd=work).returncode
    if rc != 0:
        print('FAIL score.py rc=%d' % rc)
        return 1
    sop = json.load(open(sop_path, encoding='utf-8'))
    fin = {r['code']: r for r in rows}

    # 季报复核：营收同比>0 且 扣非同比>0（扣非不可算则只判营收，并标注）
    keep, dropped = [], []
    for s in sop:
        f = fin.get(s['code'][-6:]) or {}
        rev, ex = f.get('rev_yoy'), f.get('ex_yoy')
        ok = (rev is not None and rev > 0) and (ex is None or ex > 0)
        if ok:
            s.update(fin_fields(f))
            keep.append(s)
        else:
            dropped.append(dict(name=s['name'], code=s['code'], tot=s['tot'],
                                why='营收 %+.1f%% / 扣非 %s' % (rev if rev is not None else 0,
                                                             '%+.1f%%' % ex if ex is not None else '未取'),
                                reason='季报恶化，剔除'))
    print('工序6 季报复核: 留用 %d / 剔除 %d' % (len(keep), len(dropped)))
    for s in keep:
        s.update(signal(s))

    # K 线实际日期（sanban 的 update_kline 已补当日；缺失时如实标注）
    kd = date
    try:
        ks = json.load(open(os.path.join(KDIR, keep[0]['code'][-6:] + '.json'), encoding='utf-8'))
        kd = ks[-1][0]
    except Exception:
        pass

    p5 = dict(date=date, q='2026Q3', screen_n=len(rows), top_n=len(sop),
              final_n=len(keep), picks=keep, dropped=dropped, kline_date=kd,
              rule='信号与判断由规则引擎生成，非人工逐只复核')
    jp = os.path.join(work, 'p5_%s.json' % date)
    json.dump(p5, open(jp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('  → %s' % jp)

    if a.no_report:
        return 0
    print('工序7 渲染报告（report.py）')
    rep_out = a.report_out or os.path.join(work, '稳健底仓_选股与技术诊断_%s.html' % date)
    rc = subprocess.run([sys.executable, '-u', os.path.join(SCRIPTS, 'report.py'),
                         '--date', date, '--data-dir', work,
                         '--kline-dir', KDIR, '--out', rep_out], cwd=work).returncode
    return rc


def fin_fields(f):
    return dict(rev=f.get('rev_yoy'), np=f.get('np_yoy'), ex=f.get('ex_yoy'),
                roe=f.get('roe'), pe=f.get('pe'), pct=f.get('pe_pct'),
                dy=f.get('dy'), gm=f.get('gm'), sector=f.get('sector'),
                mcap=('{:,}亿'.format(int(round(f['mcap']))) if f.get('mcap') else '—'))


def signal(s):
    """规则化信号（buy/hold/wait）。买入只有一条路：多头排列 + 回踩到 MA20 附近（±2%）。
    改阈值只改这里，全量重跑即生效。"""
    cur, rr, j = s['cur'], s['rr'], s['j']
    ma20 = s.get('ma20') or cur
    bull = bool(s.get('bull'))
    dist = cur / ma20 - 1
    if bull and -0.02 <= dist <= 0.02:
        lab, cls = '回踩买入', 'buy'
        entry = 'MA20 %.2f 附近分批（现价 %+.1f%%）' % (ma20, dist * 100)
    elif bull:
        lab, cls = '持有不追', 'hold'
        entry = '回踩 MA20 %.2f（%+.1f%%）再加' % (ma20, dist * 100)
    else:
        lab, cls = '等待企稳', 'wait'
        entry = '站回 MA20 %.2f（%+.1f%%）再看' % (ma20, dist * 100)
    macd = '零轴上' if s['dif'] > 0 else '零轴下'
    cross = '金叉' if s['dif'] > s['dea'] else '死叉'
    jd = ('J %.0f' % j) + ('（超买）' if j > 90 else '（超卖）' if j < 20 else '')
    shape = ('多头排列且贴 MA20' if cls == 'buy'
             else '多头排列但偏离 MA20 %+.1f%%' % (dist * 100) if bull else '均线未多头')
    near = s.get('near')
    nearp = ('距近端压力 %+.1f%%' % ((near / cur - 1) * 100)) if near else '已在新高附近'
    judge = ('Q3 营收 %+.0f%%、归母 %+.0f%%、扣非 %s，ROE %.1f%%，PE %.1f 倍'
             '（5年分位未取，按绝对值判）；%s、MACD %s%s，%s，%s，盈亏比 %.1f。' % (
                 s['rev'] or 0, s['np'] or 0,
                 '%+.0f%%' % s['ex'] if s.get('ex') is not None else '未取',
                 s['roe'], s['pe'], shape, macd, cross, jd, nearp, rr))
    return dict(label=lab, cls=cls, entry=entry, judge=judge)


if __name__ == '__main__':
    sys.exit(main())
