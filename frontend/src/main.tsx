import "@fontsource-variable/figtree";
import "@fontsource-variable/jetbrains-mono";
import "./styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { NavProvider } from "./nav";

createRoot(document.getElementById("root")!).render(<StrictMode><NavProvider><App /></NavProvider></StrictMode>);
