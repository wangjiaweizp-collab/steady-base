# 数据字段与接口对照

## 1. 输入

### 1.1 本地日线 `data/kline/<6位代码>.json`
- 前复权日线，每根：`[ "YYYYMMDD", 开, 收, 高, 低, 量(手) ]`，升序。
- 用途：`score.py` 算波动/回撤/均线/MACD/KDJ/RSI/ATR/目标位；`report.py` 画 K 线；`advice.py` 算当日涨跌幅/量比。
- 至少 260 根才能算指标（`stats()` 返回 None → 记入覆盖缺口）。
- 全市场建议覆盖 ≥95%；缺测的票在 `score.py` 的「K线覆盖率」里会直接打印，不要当空气。

### 1.2 财务初筛 `screen_<date>.csv`（`screen.py` 生成，可手工准备）
| 列 | 含义 | 备注 |
|---|---|---|
| `code` | `sh600919` / `sz000333` | 带市场前缀 |
| `name` | 简称 | — |
| `mcap` | 总市值（亿） | >100 |
| `roe` | 最新年报加权 ROE（%） | ≥12 且连续 5 年 |
| `rev3` | 3 年营收 CAGR（%） | >0 |
| `np3` | 3 年净利 CAGR（%） | >0 |
| `pe` | PE(TTM) | 0<PE<30 |

### 1.3 可选估值分位 `pe_pct.json`（`score.py --pct`）
`{ "600926": 68.8, "000333": 89.7, ... }`（键为 6 位代码或带前缀均可）。
命中率断言：0 命中 → 直接拒跑；<80% 命中 → 告警、未命中退 PE 代理。

### 1.4 当日市场 `market_<date>.json`（`advice.py --market`，人工整理，schema 详见 `advice-rubric.md`）
`date / mood / zt / dt / zb / advancers / decliners / amount_yi / indices / hot_themes / hot_stocks / notes`

## 2. 中间产物 `sop_result.json`（`score.py --out`）

列表，每只：
`code, name, sector, tot, cur, stop, t1, t2, t3, rr, mode, near, ma20, ma60, bull, above, hi20, roe, pe, vol, dd, up, ret1, rsi, j, dif, dea`

- `mode`：突破 / 多头 / 回踩 / 偏弱
- `near`：现价上方最近压力位（无则 null）
- `rr`：现价盈亏比
- `bull`：多头排列；`above`：现价 > MA20

## 3. 最终产物 `p5_<date>.json`

```jsonc
{
  "date": "20261221",
  "q": "2026Q3",           // 季报复核所用报告期
  "screen_n": 96,          // 财务初筛通过数
  "top_n": 24,             // 打分取 Top N
  "final_n": 19,           // 季报复核后留用数
  "kline_date": "20261221",// 实际 K 线交易日（必须等于目标日；不一致要提示）
  "rule": "信号与判断由规则引擎生成，非人工逐只复核",
  "picks": [               // 季报复核留用（含三档信号）
    {
      "code": "sh603195", "name": "公牛集团", "sector": "家居用品",
      "tot": 65.3, "cur": 42.23, "stop": 40.40, "t1": 44.12, "t2": 45.3, "t3": 48.92,
      "rr": 1.03, "mode": "回踩", "near": 44.12,
      "ma20": 41.95, "ma60": 38.1, "bull": true, "above": true, "hi20": 44.9,
      "roe": 24.91, "pe": 19.41, "vol": 21.3, "dd": -18.2, "up": 8, "ret1": 12.4,
      "rsi": 58.2, "j": 0.6, "dif": 0.21, "dea": 0.35,
      "rev": 0.2, "np": -4.96, "ex": null, "pct": null, "dy": 2.1, "gm": 38.2, "mcap": 810,
      "label": "回踩买入", "cls": "buy",
      "entry": "MA20 41.95 附近分批（现价 +0.7%）",
      "judge": "Q3 营收 +0.2%、归母 -5.0%、扣非 未取 ……",
      "day_chg": -0.71, "day_vr": 0.90   // 可选：advice/示例用；有 --kline-dir 时以日线重算
    }
  ],
  "dropped": [             // 被季报复核剔除
    {"name": "海尔智家", "code": "sh600690", "tot": 62.3,
     "why": "营收 -5.2% / 扣非 未取", "reason": "季报恶化，剔除"}
  ]
}
```

- `cls` 与 `label` 一一对应：`buy`=回踩买入，`hold`=持有不追，`wait`=等待企稳。
- `np` 为 Q3 归母同比（%），`ex` 为 Q3 扣非 EPS 同比（%），`rev` 为 Q3 营收同比（%）；**`ex`/`pct` 常为 null（未取）**。
- 关键：`judge` 是规则拼接的说明文本，不是人工结论；汇报时只用其中数字，不要过度演绎。

## 4. 数据接口（`screen.py`）

| 数据 | 接口 | 说明 |
|---|---|---|
| 全市场快照 | `https://qt.gtimg.cn/q=sh600919,sz000333,...` | GBK，60 只一批；字段 `f[3]=现价, f[39]=PE, f[45]=总市值(亿), f[1]=名称, f[2]=代码` |
| 东财业绩报表 | `https://datacenter-web.eastmoney.com/api/data/v1/get`，`reportName=RPT_LICO_FN_CPD` | 500 条/页并发；列：`TOTAL_OPERATE_INCOME / PARENT_NETPROFIT / DEDUCT_BASIC_EPS / WEIGHTAVG_ROE / YSTZ / SJLTZ / XSMLL / ZXGXL / MGJYXJJE / BOARD_NAME` |
| 报告期 | 年报 `2021-12-31 … 2025-12-31`；三季报 `2025-09-30` 与 `2026-09-30` | 跨年使用时需同步改 `ANN` / `Q3` 常量 |

## 5. 缺测与口径清单（必须向用户如实说明）

| 项 | 现状 |
|---|---|
| PE 5 年分位 | 自动链路未取 → 用 PE 绝对值代理（`pct=null`）；可用 `--pct` 传入 |
| 负债率（行业中位） | 未取（银行看不良率/拨备，不适用） |
| 连续 5 年分红 / 股利支付率 | 未取（字段 `dy` 只是占位，不为筛选条件） |
| 审计意见 / 质押 / 立案 | 接口不可得 → 人工复核项 |
| Beta | 未算，低风险用 ATR% + 回撤 + 波动率替代 |
| 历史回测 | **未做** —— 年化/胜率/换手率均空白 |
| 行业映射（同行业 ≤2） | `score.py --final` 才有；映射表覆盖有限，未映射归「其他」 |
