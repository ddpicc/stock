# 后端 (FastAPI)

基于 TickFlow 和 Tushare 的量化评分 API 服务。

## 目录

```
app/
├── main.py              # FastAPI 入口
├── config.py            # 环境变量配置
├── database.py          # SQLAlchemy engine/session
├── models.py            # ORM 模型
├── schemas.py           # Pydantic 模型
├── deps.py              # 数据库依赖
├── api/                 # 路由层
│   └── stocks.py        # 单股查询 / 搜索
├── services/            # 业务层
│   ├── tickflow_client.py  # TickFlow SDK 封装（行情 / 标的）
│   ├── tushare_client.py   # Tushare 股票列表 / 资金流 / 批量行情
│   ├── factor.py        # 评分应用服务
│   ├── scanner.py       # 市场扫描
└── algorithm/           # 100002-v1 纯算法
```

## 本地开发

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # 修改 DATABASE_URL / TICKFLOW_API_KEY / TUSHARE_TOKEN / SCAN_TOKEN
alembic upgrade head
uvicorn app.main:app --reload
```

打开 <http://localhost:8000/docs> 查看 Swagger 文档。

生产部署时不要写死 `8000`。容器环境应监听平台注入的 `PORT`；本仓库的
Dockerfile 默认以 `PORT` 启动，并回退到 `8080`。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/stocks/search?q=` | 搜索股票（代码/名称） |
| GET | `/api/stocks/{code}/score` | 读取单股最新预计算评分 |
| POST | `/api/scan/run` | 触发每日市场扫描（需 `X-Scan-Token`） |
| GET | `/api/scan/latest?limit=20` | 读取最新一次已完成扫描的 Top 20 |
| GET | `/api/scan/runs` | 扫描历史 |

## 运行顺序

后端启动后，首次使用前应先准备评分数据：

1. 触发一次市场扫描，计算并存储最新交易日的全市场评分。
2. 或运行最近一个月回填脚本，补齐历史 `factor_snapshots`。

触发扫描：

```bash
curl -X POST http://localhost:8000/api/scan/run \
  -H "X-Scan-Token: change-me"
```

回填最近一个月评分：

```bash
python scripts/backfill_factor_snapshots_last_month.py
```

说明：

- `/api/scan/run` 会执行全市场扫描，并把结果写入 `scan_runs`、`scan_results` 和 `factor_snapshots`。
- `/api/scan/latest` 查询时直接读取最近一次已完成扫描的入库结果，不会再次计算。
- `/api/stocks/{code}/score` 读取 `factor_snapshots` 中该股票最新快照；如果没有快照，会提示先执行扫描或历史回填。

## 算法状态

评分引擎位于 `app/algorithm/`，只接收标准化时间序列，不访问数据源。
当前生效版本为 `100002-v1`，公式口径记录在 `docs/algorithm-clarifications.md`。

## 数据源

数据源：

- `search_stocks(keyword)`：支持 6 位代码、Tushare 代码和中文名称模糊搜索。
- TickFlow：单股元数据和前复权日K。
- Tushare：股票列表、市场扫描批量日线/复权因子、近约180个自然日资金流向，以及单股页面展示用行情数据。

需要在 `backend/.env` 配置 `TICKFLOW_API_KEY`（`tk_` 开头）、`TUSHARE_TOKEN` 和 `SCAN_TOKEN`。

## 数据库

数据库结构由 Alembic 管理，首次启动前运行 `alembic upgrade head`。
