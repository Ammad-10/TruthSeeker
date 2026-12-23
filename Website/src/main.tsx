import { createRoot } from "react-dom/client";
import App from "./App.tsx";
import "./index.css";

// Mount the React app inside the <div id="root"> from index.html.
createRoot(document.getElementById("root")!).render(<App />);
