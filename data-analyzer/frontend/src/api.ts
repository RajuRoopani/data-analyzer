import { QueryResponse, Turn } from "./types";

const BASE_URL = "http://localhost:8000";

export async function sendQuery(
  query: string,
  history: Turn[]
): Promise<QueryResponse> {
  const res = await fetch(`${BASE_URL}/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, history }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Server error ${res.status}: ${text}`);
  }

  return res.json();
}

export async function fetchSchema(): Promise<Record<string, { name: string; type: string }[]>> {
  const res = await fetch(`${BASE_URL}/schema`);
  if (!res.ok) throw new Error("Failed to load schema");
  const data = await res.json();
  return data.tables;
}
