/**
 * Database Response Card Component
 * 
 * Displays structured database query results with:
 * - KPI cards for aggregate/metric results
 * - Data table for tabular results
 * - Chart visualization for trends
 * - SQL preview (collapsible)
 */

import { useState } from 'react';
import {
  Table2,
  ChevronDown,
  ChevronUp,
  Code,
  Hash,
  TrendingUp,
  Copy,
  Check,
} from 'lucide-react';
import clsx from 'clsx';

export interface DatabaseQueryResponse {
  output_type: 'TABULAR' | 'KPI' | 'TREND_CHART' | 'COMPARISON' | 'INSIGHT' | 'RECOMMENDATION';
  kpis: Array<{ label: string; value: string | number; change?: string }>;
  chart_config?: {
    type: 'bar' | 'line' | 'pie';
    labels: string[];
    datasets: Array<{
      label: string;
      data: number[];
      backgroundColor?: string | string[];
    }>;
  };
  table_rows: Record<string, unknown>[];
  table_columns: string[];
  insights: string[];
  source_view: string;
  row_count: number;
  filters_applied: Record<string, unknown>;
  confidence: number;
  access_level: string;
  sql_executed?: string;
  audit_id?: string;
}

interface DBResponseCardProps {
  response: DatabaseQueryResponse;
  className?: string;
}

export function DBResponseCard({ response, className }: DBResponseCardProps) {
  const [showTable, setShowTable] = useState(response.output_type === 'TABULAR');
  const [showSQL, setShowSQL] = useState(false);
  const [copiedSQL, setCopiedSQL] = useState(false);

  const handleCopySQL = async () => {
    if (response.sql_executed) {
      await navigator.clipboard.writeText(response.sql_executed);
      setCopiedSQL(true);
      setTimeout(() => setCopiedSQL(false), 2000);
    }
  };

  return (
    <div className={clsx('bg-card rounded-xl border border-border overflow-hidden', className)}>
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 bg-purple-500/10 border-b border-border">
        <div className="flex items-center gap-2">
          <Table2 className="w-5 h-5 text-purple-400" />
          <span className="font-medium text-purple-400">Database Query</span>
          <span className="text-sm text-muted-foreground">
            {response.source_view}
          </span>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="px-2 py-0.5 rounded bg-purple-500/20 text-purple-400">
            {response.row_count.toLocaleString()} rows
          </span>
          <span className="px-2 py-0.5 rounded bg-muted text-muted-foreground">
            {response.access_level}
          </span>
        </div>
      </div>

      {/* KPI Cards */}
      {response.kpis && response.kpis.length > 0 && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 p-4 border-b border-border">
          {response.kpis.map((kpi, idx) => (
            <div
              key={idx}
              className="bg-muted/50 rounded-lg p-3 text-center"
            >
              <div className="text-2xl font-bold text-foreground">
                {typeof kpi.value === 'number' 
                  ? kpi.value.toLocaleString() 
                  : kpi.value}
              </div>
              <div className="text-sm text-muted-foreground mt-1">{kpi.label}</div>
              {kpi.change && (
                <div className={clsx(
                  'text-xs mt-1',
                  kpi.change.startsWith('+') ? 'text-emerald-400' : 
                  kpi.change.startsWith('-') ? 'text-red-400' : 'text-muted-foreground'
                )}>
                  {kpi.change}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Insights */}
      {response.insights && response.insights.length > 0 && (
        <div className="px-4 py-3 border-b border-border">
          <div className="flex items-center gap-2 mb-2 text-sm font-medium">
            <TrendingUp className="w-4 h-4 text-blue-400" />
            Key Insights
          </div>
          <ul className="space-y-1">
            {response.insights.map((insight, idx) => (
              <li key={idx} className="text-sm text-muted-foreground flex items-start gap-2">
                <span className="text-blue-400 mt-1">•</span>
                {insight}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Data Table Toggle */}
      {response.table_rows && response.table_rows.length > 0 && (
        <div>
          <button
            onClick={() => setShowTable(!showTable)}
            className="w-full flex items-center justify-between px-4 py-2 hover:bg-muted/50 transition-colors text-sm"
          >
            <div className="flex items-center gap-2">
              <Hash className="w-4 h-4 text-muted-foreground" />
              <span>View Data ({response.table_rows.length} rows)</span>
            </div>
            {showTable ? (
              <ChevronUp className="w-4 h-4" />
            ) : (
              <ChevronDown className="w-4 h-4" />
            )}
          </button>

          {showTable && (
            <div className="overflow-x-auto max-h-80">
              <table className="w-full text-sm">
                <thead className="bg-muted/50 sticky top-0">
                  <tr>
                    {response.table_columns.map((col, idx) => (
                      <th
                        key={idx}
                        className="px-4 py-2 text-left font-medium text-muted-foreground"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {response.table_rows.map((row, rowIdx) => (
                    <tr key={rowIdx} className="hover:bg-muted/30">
                      {response.table_columns.map((col, colIdx) => (
                        <td key={colIdx} className="px-4 py-2 text-foreground">
                          {formatCellValue(row[col])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* SQL Preview Toggle */}
      {response.sql_executed && (
        <div className="border-t border-border">
          <button
            onClick={() => setShowSQL(!showSQL)}
            className="w-full flex items-center justify-between px-4 py-2 hover:bg-muted/50 transition-colors text-sm text-muted-foreground"
          >
            <div className="flex items-center gap-2">
              <Code className="w-4 h-4" />
              <span>View SQL Query</span>
            </div>
            {showSQL ? (
              <ChevronUp className="w-4 h-4" />
            ) : (
              <ChevronDown className="w-4 h-4" />
            )}
          </button>

          {showSQL && (
            <div className="relative">
              <pre className="px-4 py-3 bg-muted/30 text-xs overflow-x-auto text-muted-foreground font-mono">
                {response.sql_executed}
              </pre>
              <button
                onClick={handleCopySQL}
                className="absolute top-2 right-2 p-1.5 rounded bg-muted hover:bg-muted/80"
                title="Copy SQL"
              >
                {copiedSQL ? (
                  <Check className="w-4 h-4 text-emerald-400" />
                ) : (
                  <Copy className="w-4 h-4" />
                )}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Filters Applied Footer */}
      {response.filters_applied && Object.keys(response.filters_applied).length > 0 && (
        <div className="px-4 py-2 bg-muted/20 text-xs text-muted-foreground border-t border-border">
          <span className="font-medium">Filters: </span>
          {Object.entries(response.filters_applied).map(([key, value], idx) => (
            <span key={key}>
              {idx > 0 && ', '}
              {key}: {String(value)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') return value.toLocaleString();
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (value instanceof Date) return value.toLocaleDateString();
  return String(value);
}
