# 前端 (React + Vite + TS)

量化选股 Web 界面。

## 目录

```
src/
├── main.tsx              # 入口
├── App.tsx               # 路由
├── api/
│   ├── client.ts         # axios 封装
│   └── types.ts          # 类型定义
├── components/
│   └── ScoreBadge.tsx    # 分数+评级徽章
└── pages/
    ├── StockQuery.tsx    # 单股评分页
    └── MarketScan.tsx    # 市场扫描 Top 20 页
```

## 开发

```bash
npm install
cp .env.example .env
npm run dev
```

打开 <http://localhost:5173>。

默认 `VITE_API_BASE_URL=/api`，Vite 开发服务器会把 `/api` 代理到后端 `http://localhost:8000`。

部署到前后端分离环境时，把 `VITE_API_BASE_URL` 配成后端完整地址，例如：

```bash
VITE_API_BASE_URL=https://your-backend.zeabur.app/api
```

## 构建

```bash
npm run build      # 产物在 dist/
npm run preview    # 本地预览构建产物
```

## 页面

- **/** 单股查询：输入代码/名称 → 实时评分
- **/scan** 市场扫描：展示最新每日扫描 Top 20。
