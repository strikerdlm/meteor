import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/space-grotesk";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/orbitron/latin-700.css";
import "./style.css";
import App from "./App";

createRoot(document.getElementById("root")!).render(<App />);
