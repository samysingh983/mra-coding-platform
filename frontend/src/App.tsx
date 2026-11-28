import { useEffect, useState } from "react";

// Placeholder shell; replaced by the router + pages in the foundation phase.
export default function App() {
  const [status, setStatus] = useState("checking...");
  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then((d) => setStatus(`API ${d.status}, database ${d.database}`))
      .catch(() => setStatus("API unreachable"));
  }, []);
  return (
    <main style={{ fontFamily: "system-ui", padding: 24 }}>
      <h1>MRA Coding Platform</h1>
      <p>{status}</p>
    </main>
  );
}
