import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { CunninghamProvider } from "@gouvfr-lasuite/ui-components";
import "@gouvfr-lasuite/ui-components/fonts/material-icons";
import "@gouvfr-lasuite/ui-components/style";
import "./index.css";
import App from "./App.tsx";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <CunninghamProvider currentLocale="en-US">
      <App />
    </CunninghamProvider>
  </StrictMode>,
);
