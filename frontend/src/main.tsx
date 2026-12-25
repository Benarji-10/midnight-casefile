import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { warmUpVoices } from "./voice_sdk/simVoices";
import "./styles/app.css";

warmUpVoices();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
