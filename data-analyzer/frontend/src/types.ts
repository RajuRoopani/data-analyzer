export interface ColumnMeta {
  name: string;
  type: "text" | "numeric" | "date";
}

export interface Turn {
  query: string;
  sql?: string;
}

export interface QueryResponse {
  sql: string | null;
  chart_type: string | null;
  columns: ColumnMeta[];
  rows: Record<string, unknown>[];
  error: string | null;
}

export interface ChartTileData {
  id: string;
  query: string;
  sql: string;
  chart_type: string;
  columns: ColumnMeta[];
  rows: Record<string, unknown>[];
}
