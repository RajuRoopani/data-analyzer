import {
  BarChart,
  Bar,
  LineChart,
  Line,
  PieChart,
  Pie,
  Cell,
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import { ChartTileData, ColumnMeta } from "./types";

const COLORS = [
  "#6366f1", "#8b5cf6", "#ec4899", "#f59e0b",
  "#10b981", "#3b82f6", "#ef4444", "#14b8a6",
];

function firstCol(columns: ColumnMeta[], type: string): string | undefined {
  return columns.find((c) => c.type === type)?.name;
}

function allCols(columns: ColumnMeta[], type: string): string[] {
  return columns.filter((c) => c.type === type).map((c) => c.name);
}

interface Props {
  tile: ChartTileData;
}

export function ChartRenderer({ tile }: Props) {
  const { chart_type, columns, rows } = tile;

  if (!rows.length) {
    return <p className="no-data">No data returned for this query.</p>;
  }

  // MetricCard: single number
  if (chart_type === "MetricCard") {
    const col = columns[0]?.name;
    const value = col ? rows[0][col] : "—";
    return (
      <div className="metric-card">
        <div className="metric-value">{String(value)}</div>
        <div className="metric-label">{col}</div>
      </div>
    );
  }

  // DataTable: generic fallback
  if (chart_type === "DataTable") {
    return (
      <div className="table-wrapper">
        <table>
          <thead>
            <tr>
              {columns.map((c) => <th key={c.name}>{c.name}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 100).map((row, i) => (
              <tr key={i}>
                {columns.map((c) => (
                  <td key={c.name}>{String(row[c.name] ?? "")}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length > 100 && (
          <p className="table-truncated">Showing first 100 of {rows.length} rows</p>
        )}
      </div>
    );
  }

  const xKey = firstCol(columns, "text") || firstCol(columns, "date") || columns[0]?.name;
  const numericKeys = allCols(columns, "numeric");
  const yKey = numericKeys[0] || columns.find((c) => c.name !== xKey)?.name;

  if (!xKey || !yKey) {
    return <p className="no-data">Cannot determine axes for chart type: {chart_type}</p>;
  }

  // LineChart
  if (chart_type === "LineChart") {
    return (
      <ResponsiveContainer width="100%" height={300}>
        <LineChart data={rows}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey={xKey} tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          {numericKeys.length > 0
            ? numericKeys.map((k, i) => (
                <Line key={k} type="monotone" dataKey={k} stroke={COLORS[i % COLORS.length]} dot={false} />
              ))
            : <Line type="monotone" dataKey={yKey} stroke={COLORS[0]} dot={false} />}
        </LineChart>
      </ResponsiveContainer>
    );
  }

  // ScatterPlot
  if (chart_type === "ScatterPlot") {
    const xNum = numericKeys[0];
    const yNum = numericKeys[1] || numericKeys[0];
    return (
      <ResponsiveContainer width="100%" height={300}>
        <ScatterChart>
          <CartesianGrid />
          <XAxis dataKey={xNum} name={xNum} tick={{ fontSize: 11 }} />
          <YAxis dataKey={yNum} name={yNum} tick={{ fontSize: 11 }} />
          <Tooltip cursor={{ strokeDasharray: "3 3" }} />
          <Scatter data={rows} fill={COLORS[0]} />
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  // PieChart
  if (chart_type === "PieChart") {
    const labelKey = firstCol(columns, "text") || xKey;
    const valueKey = yKey;
    return (
      <ResponsiveContainer width="100%" height={300}>
        <PieChart>
          <Pie
            data={rows}
            dataKey={valueKey}
            nameKey={labelKey}
            cx="50%"
            cy="50%"
            outerRadius={110}
            label={(entry) => {
              const e = entry as unknown as Record<string, unknown>;
              return `${e[labelKey]}: ${e[valueKey]}`;
            }}
          >
            {rows.map((_, i) => (
              <Cell key={i} fill={COLORS[i % COLORS.length]} />
            ))}
          </Pie>
          <Tooltip />
        </PieChart>
      </ResponsiveContainer>
    );
  }

  // GroupedBarChart
  if (chart_type === "GroupedBarChart") {
    return (
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={rows}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey={xKey} tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend />
          {numericKeys.map((k, i) => (
            <Bar key={k} dataKey={k} fill={COLORS[i % COLORS.length]} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    );
  }

  // HorizontalBarChart
  if (chart_type === "HorizontalBarChart") {
    return (
      <ResponsiveContainer width="100%" height={Math.max(300, rows.length * 28)}>
        <BarChart layout="vertical" data={rows}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis type="number" tick={{ fontSize: 11 }} />
          <YAxis dataKey={xKey} type="category" tick={{ fontSize: 11 }} width={120} />
          <Tooltip />
          <Bar dataKey={yKey} fill={COLORS[0]} />
        </BarChart>
      </ResponsiveContainer>
    );
  }

  // BarChart (default)
  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={rows}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey={xKey} tick={{ fontSize: 11 }} />
        <YAxis tick={{ fontSize: 11 }} />
        <Tooltip />
        <Legend />
        {numericKeys.length > 0
          ? numericKeys.map((k, i) => (
              <Bar key={k} dataKey={k} fill={COLORS[i % COLORS.length]} />
            ))
          : <Bar dataKey={yKey} fill={COLORS[0]} />}
      </BarChart>
    </ResponsiveContainer>
  );
}
