import { NavLink, Route, Routes } from "react-router-dom";
import MarketScan from "./pages/MarketScan";
import RecommendationPerformance from "./pages/RecommendationPerformance";
import StockQuery from "./pages/StockQuery";

export default function App() {
  return (
    <>
      <header className="app-header">
        <span className="brand">
          <span className="brand-mark" aria-hidden="true">
            Q
          </span>
          奔跑牛选股
        </span>
        <nav>
          <NavLink
            to="/"
            end
            className={({ isActive }) => (isActive ? "active" : "")}
          >
            单股评分
          </NavLink>
          <NavLink
            to="/scan"
            className={({ isActive }) => (isActive ? "active" : "")}
          >
            市场扫描
          </NavLink>
          <NavLink
            to="/performance"
            className={({ isActive }) => (isActive ? "active" : "")}
          >
            推荐绩效
          </NavLink>
        </nav>
      </header>
      <Routes>
        <Route path="/" element={<StockQuery />} />
        <Route path="/scan" element={<MarketScan />} />
        <Route path="/performance" element={<RecommendationPerformance />} />
      </Routes>
    </>
  );
}
