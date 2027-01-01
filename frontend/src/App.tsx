import { useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

type Health = { status: string; database: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_URL}/health`)
      .then((response) =>
        response.ok
          ? (response.json() as Promise<Health>)
          : Promise.reject(new Error(`HTTP ${response.status}`)),
      )
      .then(setHealth)
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <main>
      <h1>VeriTiga — 3-Way Matching</h1>
      <p className="muted">PO · GRN · Invoice reconciliation with human-in-the-loop approval.</p>

      <section>
        <h2>Backend status</h2>
        {error !== null && <p className="bad">✗ Cannot reach the API at {API_URL} — {error}</p>}
        {error === null && health === null && (
          <p className="muted">Checking {API_URL}/health…</p>
        )}
        {health !== null && (
          <p className={health.status === "healthy" ? "ok" : "bad"}>
            {health.status === "healthy" ? "✓ Connected" : "✗ Unhealthy"} — database:{" "}
            {health.database}
          </p>
        )}
      </section>
    </main>
  );
}
