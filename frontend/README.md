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
│   ├── ScoreBadge.tsx    # 分数+评级徽章
│   └── StockTable.tsx    # 股票列表表格
└── pages/
    ├── StockQuery.tsx    # 单股查询页
    └── DailyScan.tsx     # 每日扫描页
```

## 开发

```bash
npm install
npm run dev
```

打开 <http://localhost:5173>。

Vite 开发服务器已配置 `/api` 代理到后端 `http://localhost:8000`，无需额外配置跨域。

## 构建

```bash
npm run build      # 产物在 dist/
npm run preview    # 本地预览构建产物
```

## 页面

- **/** 单股查询：输入代码/名称 → 实时评分
- **/scan** 每日扫描：触发扫描、查看历史与优质标的列表
