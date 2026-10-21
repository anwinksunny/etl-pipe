import Dashboard from "./pages/Dashboard";
import Datasets from "./pages/Datasets";
import Pipeline from "./pages/Pipeline";
import Quarantine from "./pages/Quarantine";
import Advisor from "./pages/Advisor";
import Fraud from "./pages/Fraud";
import Transactions from "./pages/Transactions";
import Settings from "./pages/Settings";

const routes = [
  { path: "/", element: <Dashboard />, label: "Dashboard" },
  { path: "/datasets", element: <Datasets />, label: "Datasets" },
  { path: "/pipeline", element: <Pipeline />, label: "Pipeline" },
  { path: "/quarantine", element: <Quarantine />, label: "Quarantine" },
  { path: "/advisor", element: <Advisor />, label: "AI Advisor" },
  { path: "/fraud", element: <Fraud />, label: "Fraud Alerts" },
  { path: "/transactions", element: <Transactions />, label: "Transactions" },
  { path: "/settings", element: <Settings />, label: "Settings" },
];

export default routes;
