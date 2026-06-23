# 量化选股 Web 项目

基于 TickFlow 行情数据，按量化因子给 A 股打分，输出「优质标的 / 观望标的」。

## 功能

- **单股查询**：输入股票代码，实时拉取行情并计算评分，给出评级。
- **每日扫描**：扫描全市场 A 股，列出所有优质标的。通过暴露的 HTTP 接口由 [cron-job.org](https://cron-job.org) 定时触发，结果入库。

> 当前量化因子为随机分数占位实现，后续替换为真实因子模型。
> 单股查询已接入 TickFlow（手工输入代码 → 实时行情 → 评分）；全市场扫描待接入 TickFlow universe（下一步）。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python · FastAPI · SQLAlchemy |
| 前端 | React · Vite · TypeScript |
| 数据库 | PostgreSQL（部署在 Zeabur） |
| 数据源 | TickFlow |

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
```

编辑 `backend/.env`：

```bash
# Zeabur postgres 连接串，注意驱动用 psycopg（不是 psycopg2）
DATABASE_URL=postgresql+psycopg://用户名:密码@主机:端口/数据库名

# TickFlow API key，注册后从 https://tickflow.org 获取（以 tk_ 开头）
TICKFLOW_API_KEY=tk_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# 生成一个随机 token，用于保护扫描接口
SCAN_TOKEN=自己生成一段随机字符串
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

## 定时扫描配置（cron-job.org）

1. 把 `backend/.env` 里 `SCAN_TOKEN` 的值准备好。
2. 在 cron-job.org 新建任务：
   - **URL**：`https://你的后端域名/api/scan/daily`（本地测试用 `http://localhost:8000/api/scan/daily`）
   - **请求方法**：POST
   - **请求头**：`X-Scan-Token: 你的token`
   - **执行时间**：每天收盘后（如 16:00）

本地测试：

```bash
curl -X POST http://localhost:8000/api/scan/daily \
  -H "X-Scan-Token: $(grep SCAN_TOKEN backend/.env | cut -d= -f2)"
```

## API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/stocks/search?q=` | 搜索股票代码/名称 |
| GET | `/api/stocks/{code}/score` | 单股评分（实时） |
| POST | `/api/scan/daily` | 触发全市场扫描（需 token） |
| GET | `/api/scan/runs` | 扫描历史列表 |
| GET | `/api/scan/runs/{run_id}` | 单次扫描详情 |

## 评分规则（占位）

- 当前实现：随机分数 0–100。
- 阈值：`分数 ≥ 80` → 优质标的；否则 → 观望标的。
- 真实因子模型待接入，因子计算逻辑集中在 `backend/app/services/factor.py`，替换该文件即可，上层无需改动。

## 数据源（TickFlow）

- 行情接口：`tickflow_client.get_stock_quote(code)` 通过 `quotes.get` 拉取实时报价，归一化为稳定字段（`price` / `change_pct` / `turnover` / `amount` / `volume` 等）。
- 搜索接口：当前仅支持按 6 位代码解析（通过 `instruments.get` 回填名称），名称模糊搜索待后续接入。
- 全市场快照：`tickflow_client.get_all_stocks()` 暂未实现，每日扫描接口会在第二步接入 TickFlow universe。

## 替换真实因子

占位代码位于 `backend/app/services/factor.py`，只需替换 `compute_score_from_quote` / `compute_score` 的内部逻辑，保持返回 `FactorResult(score, grade, factors)` 结构即可，上层 API 与扫描流程无需修改。
