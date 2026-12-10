import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { MobileRemoteApp } from "./components/remote/MobileRemoteApp";
import "./styles/theme.css";

const isRemoteRoute = window.location.pathname.startsWith("/remote");

createRoot(document.getElementById("root")!).render(
  <StrictMode>{isRemoteRoute ? <MobileRemoteApp /> : <App />}</StrictMode>,
);
