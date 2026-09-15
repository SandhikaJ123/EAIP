/**
 * Excel Response Card Component
 * 
 * Renders structured responses from the Excel Query Engine.
 * Displays:
 * - KPIs (key metrics)
 * - Charts (line, bar)
 * - Data tables
 * - Insights
 */

import { useState } from 'react';
import { 
  BarChart3, 
  TrendingUp, 
  FileSpreadsheet, 
  Database, 
  ChevronDown, 
  ChevronUp,
  Table2,
} from 'lucide-react';
import clsx from 'clsx';
import { ExcelQueryResponse, ExcelKPI, ExcelChartConfig } from '@/lib/eaipApi';

/**
 * Sanitize HTML to prevent XSS attacks
 */
function sanitizeHtml(html: string): string {
  if (!html) return '';
  
  // Remove script tags and event handlers for XSS protection
  let sanitized = html
    .replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '')
    .replace(/\bon\w+\s*=/gi, '')
    .replace(/javascript:/gi, '');
  
  return sanitized;
}

interface ExcelResponseCardProps {
  response: ExcelQueryResponse;
}

/**
 * KPI Card - displays a single metric
 */
function KPICard({ kpi }: { kpi: ExcelKPI }) {
  return (
    <div className="bg-gradient-to-br from-blue-500/10 to-purple-500/10 rounded-lg p-3 border border-blue-500/20">
      <div className="text-xs text-muted-foreground mb-1 truncate">{kpi.label}</div>
      <div className="text-xl font-bold text-blue-400">{kpi.value}</div>
      {kpi.sub && (
        <div className="text-xs text-muted-foreground mt-0.5">{kpi.sub}</div>
      )}
    </div>
  );
}

/**
 * Simple Chart - renders bar or line chart from config
 */
function SimpleChart({ config }: { config: ExcelChartConfig }) {
  const maxValue = Math.max(...config.datasets.flatMap(d => d.data));
  
  if (config.type === 'bar') {
    return (
      <div className="space-y-2">
        <div className="text-sm font-medium text-muted-foreground mb-3">
          {config.datasets[0]?.label || 'Chart'}
        </div>
        <div className="space-y-1.5">
          {config.labels.map((label, i) => {
            const value = config.datasets[0]?.data[i] || 0;
            const width = maxValue > 0 ? (value / maxValue) * 100 : 0;
            return (
              <div key={label} className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground w-24 truncate">{label}</span>
                <div className="flex-1 bg-muted rounded-full h-4 overflow-hidden">
                  <div 
                    className="h-full bg-gradient-to-r from-blue-500 to-blue-400 rounded-full transition-all duration-500"
                    style={{ width: `${width}%` }}
                  />
                </div>
                <span className="text-xs font-medium w-12 text-right">{value.toLocaleString()}</span>
              </div>
            );
          })}
        </div>
      </div>
    );
  }
  
  // Line chart - simple sparkline style
  if (config.type === 'line') {
    const points = config.datasets[0]?.data || [];
    const svgWidth = 300;
    const svgHeight = 80;
    const padding = 10;
    const chartWidth = svgWidth - padding * 2;
    const chartHeight = svgHeight - padding * 2;
    
    const xStep = points.length > 1 ? chartWidth / (points.length - 1) : 0;
    const yScale = maxValue > 0 ? chartHeight / maxValue : 0;
    
    const pathData = points
      .map((val, i) => {
        const x = padding + i * xStep;
        const y = svgHeight - padding - val * yScale;
        return `${i === 0 ? 'M' : 'L'} ${x} ${y}`;
      })
      .join(' ');
    
    return (
      <div className="space-y-2">
        <div className="text-sm font-medium text-muted-foreground">
          {config.datasets[0]?.label || 'Trend'}
        </div>
        <svg width={svgWidth} height={svgHeight} className="w-full">
          <path
            d={pathData}
            fill="none"
            stroke="url(#lineGradient)"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <defs>
            <linearGradient id="lineGradient" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#3B82F6" />
              <stop offset="100%" stopColor="#8B5CF6" />
            </linearGradient>
          </defs>
          {points.map((val, i) => (
            <circle
              key={i}
              cx={padding + i * xStep}
              cy={svgHeight - padding - val * yScale}
              r="3"
              fill="#3B82F6"
            />
          ))}
        </svg>
        <div className="flex justify-between text-xs text-muted-foreground px-2">
          <span>{config.labels[0]}</span>
          <span>{config.labels[config.labels.length - 1]}</span>
        </div>
      </div>
    );
  }
  
  return null;
}

/**
 * Data Table - renders row data in a table
 */
function DataTable({ 
  rows, 
  columns 
}: { 
  rows: Record<string, unknown>[]; 
  columns: string[];
}) {
  const [showAll, setShowAll] = useState(false);
  const displayRows = showAll ? rows : rows.slice(0, 5);
  
  if (rows.length === 0 || columns.length === 0) return null;
  
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border">
            {columns.slice(0, 6).map(col => (
              <th 
                key={col} 
                className="text-left py-2 px-2 text-muted-foreground font-medium text-xs"
              >
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {displayRows.map((row, i) => (
            <tr key={i} className="border-b border-border/50 hover:bg-muted/50">
              {columns.slice(0, 6).map(col => (
                <td key={col} className="py-2 px-2 text-xs">
                  {String(row[col] ?? '-')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      
      {rows.length > 5 && (
        <button
          onClick={() => setShowAll(!showAll)}
          className="mt-2 flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300"
        >
          {showAll ? (
            <>
              <ChevronUp className="w-3 h-3" />
              Show less
            </>
          ) : (
            <>
              <ChevronDown className="w-3 h-3" />
              Show all {rows.length} rows
            </>
          )}
        </button>
      )}
    </div>
  );
}

/**
 * Output Type Badge
 */
function OutputTypeBadge({ type }: { type: string }) {
  const badges: Record<string, { icon: React.ReactNode; label: string; color: string }> = {
    AGGREGATE: { icon: <BarChart3 className="w-3 h-3" />, label: 'Aggregate', color: 'bg-blue-500/20 text-blue-400' },
    FILTER: { icon: <Table2 className="w-3 h-3" />, label: 'Filtered', color: 'bg-green-500/20 text-green-400' },
    TREND: { icon: <TrendingUp className="w-3 h-3" />, label: 'Trend', color: 'bg-purple-500/20 text-purple-400' },
    COMPARISON: { icon: <BarChart3 className="w-3 h-3" />, label: 'Comparison', color: 'bg-amber-500/20 text-amber-400' },
    LOOKUP: { icon: <Database className="w-3 h-3" />, label: 'Lookup', color: 'bg-cyan-500/20 text-cyan-400' },
    DURATION: { icon: <TrendingUp className="w-3 h-3" />, label: 'Duration', color: 'bg-pink-500/20 text-pink-400' },
    GENERAL: { icon: <FileSpreadsheet className="w-3 h-3" />, label: 'General', color: 'bg-slate-500/20 text-slate-400' },
  };
  
  const badge = badges[type] || badges.GENERAL;
  
  return (
    <span className={clsx('inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs', badge.color)}>
      {badge.icon}
      {badge.label}
    </span>
  );
}

/**
 * Main Excel Response Card
 */
export function ExcelResponseCard({ response }: ExcelResponseCardProps) {
  return (
    <div className="bg-card rounded-xl border border-border overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/30">
        <div className="flex items-center gap-2">
          <FileSpreadsheet className="w-5 h-5 text-green-400" />
          <span className="font-medium text-sm">Excel Data</span>
          <OutputTypeBadge type={response.output_type} />
        </div>
        <div className="text-xs text-muted-foreground">
          {response.source_view}
        </div>
      </div>
      
      {/* Content */}
      <div className="p-4 space-y-4">
        {/* KPIs */}
        {response.kpis && response.kpis.length > 0 && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {response.kpis.slice(0, 8).map((kpi, i) => (
              <KPICard key={i} kpi={kpi} />
            ))}
          </div>
        )}
        
        {/* Chart */}
        {response.chart_config && (
          <div className="bg-muted/30 rounded-lg p-4">
            <SimpleChart config={response.chart_config} />
          </div>
        )}
        
        {/* Data Table */}
        {response.table_rows && response.table_rows.length > 0 && (
          <div className="bg-muted/30 rounded-lg p-3">
            <div className="flex items-center gap-2 mb-3">
              <Table2 className="w-4 h-4 text-muted-foreground" />
              <span className="text-sm font-medium">{response.row_count} Records</span>
            </div>
            <DataTable rows={response.table_rows} columns={response.table_columns} />
          </div>
        )}
        
        {/* Insights */}
        {response.insights && response.insights.length > 0 && (
          <div className="space-y-2">
            {response.insights.map((insight, i) => (
              <div 
                key={i} 
                className="text-sm text-muted-foreground bg-muted/20 rounded-lg p-4"
              >
                <div 
                  className="prose prose-sm dark:prose-invert max-w-none prose-headings:text-foreground prose-h2:text-base prose-h2:font-semibold prose-h2:mt-0 prose-h2:mb-2 prose-h3:text-sm prose-h3:font-medium prose-h3:mt-3 prose-h3:mb-1 prose-p:my-1 prose-ul:my-1 prose-ol:my-1 prose-li:my-0.5 prose-blockquote:border-l-2 prose-blockquote:border-primary/50 prose-blockquote:pl-3 prose-blockquote:italic prose-strong:text-foreground"
                  dangerouslySetInnerHTML={{ __html: sanitizeHtml(insight) }}
                />
              </div>
            ))}
          </div>
        )}
        
        {/* Filters Applied */}
        {response.filters_applied && Object.keys(response.filters_applied).length > 0 && (
          <div className="flex flex-wrap gap-2 pt-2 border-t border-border">
            <span className="text-xs text-muted-foreground">Filters:</span>
            {Object.entries(response.filters_applied).map(([key, value]) => (
              <span 
                key={key} 
                className="text-xs bg-blue-500/10 text-blue-400 px-2 py-0.5 rounded"
              >
                {key}={value}
              </span>
            ))}
          </div>
        )}
        
        {/* SQL Equivalent (for debugging) */}
        {response.sql_equivalent && (
          <div className="text-xs text-muted-foreground font-mono bg-muted/30 rounded p-2 overflow-x-auto">
            {response.sql_equivalent}
          </div>
        )}
      </div>
    </div>
  );
}

export default ExcelResponseCard;
