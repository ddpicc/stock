# Zeabur 部署（SQLite）

本项目应部署为两个 Zeabur 服务：`stock-api`（FastAPI）和 `stock-web`（Vite 前端）。SQLite 仅由 API 服务访问，必须放在 Zeabur 持久化卷中。

## 1. 部署 API 服务

在同一 Zeabur 项目中创建 GitHub 服务，选择仓库 `ddpicc/stock`，配置：

- 服务名：`stock-api`
- 根目录：`backend`
- 部署方式：Dockerfile（自动识别 `backend/Dockerfile`）
- HTTP 端口：`8080`
- 持久化卷：卷 ID `stock-data`，挂载路径 `/data`

在 Environment Variables 中设置：

```env
DATABASE_URL=sqlite+pysqlite:////data/stock.db
TUSHARE_TOKEN=你的Tushare Token
TICKFLOW_API_KEY=你的TickFlow Key
SCAN_TOKEN=生成一个足够长的随机字符串
ALGORITHM_VERSION=100002-v1
ALGORITHM_CONFIRMED=true
HISTORY_BARS=320
SCAN_HISTORY_DAYS=180
SCAN_TOP_LIMIT=20
TUSHARE_RETRY_ATTEMPTS=5
TUSHARE_RETRY_BASE_SECONDS=1
APP_ENV=prod
```

首次部署成功后打开 `https://<api-domain>/api/health` 验证。迁移会在容器启动时自动执行，SQLite 文件将写入 `/data/stock.db`。

## 2. 部署前端服务

创建第二个 GitHub 服务，选择同一仓库，配置：

- 服务名：`stock-web`
- 根目录：`frontend`
- 部署方式：Dockerfile（自动识别 `frontend/Dockerfile`）
- HTTP 端口：`8080`

在前端服务环境变量设置构建时 API 地址：

```env
VITE_API_BASE_URL=https://<api-domain>/api
```

将 API 服务的 `CORS_ORIGINS` 设置为前端正式域名，例如：

```env
CORS_ORIGINS=https://<web-domain>
```

修改构建时变量后必须重新部署前端。

若服务已经创建过，请在 Zeabur 设置页将“根目录”从 `/frontend` 改成 `frontend`（不要以 `/` 开头），清空手动填写的启动命令和 Dockerfile 覆盖内容，然后重新部署。

## 3. 上线后首次扫描

在 API 域名上调用（不要在浏览器或前端暴露 `SCAN_TOKEN`）：

```bash
curl -X POST https://<api-domain>/api/scan/run \
  -H "X-Scan-Token: <SCAN_TOKEN>"
```

该扫描同时生成 `100002-v1` 评分和独立 `100004-v1` 策略结果。查看状态：

```bash
curl https://<api-domain>/api/scan/latest
curl https://<api-domain>/api/strategy/100004/latest
```

## 4. SQLite 运维限制

- SQLite 文件只保存在 API 服务的 `/data` 卷中；不得同时运行多个 API 副本，也不要让其他服务直接写入该文件。
- 重新部署或重启服务不会清空卷，但删除服务或卷会删除数据；定期使用 Zeabur 卷备份或下载备份。
- 持久化卷会让服务不具备零停机滚动更新能力。
