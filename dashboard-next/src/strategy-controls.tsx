import React from "react";
import {createRoot} from "react-dom/client";
import {StrategyWorkspace} from "./StrategyWorkspace";
import "./styles.css";

createRoot(document.getElementById("strategy-root")!).render(<div className="shell"><aside><div className="brand">RECOVER GOLD</div><nav><a href="/#strategies">Back to dashboard</a></nav></aside><main><header><h1>Strategy controls</h1><span className="tag">XAUTUSD · DEMO</span></header><p className="my-5">Enable allows future entries. Shadow observes signals. Pause stops new entries for that strategy. Existing positions keep their normal stop-loss and take-profit management.</p><StrategyWorkspace/></main></div>);
