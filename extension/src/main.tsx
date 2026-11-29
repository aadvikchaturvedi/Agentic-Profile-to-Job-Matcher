import { Component, StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App.tsx";

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main className="center" role="alert">
        <h1>Something went wrong</h1>
        <p>Your saved data is safe.</p>
        <button type="button" className="primary" onClick={() => location.reload()}>Reload</button>
      </main>
    ) : this.props.children;
  }
}

// A file dropped outside the drop area would otherwise replace the panel.
for (const type of ["dragover", "drop"]) window.addEventListener(type, (e) => e.preventDefault());

createRoot(document.getElementById("root")!).render(
  <StrictMode><Boundary><App /></Boundary></StrictMode>,
);
