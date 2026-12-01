import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./styles.css";
import { installPixelRatio } from "./zoom";

installPixelRatio();

document.documentElement.dataset.theme = (() => {
  try {
    return localStorage.getItem("st-theme") || "dark";
  } catch {
    return "dark";
  }
})();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
