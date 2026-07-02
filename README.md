# 量化选股 Web 项目

基于 TickFlow/Tushare 行情和 Tushare 主力资金数据，按 `100002-v1` 算法给 A 股打分。

## 功能

- **单股评分**：输入六位股票代码，读取最近一次预计算评分，并展示近 30 个交易日评分历史与近 80 日行情。
- **市场扫描**：外部 Cron 每日触发全 A 扫描，计算并存储当日评分结果，查询时直接展示最新一次扫描的 Top 20。
- **三类结果**：优质、观望、弱势。
- **可解释明细**：返回 T、K、S、Z 及每一步计算数据。

算法确认口径见
[`docs/algorithm-clarifications.md`](docs/algorithm-clarifications.md)。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python · FastAPI · SQLAlchemy |
| 前端 | React · Vite · TypeScript |
| 数据库 | PostgreSQL（部署在 Zeabur） |
| 数据源 | TickFlow · Tushare |

## 目录结构

```
stock/
├── backend/      # FastAPI 后端
├── frontend/     # React 前端
└── README.md
```

详见各子目录 README。

## 环境要求

- Python 3.10+（系统自带 3.9 不够，需自行安装更高版本）
- Node.js 18+
- PostgreSQL 数据库（使用 Zeabur 提供的实例）

## 快速开始

### 1. 后端

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
```

编辑 `backend/.env`：

```bash
# Zeabur postgres 连接串，注意驱动用 psycopg（不是 psycopg2）
DATABASE_URL=postgresql+psycopg://用户名:密码@主机:端口/数据库名

# TickFlow API key，注册后从 https://tickflow.org 获取（以 tk_ 开头）
TICKFLOW_API_KEY=tk_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# Tushare token，用于主力资金流
TUSHARE_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# 外部 Cron 触发市场扫描时传入 X-Scan-Token
SCAN_TOKEN=change-me

ALGORITHM_VERSION=100002-v1
ALGORITHM_CONFIRMED=true
```

启动后端：

```bash
uvicorn app.main:app --reload
```

打开 <http://localhost:8000/docs> 查看 API 文档。

### 2. 前端

```bash
cd frontend
npm install
npm run dev
```

打开 <http://localhost:5173>。前端已配置 `/api` 代理到 `http://localhost:8000`，跨域免配置。

### 3. 首次准备评分数据

当前单股接口读取的是数据库中的预计算快照，不会在查询时临时全量补算。

首次使用前，至少执行下面两种方式之一：

- 触发一次最新交易日的市场扫描，生成当日全市场评分。
- 运行最近一个月回填脚本，补齐近 1 个月的历史 `factor_snapshots`。

触发市场扫描：

```bash
curl -X POST http://localhost:8000/api/scan/run \
  -H "X-Scan-Token: change-me"
```

回填最近一个月评分：

```bash
cd backend
source .venv/bin/activate
python scripts/backfill_factor_snapshots_last_month.py
```

如果未先扫描或回填，调用单股评分接口会返回“该股票暂无预计算评分，请先执行扫描或最近1个月历史回填”。

## API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/stocks/search?q=` | 搜索股票代码/名称 |
| GET | `/api/stocks/{code}/score` | 读取单股最新预计算评分 |
| POST | `/api/scan/run` | 触发每日市场扫描（需 `X-Scan-Token`） |
| GET | `/api/scan/latest?limit=20` | 读取最新一次已完成扫描的 Top 20 |
| GET | `/api/scan/runs` | 扫描历史 |

## 数据源

- 单股页面行情展示：Tushare 对齐后的前复权日 K。
- 市场扫描行情：Tushare `daily` + `adj_factor` 批量前复权。
- 搜索接口：支持 6 位代码、Tushare 代码和中文名称模糊搜索。
- 主力资金：Tushare `moneyflow`，近约180个自然日。
