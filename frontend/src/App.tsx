import { NavLink, Route, Routes } from "react-router-dom";
import StockQuery from "./pages/StockQuery";
import DailyScan from "./pages/DailyScan";

export default function App() {
  return (
    <>
      <header className="app-header">
        <span className="brand">📊 量化选股</span>
        <nav>
          <NavLink
            to="/"
            end
            className={({ isActive }) => (isActive ? "active" : "")}
          >
            单股查询
          </NavLink>
          {" | "}
          <NavLink
            to="/scan"
            className={({ isActive }) => (isActive ? "active" : "")}
          >
            每日扫描
          </NavLink>
        </nav>
      </header>
      <Routes>
        <Route path="/" element={<StockQuery />} />
        <Route path="/scan" element={<DailyScan />} />
      </Routes>
    </>
  );
}
