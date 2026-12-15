# 推荐绩效统计 · 实现规格（最终口径）

> 状态：需求口径已确认，进入实现设计。
> 前提：在现有 `stock` 项目内新增模块，Web 单用户使用；评估 100002 / 100003 / 100004 产生的推荐信号。
> 统计范围：完整实现，包含收益、胜率、盈亏比、Newey-West t/p、分层聚合与 α* 对比。

## 1. 最终口径

| 项目 | 口径 |
|---|---|
| 评估对象 | 100002 / 100003 / 100004 |
| 推荐类型 | 只算买入 / 开仓 |
| 事件时点 | 以扫描发布时点为准；所有算法信号均为收盘后生成 |
| 入场价 | **下一交易日开盘价**（前复权/后复权保持一致即可） |
| 同股同日 | 同一算法内合并为一条；跨算法保留多条 |
| 收益窗口 | 2 / 3 / 5 / 10 / 15 / 20 / 30 / 60 个交易日 |
| 窗口起点 | **从入场日算**：入场日记为第 0 天，期末为入场后第 N 个交易日收盘 |
| 收益口径 | 毛收益，不扣费率、不扣滑点 |
| 停牌 / 退市 | 窗口内无有效行情 → 无效；保留事件记录，不进入统计 |
| 窗口未到期 | 待定；保留记录，不进入统计 |
| 基准 / 超额 | 不做 |
| T / K / S | 从所有扫描列表移除（含 Top20）；单股详情保留 |
| 统计汇总 | 完整实现：均值、胜率、盈亏比、NW t/p、α* |

## 2. 算法与信号标签

采用「算法 + 信号类型」两级标签：

| 算法 | 信号类型 | 触发条件 |
|---|---|---|
| 100002 | 优质 | `grade == "quality"`，只取首次进入和重新进入 |
| 100003 | 买入触发 | `macd_buy_triggered_today == True` |
| 100003 | 红色拐点 | `macd_turning_up == True` |
| 100003 | 双重信号 | 上述两者同时为 True；同股同日只保留这一条 |
| 100004 | 首次建仓 | `StrategySignal.action == "open"` |
| 100004 | 加仓 | `StrategySignal.action == "add"` |
| 100004+100003 | 均线多头+MACD红箭头 | 100004 `open` 且 100003「双重信号」同日同股；作为**筛选标签**，不新增第三条事件 |

说明：

- `macd_buy_active` 是持续状态，不作为新事件。
- 100002 的“首次进入 / 重新进入”：
  - 当日优质、前一有效扫描日不是优质 → 首次进入；
  - 当日优质、前一日也是优质 → 不产生新事件；
  - 离开优质后再次进入 → 重新进入，产生新事件。
- 跨算法同日同股保留三条（100002 / 100003 / 100004 各一条），便于横向比较。
- “均线多头+MACD红箭头”是跨算法组合标签，只在两条原始事件上打标，避免重复计数。

## 3. 数据来源

复用现有表：

| 数据 | 来源 |
|---|---|
| 扫描记录 | `scan_runs` |
| 全市场评分 / MACD 标记 | `scan_results` |
| 100004 策略信号 | `strategy_signals` |
| 日线行情 | `daily_bars`，缺失时用 Tushare 补齐 |
| 交易日历 | Tushare `trade_cal` |

历史推荐不需要重新回放算法：直接读取客户已有的每日扫描结果。当前本地库只有 2026-12-11 一次扫描，开发验收需要客户提供脱敏样本（schema 不变）。

需要确认的数据覆盖：

1. 历史扫描从哪天开始。
2. 旧扫描是否包含 MACD 字段（迁移 0006–0008 之后）。
3. 旧扫描是否包含 100004 策略信号（迁移 0009 之后）。

## 4. 事件生成规则

对每个 `scan_run` 的 `trade_date`：

1. 读取该日 `scan_results` 和 `strategy_signals`。
2. 生成 100002 优质事件（按首次/重新进入规则）。
3. 生成 100003 事件（买入触发 / 红色拐点 / 双重信号，同股同日去重）。
4. 生成 100004 事件（open / add）。
5. 对同日同股同时存在 100004 `open` 与 100003 `双重信号` 的，给两条事件打 `composite=true` 标签。
6. 事件唯一键：`(algorithm, signal_type, stock_code, trade_date)`。

事件字段：

```text
event_id            # 由上述唯一键派生，便于稳定引用
algorithm           # 100002 / 100003 / 100004
signal_type         # 优质 / 买入触发 / 红色拐点 / 双重信号 / 首次建仓 / 加仓
stock_code
stock_name
trade_date          # 扫描日 / 推荐日
entry_date          # 下一交易日
entry_price         # 下一交易日开盘价
composite           # 是否属于“均线多头+MACD红箭头”组合
```

## 5. 收益与有效性

对每个事件、每个窗口 N：

```text
entry_index = 交易日历中 entry_date 的序号
end_index   = entry_index + N
end_price   = 第 end_index 个交易日的收盘价
return_N    = end_price / entry_price - 1
```

判定：

| 状态 | 条件 |
|---|---|
| 有效 `valid` | 入场日及窗口内每个交易日都有有效行情 |
| 待定 `pending` | `end_index` 超过最新交易日 |
| 无效 `invalid` | 入场日无开盘价，或窗口内停牌/退市/缺数据 |
| 入场异常 `entry_invalid` | 次日停牌、无开盘价；保留事件但标记无效 |

补充：

- 使用前复权（或统一后复权）价格；同一事件内保持同一复权口径。
- 收盘价、开盘价都从同一复权序列取。
- 窗口 N 从入场日算，入场日为第 0 天。
- 60 日窗口对近期事件必然待定，页面显示“待定”，不参与统计。

## 6. 统计公式

对每个分组 `G = (algorithm, signal_type, N)`：

```text
n        = 有效事件数
Rbar     = mean(return_N)
胜率 W    = count(return_N > 0) / n
盈亏比 PL = mean(return_N > 0) / abs(mean(return_N < 0))
```

重叠度：

```text
rho_ij = |[entry_i, entry_i + N] ∩ [entry_j, entry_j + N]| / N
rho_N  = median(rho_ij)，只对 |entry_i - entry_j| < N 的候选对计算
L_N    = max(1, ceil(rho_N * N))
L_N    = min(L_N, n - 1)
```

Newey-West：

```text
gamma(l) = (1/n) * sum_{k=1}^{n-l} (R_(k)-Rbar)(R_(k+l)-Rbar)
Omega    = gamma(0) + 2 * sum_{l=1}^{L_N} (1 - l/(L_N+1)) * gamma(l)
t        = Rbar / sqrt(Omega / n)
p        = 2 * (1 - Phi(|t|))
```

其中收益序列按 `entry_date` 升序排列；`Phi` 用 `math.erf` 实现。

分层聚合：

- 主分组：算法 × 信号类型 × 窗口。
- 组合筛选：`composite=true` 可作为额外筛选，不重复计入总量。
- 最小样本：`n < 20` 的分组只输出描述统计，不输出 t/p，不进入 α*。

α*：

```text
alpha_star = (1/|G|) * sum_{G} 1[p_G < alpha_0]
```

- 只统计 `n >= 20` 的分组。
- 组间等权。
- `alpha_0` 默认 0.05，可配置。

## 7. API 设计

### `GET /api/recommendations/summary`

参数：

```text
start_date, end_date, algorithm, signal_type, composite, alpha=0.05
```

返回：

```json
{
  "event_count": 0,
  "valid_count": 0,
  "pending_count": 0,
  "invalid_count": 0,
  "groups": [
    {
      "algorithm": "100002",
      "signal_type": "优质",
      "window": 3,
      "n": 0,
      "mean_return": 0,
      "win_rate": 0,
      "profit_loss_ratio": null,
      "lag": 0,
      "t_stat": null,
      "p_value": null,
      "significant": false
    }
  ],
  "alpha_star_iid": null,
  "alpha_star_nw": null,
  "delta_alpha": null
}
```

### `GET /api/recommendations/events`

参数：

```text
start_date, end_date, algorithm, signal_type, status, limit, offset
```

返回事件列表 + 各窗口收益与状态，供明细表使用。

### `GET /api/recommendations/events/{event_id}`

返回单事件完整中间量：入场价、期末价、各窗口收益、重叠对象、状态原因。

## 8. 页面设计

`/scan` 拆成两个 Tab：

### Tab 1：今日信号

- 保留现有算法区块。
- 去掉 T / K / S。
- 列：股票、信号、评分、入场价（次日开盘）、状态。
- 不直接展示 8 个收益列。

### Tab 2：推荐绩效

```text
[日期范围] [算法] [信号类型] [窗口] [只看组合]

汇总卡片：推荐数 / 有效 / 待定 / 无效 / 平均收益 / 胜率 / 盈亏比

算法对比表：
算法 | 信号 | N | 样本 | 平均收益 | 胜率 | 盈亏比 | L | t | p | 显著

明细表：
日期 | 算法 | 信号 | 股票 | 入场日 | 入场价 | 2日 | 3日 | 5日 | 10日 | 15日 | 20日 | 30日 | 60日 | 状态
```

- 正收益红色、负收益绿色（A 股习惯）。
- 收益保留 2 位小数。
- 待定/无效显示 `--`，状态列说明原因。
- 点击明细行打开事件详情抽屉。

## 9. 测试与验收

单元测试：

1. 100002 首次进入 / 连续优质 / 重新进入。
2. 100003 单信号与双重信号去重。
3. 100004 open / add。
4. 同日同股跨算法保留三条。
5. 次日开盘入场、N 日从入场日算。
6. 停牌、退市、待定判定。
7. 重叠比例与自适应滞后期。
8. NW 方差 / t / p 与手算或 statsmodels 对照。
9. 胜率、盈亏比、α*。
10. API 与页面字段。

验收数据：

- 客户历史扫描的脱敏样本（至少包含若干连续交易日）。
- 1–2 个手算事件，核对入场价、各窗口收益、t/p。

## 10. 实施顺序

1. 纯统计引擎 + 单元测试（不依赖数据库）。
2. 事件生成服务（读取 scan_results / strategy_signals）。
3. API。
4. 前端 Tab 重排、移除 T/K/S、绩效页。
5. 用客户样本验收，补 NW/α* 对照。
