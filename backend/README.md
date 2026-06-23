# 后端 (FastAPI)

基于 TickFlow 的量化选股 API 服务。

## 目录

```
app/
├── main.py              # FastAPI 入口
├── config.py            # 环境变量配置
├── database.py          # SQLAlchemy engine/session
├── models.py            # ORM 模型
├── schemas.py           # Pydantic 模型
├── deps.py              # 公共依赖（DB、Token）
├── api/                 # 路由层
│   ├── stocks.py        # 单股查询 / 搜索
│   └── scan.py          # 全市场扫描 / 历史
├── services/            # 业务层
│   ├── tickflow_client.py  # TickFlow SDK 封装（行情 / 标的）
│   ├── factor.py        # 量化因子（占位）
│   └── scanner.py       # 扫描编排
└── core/
    └── grading.py       # 评级阈值
```

## 本地开发

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # 修改 DATABASE_URL / SCAN_TOKEN
uvicorn app.main:app --reload
```

打开 <http://localhost:8000/docs> 查看 Swagger 文档。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/stocks/search?q=` | 搜索股票（代码/名称） |
| GET | `/api/stocks/{code}/score` | 单股评分（实时） |
| POST | `/api/scan/daily` | 触发全市场扫描（需 `X-Scan-Token`） |
| GET | `/api/scan/runs` | 扫描历史列表 |
| GET | `/api/scan/runs/{run_id}` | 单次扫描详情 |

## 替换真实因子

占位实现位于 `app/services/factor.py`：

- `compute_score_from_quote(quote)`：扫描 / 单股查询入口
- `compute_score(code)`：兜底（无行情时）

替换这两个函数内部逻辑即可，保持 `FactorResult` 返回结构不变，上层无需修改。

## 数据源

行情/标的数据来自 TickFlow SDK（`tickflow_client.py` 封装）：

- `get_stock_quote(code)`：单股实时行情，返回归一化后的稳定字段。
- `search_stocks(keyword)`：目前按 6 位代码解析，名称模糊搜索待接入。
- `get_all_stocks()`：全市场快照，暂未实现，待第二步接入 TickFlow universe。

需要在 `backend/.env` 配置 `TICKFLOW_API_KEY`（`tk_` 开头）。

## 数据库

首版用 `Base.metadata.create_all` 自动建表，无需迁移。后续如需改表结构，建议引入 Alembic。
