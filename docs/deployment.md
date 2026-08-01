# 本地 Docker 部署指南

本项目可通过 **Docker Compose 一条命令**在本地完整跑起来，包含 PostgreSQL 数据库、FastAPI 后端、React 前端三个服务，无需手动安装 Python / Node.js / 数据库，也不依赖外部数据库实例。

---

## 一、部署架构

```
浏览器 :5173 ──► [frontend 容器]  serve 托管前端静态文件 (容器内 :3000)
                       │
                       │  请求 http://localhost:8000/api/* (构建时写入)
                       ▼
          :8000 ──► [backend 容器]  uvicorn FastAPI (容器内 :8080)
                          │
                          │  DATABASE_URL 用服务名 db 连接
                          ▼
                   [db 容器]  PostgreSQL 16  (容器内 :5432, 数据持久化到卷)
```

| 服务 | 宿主机端口 | 容器内端口 | 说明 |
|---|---|---|---|
| `frontend` | **5173** | 3000 | 前端页面入口，浏览器访问 <http://localhost:5173> |
| `backend` | **8000** | 8080 | API 服务，访问 <http://localhost:8000/docs> 看 Swagger |
| `db` | 5432 | 5432 | PostgreSQL，可用外部工具连接（可选） |

> 为什么前端 `:5173`、后端 `:8000` 与本地开发端口一致？这样 README 里的示例命令和 Swagger 地址都能直接复用。

---

## 二、环境要求

- **Docker** ≥ 20.10
- **Docker Compose** v2（`docker compose` 子命令，非旧的 `docker-compose`）
  - macOS / Windows 安装 Docker Desktop 即自带。
  - Linux 安装 `docker.io` + `docker-compose-plugin`。

检查：

```bash
docker --version
docker compose version
```

---

## 三、快速开始（主路径）

### 1. 准备配置文件

在**项目根目录**（`docker-compose.yml` 所在处）复制环境变量模板：

```bash
cp .env.example .env
```

打开 `.env` 填入你的真实密钥（这三项是必需的，否则评分/扫描无法工作）：

```bash
TICKFLOW_API_KEY=tk_你的key      # 从 https://tickflow.org 获取，以 tk_ 开头
TUSHARE_TOKEN=你的tushare token  # 主力资金流，注册 tushare 后获取
SCAN_TOKEN=你自己设定的随机串      # 触发扫描接口的校验 token
```

> ⚠️ 不要把填好的 `.env` 提交到 git（已在 `.gitignore` 中忽略）。

### 2. 一键启动

```bash
docker compose up -d --build
```

首次构建会拉取镜像并安装依赖，耗时几分钟（取决于网络）。完成后三个容器会在后台运行。

### 3. 验证服务

**前端**：浏览器打开 <http://localhost:5173>

**API 健康检查**：

```bash
curl http://localhost:8000/api/health
# 应返回类似 {"status":"ok", ...}
```

**API 文档**：浏览器打开 <http://localhost:8000/docs>

### 4. 首次准备评分数据

数据库刚初始化时是空的，此时调用单股评分接口会提示「暂无预计算评分」。需要先执行下面**二选一**：

**方式 A：触发一次全市场扫描**（生成当日评分，较快）

```bash
curl -X POST http://localhost:8000/api/scan/run \
  -H "X-Scan-Token: $(grep SCAN_TOKEN .env | cut -d= -f2)"
```

**方式 B：回填最近一个月历史评分**（补齐近 30 天，较慢）

```bash
docker compose exec backend python scripts/backfill_factor_snapshots_last_month.py
```

---

## 四、环境变量说明

下表变量在 `docker-compose.yml` 中定义。带「来自 `.env`」的通过根目录 `.env` 注入，其余已写死默认值。

| 变量 | 来源 | 默认 / 示例 | 作用 |
|---|---|---|---|
| `DATABASE_URL` | compose 内置 | `postgresql+psycopg://stock:stock@db:5432/stock` | 连接容器内 PostgreSQL，`db` 是服务名 |
| `TICKFLOW_API_KEY` | 来自 `.env` | `tk_...` | 行情元数据与日 K 数据源 |
| `TUSHARE_TOKEN` | 来自 `.env` | — | 主力资金流（moneyflow）数据源 |
| `SCAN_TOKEN` | 来自 `.env` | `change-me` | `POST /api/scan/run` 的鉴权 token |
| `CORS_ORIGINS` | compose 内置 | `http://localhost:5173,http://localhost:8000` | 允许跨域的前端来源 |
| `APP_ENV` | compose 内置 | `prod` | 影响日志详略（prod=INFO） |
| `ALGORITHM_VERSION` | compose 内置 | `100002-v1` | 算法版本 |
| `VITE_API_BASE_URL` | 前端构建参数 | `http://localhost:8000/api` | 前端请求后端的地址，**构建时写入产物** |

> 注意 `VITE_API_BASE_URL` 是构建期注入的，指向**宿主机**的 `:8000`。如果改后端宿主端口，需要同步改 `docker-compose.yml` 里 frontend 的 build args 并重新 build。

---

## 五、常用操作

```bash
# 查看实时日志（全部服务）
docker compose logs -f

# 只看某个服务
docker compose logs -f backend

# 重新构建（改了代码后）
docker compose up -d --build

# 停止（保留数据）
docker compose stop

# 再次启动
docker compose start

# 停止并删除容器（数据卷 pgdata 保留）
docker compose down

# 进入后端容器
docker compose exec backend sh

# 连接数据库
docker compose exec db psql -U stock -d stock
```

**重置数据库（清空所有评分数据，慎用）**：

```bash
docker compose down -v        # -v 会删除 pgdata 卷
docker compose up -d --build  # 重新初始化
```

---

## 六、故障排查

**端口被占用**（`bind: address already in use`）
5432 / 8000 / 5173 中某个被本机其他程序占用。停掉占用方，或修改 `docker-compose.yml` 中对应的 `ports: "宿主:容器"` 映射的宿主端口（注意同步改 `VITE_API_BASE_URL` 和 `CORS_ORIGINS`）。

**backend 反复重启 / 连不上数据库**
通常是 db 还没就绪。本配置已用 `pg_isready` 健康检查 + `depends_on.service_healthy` 让 backend 等 db。若仍失败，看日志：
```bash
docker compose logs db
docker compose logs backend
```

**数据库迁移失败**（`alembic upgrade head` 报错）
后端启动命令里已自动执行迁移。若迁移失败，确认 db 容器健康、`DATABASE_URL` 正确。可手动重跑：
```bash
docker compose exec backend alembic upgrade head
```

**前端请求 401 / CORS 报错**
确认 `CORS_ORIGINS` 包含你访问前端时浏览器地址栏的来源（端口）。当前默认含 `http://localhost:5173`。若改了前端宿主端口，要把新来源加进来并重建 backend。

**触发扫描报 401 / token 错误**
`X-Scan-Token` 与 `.env` 里的 `SCAN_TOKEN` 不一致。按上面「方式 A」的命令用同一来源读取即可。

**Tushare 限频（接口返回频率限制提示）**
普通 Tushare 账号对 `moneyflow` / `stk_mins` 等接口有调用频率限制，属正常现象，稍后重试或升级账号积分。

---

## 七、生产环境注意事项

本配置面向**本地运行**。若要部署到生产，至少调整以下项：

1. **改数据库密码**：把 `POSTGRES_PASSWORD`、`DATABASE_URL` 里的 `stock:stock` 换成强密码。
2. **关闭 db 宿主端口映射**：删除 `db` 服务的 `ports`，让数据库只在内部网络可达。
3. **强 `SCAN_TOKEN`**：用足够长的随机串，避免扫描接口被随意触发。
4. **数据源密钥保密**：通过部署平台的 secret 管理注入，而非明文 `.env`。
5. **（可选）切换外部数据库**：去掉 `db` 服务，把 `DATABASE_URL` 指向外部托管 PostgreSQL（如云数据库），并在 backend 中去掉对 `db` 的 `depends_on`。

---

## 附：相关文件

| 文件 | 作用 |
|---|---|
| `docker-compose.yml` | 三服务编排定义 |
| `.env` / `.env.example` | 供 compose 变量插值的密钥 |
| `backend/Dockerfile` | 后端多阶段构建（uv + Python 3.13） |
| `backend/.dockerignore` | 后端构建上下文排除项 |
| `frontend/Dockerfile` | 前端多阶段构建（Vite + serve） |
| `frontend/.dockerignore` | 前端构建上下文排除项 |
