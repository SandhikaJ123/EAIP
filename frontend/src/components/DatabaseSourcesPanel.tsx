/**
 * Database Sources Panel
 * 
 * Admin UI for managing MSSQL database connections and views.
 * Part of the MSSQL Database Sync for RAG-based search feature.
 */

import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Database,
  Plus,
  Trash2,
  RefreshCw,
  Check,
  X,
  Eye,
  EyeOff,
  Table2,
  Loader2,
  AlertCircle,
  Play,
  Pencil,
  MessageSquare,
} from 'lucide-react';
import clsx from 'clsx';
import { eaipDBSourcesApi, DBConnection, DBView } from '@/lib/eaipApi';

interface DatabaseSourcesPanelProps {
  onViewsUpdated?: () => void;
}

// Default sample queries shown when a view has no example_queries configured
const DEFAULT_QUERY_TEMPLATES = [
  { label: '📊 Summary', q: 'Give me a management summary dashboard' },
  { label: '📋 Brief', q: 'Give me a brief overview of this data' },
  { label: '📈 Status', q: 'What is the current status and key metrics?' },
  { label: '🏆 Top Records', q: 'Show me the top 10 records by value' },
  { label: '🔍 Run Analysis', q: 'Run a quick analysis and highlight key insights' },
];

export function DatabaseSourcesPanel({ onViewsUpdated }: DatabaseSourcesPanelProps) {
  const [connections, setConnections] = useState<DBConnection[]>([]);
  const navigate = useNavigate();
  const [views, setViews] = useState<DBView[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  
  // Modal states
  const [showConnectionModal, setShowConnectionModal] = useState(false);
  const [showViewModal, setShowViewModal] = useState(false);
  
  // Form states
  const [connectionForm, setConnectionForm] = useState({
    name: '',
    host: '',
    port: 1433,
    database: '',
    username: '',
    password: '',
    driver: 'ODBC Driver 17 for SQL Server',
    encrypt_connection: true,
    trust_cert: true, // Default true for self-signed certs
  });
  const [viewForm, setViewForm] = useState({
    connection_id: '',
    schema_name: 'dbo',
    view_name: '',
    department: '',
    access_level: 'L1',
    description: '',
    keywords: '',
  });
  const [isSaving, setIsSaving] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  
  // Schema browser
  const [schemas, setSchemas] = useState<string[]>([]);
  const [availableViews, setAvailableViews] = useState<string[]>([]);
  const [isLoadingSchema, setIsLoadingSchema] = useState(false);

  // Edit view state
  const [editingView, setEditingView] = useState<DBView | null>(null);
  const [editForm, setEditForm] = useState({
    display_name: '',
    description: '',
    keywords: '',
    example_queries: '',
    row_limit: 1000,
  });

  useEffect(() => {
    loadData();
  }, []);

  async function loadData() {
    setIsLoading(true);
    setError(null);
    try {
      const [connResult, viewsResult] = await Promise.all([
        eaipDBSourcesApi.listConnections(),
        eaipDBSourcesApi.listViews(),
      ]);
      
      setConnections(connResult.connections || []);
      setViews(viewsResult.views || []);
    } catch (err) {
      setError('Failed to load database sources');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  }

  async function testConnection() {
    setTestResult(null);
    setIsSaving(true);
    try {
      console.log('Testing connection with:', {
        server: connectionForm.host,
        port: connectionForm.port,
        database: connectionForm.database,
        username: connectionForm.username,
      });
      const result = await eaipDBSourcesApi.testConnection({
        server: connectionForm.host,
        port: connectionForm.port,
        database: connectionForm.database,
        username: connectionForm.username,
        password: connectionForm.password,
        encrypt_connection: connectionForm.encrypt_connection,
        trust_cert: connectionForm.trust_cert,
      });
      console.log('Test result:', result);
      setTestResult({
        success: result.success,
        message: result.message || 'Connection successful!',
      });
    } catch (err) {
      console.error('Test connection error:', err);
      const errorMsg = err instanceof Error ? err.message : String(err);
      setTestResult({ success: false, message: errorMsg || 'Connection test failed' });
    } finally {
      setIsSaving(false);
    }
  }

  async function saveConnection() {
    setIsSaving(true);
    try {
      await eaipDBSourcesApi.createConnection({
        name: connectionForm.name,
        server: connectionForm.host,
        port: connectionForm.port,
        database: connectionForm.database,
        username: connectionForm.username,
        password: connectionForm.password,
        encrypt_connection: connectionForm.encrypt_connection,
        trust_cert: connectionForm.trust_cert,
      });
      
      setShowConnectionModal(false);
      setConnectionForm({
        name: '',
        host: '',
        port: 1433,
        database: '',
        username: '',
        password: '',
        driver: 'ODBC Driver 17 for SQL Server',
        encrypt_connection: true,
        trust_cert: true,
      });
      setTestResult(null);
      loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save connection');
    } finally {
      setIsSaving(false);
    }
  }

  async function deleteConnection(id: string) {
    if (!confirm('Delete this connection? All associated views will also be removed.')) return;
    
    try {
      await eaipDBSourcesApi.deleteConnection(id);
      loadData();
    } catch (err) {
      console.error('Failed to delete connection:', err);
    }
  }

  async function loadSchemas(connectionId: string) {
    setIsLoadingSchema(true);
    try {
      const result = await eaipDBSourcesApi.listSchemas(connectionId);
      setSchemas(result.schemas || []);
    } catch (err) {
      console.error('Failed to load schemas:', err);
    } finally {
      setIsLoadingSchema(false);
    }
  }

  async function loadAvailableViews(connectionId: string, schemaName: string) {
    setIsLoadingSchema(true);
    try {
      const result = await eaipDBSourcesApi.browseViews(connectionId, schemaName);
      // Extract view names from objects array (filter to only VIEWs)
      const viewNames = (result.objects || []).map(o => o.name);
      setAvailableViews(viewNames);
    } catch (err) {
      console.error('Failed to load views:', err);
    } finally {
      setIsLoadingSchema(false);
    }
  }

  async function registerView() {
    setIsSaving(true);
    try {
      await eaipDBSourcesApi.registerView({
        connection_id: viewForm.connection_id,
        schema_name: viewForm.schema_name,
        view_name: viewForm.view_name,
        department: viewForm.department,
        access_level: viewForm.access_level,
        description: viewForm.description || undefined,
        keywords: viewForm.keywords.split(',').map(k => k.trim()).filter(Boolean),
      });
      
      setShowViewModal(false);
      setViewForm({
        connection_id: '',
        schema_name: 'dbo',
        view_name: '',
        department: '',
        access_level: 'L1',
        description: '',
        keywords: '',
      });
      loadData();
      onViewsUpdated?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to register view');
    } finally {
      setIsSaving(false);
    }
  }

  async function deleteView(viewId: string) {
    if (!confirm('Remove this view from the registry?')) return;
    
    try {
      await eaipDBSourcesApi.deleteView(viewId);
      loadData();
      onViewsUpdated?.();
    } catch (err) {
      console.error('Failed to delete view:', err);
    }
  }

  async function syncView(viewId: string) {
    try {
      await eaipDBSourcesApi.refreshView(viewId);
      loadData();
    } catch (err) {
      console.error('Failed to sync view:', err);
    }
  }


  function openEditModal(view: DBView) {
    setEditingView(view);
    const eqText = (view.example_queries ?? [])
      .map(q => `Q: ${q.question}\nSQL: ${q.sql}${q.notes ? '\nNotes: ' + q.notes : ''}`)
      .join('\n\n');
    setEditForm({
      display_name: view.display_name ?? view.view_name,
      description: view.description ?? '',
      keywords: (view.keywords ?? []).join(', '),
      example_queries: eqText,
      row_limit: view.row_limit ?? 1000,
    });
  }

  async function saveEdit() {
    if (!editingView) return;
    setIsSaving(true);
    try {
      const kwList = editForm.keywords
        .split(',')
        .map(k => k.trim())
        .filter(Boolean);
      const eqList: { question: string; sql: string; notes?: string }[] = [];
      const blocks = editForm.example_queries.split(/\n\n+/);
      for (const block of blocks) {
        const qm = block.match(/Q:\s*(.+)/i);
        const sm = block.match(/SQL:\s*([\s\S]+?)(?=Notes:|$)/i);
        const nm = block.match(/Notes:\s*(.+)/i);
        if (qm && sm) {
          eqList.push({ question: qm[1].trim(), sql: sm[1].trim(), notes: nm?.[1]?.trim() });
        }
      }
      await eaipDBSourcesApi.updateView(editingView.id, {
        display_name: editForm.display_name || undefined,
        description: editForm.description || undefined,
        keywords: kwList.length ? kwList : undefined,
        example_queries: eqList.length ? eqList : undefined,
        row_limit: editForm.row_limit,
      });
      setEditingView(null);
      await loadData();
      onViewsUpdated?.();
    } catch (e: any) {
      setError(e.message ?? 'Failed to save view');
    } finally {
      setIsSaving(false);
    }
  }

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="w-8 h-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Error Banner */}
      {error && (
        <div className="flex items-center gap-2 p-4 rounded-xl bg-red-500/20 text-red-400">
          <AlertCircle className="w-5 h-5" />
          <span>{error}</span>
          <button onClick={() => setError(null)} className="ml-auto">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Connections Section */}
      <div className="bg-card rounded-xl border border-border">
        <div className="flex items-center justify-between p-4 border-b border-border">
          <div className="flex items-center gap-2">
            <Database className="w-5 h-5 text-purple-400" />
            <h2 className="font-semibold">Database Connections</h2>
            <span className="text-sm text-muted-foreground">({connections.length})</span>
          </div>
          <button
            onClick={() => setShowConnectionModal(true)}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-purple-500/20 hover:bg-purple-500/30 text-purple-400 text-sm transition-colors"
          >
            <Plus className="w-4 h-4" />
            Add Connection
          </button>
        </div>

        <div className="p-4">
          {connections.length === 0 ? (
            <div className="text-center py-8 text-muted-foreground">
              <Database className="w-12 h-12 mx-auto mb-2 opacity-50" />
              <p>No database connections configured</p>
              <p className="text-sm">Add a connection to start querying database views</p>
            </div>
          ) : (
            <div className="space-y-2">
              {connections.map(conn => (
                <div
                  key={conn.id}
                  className="flex items-center gap-4 p-3 rounded-lg bg-muted/50 hover:bg-muted/80 transition-colors"
                >
                  <div className={clsx(
                    'w-3 h-3 rounded-full',
                    conn.status === 'connected' ? 'bg-emerald-400' :
                    conn.status === 'error' ? 'bg-red-400' : 'bg-amber-400'
                  )} />
                  <div className="flex-1 min-w-0">
                    <div className="font-medium truncate">{conn.name}</div>
                    <div className="text-sm text-muted-foreground truncate">
                      {conn.server}:{conn.port} / {conn.database}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => {
                        setViewForm(f => ({ ...f, connection_id: conn.id, schema_name: 'dbo', view_name: '' }));
                        loadSchemas(conn.id);
                        loadAvailableViews(conn.id, 'dbo');
                        setShowViewModal(true);
                      }}
                      className="p-2 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground"
                      title="Register View"
                    >
                      <Plus className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => deleteConnection(conn.id)}
                      className="p-2 rounded-lg hover:bg-red-500/20 text-muted-foreground hover:text-red-400"
                      title="Delete"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Views Section */}
      <div className="bg-card rounded-xl border border-border">
        <div className="flex items-center justify-between p-4 border-b border-border">
          <div className="flex items-center gap-2">
            <Table2 className="w-5 h-5 text-blue-400" />
            <h2 className="font-semibold">Registered Views</h2>
            <span className="text-sm text-muted-foreground">({views.length})</span>
          </div>
          <button
            onClick={loadData}
            className="p-2 rounded-lg hover:bg-muted text-muted-foreground"
            title="Refresh"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4">
          {views.length === 0 ? (
            <div className="text-center py-8 text-muted-foreground">
              <Table2 className="w-12 h-12 mx-auto mb-2 opacity-50" />
              <p>No views registered</p>
              <p className="text-sm">Register views from your database connections to enable NL queries</p>
            </div>
          ) : (
            <div className="space-y-2">
              {views.map(view => (
                <div
                  key={view.id}
                  className="flex flex-col gap-2 p-3 rounded-lg bg-muted/50 hover:bg-muted/80 transition-colors"
                >
                  {/* Row 1: icon + name + actions */}
                  <div className="flex items-center gap-4">
                    <Table2 className="w-5 h-5 text-blue-400 flex-shrink-0" />
                    <div className="flex-1 min-w-0">
                      <div className="font-medium truncate">
                        {view.display_name || view.view_name}
                      </div>
                      <div className="text-xs text-muted-foreground truncate">
                        {view.schema_name}.{view.view_name} • {view.access_level} • {view.row_count?.toLocaleString() || '?'} rows
                      </div>
                      {view.description && (
                        <div className="text-xs text-muted-foreground line-clamp-2 mt-0.5">
                          {view.description}
                        </div>
                      )}
                    </div>
                  <div className="flex items-center gap-1">
                    {view.keywords && view.keywords.length > 0 && (
                      <div className="flex items-center gap-1 mr-2">
                        {view.keywords.slice(0, 2).map(k => (
                          <span
                            key={k}
                            className="px-1.5 py-0.5 rounded bg-blue-500/20 text-blue-400 text-xs"
                          >
                            {k}
                          </span>
                        ))}
                        {view.keywords.length > 2 && (
                          <span className="text-xs text-muted-foreground">
                            +{view.keywords.length - 2}
                          </span>
                        )}
                      </div>
                    )}
                    <button
                      onClick={() => openEditModal(view)}
                      className="p-2 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground"
                      title="Edit Metadata"
                    >
                      <Pencil className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => syncView(view.id)}
                      className="p-2 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground"
                      title="Sync Now"
                    >
                      <RefreshCw className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => deleteView(view.id)}
                      className="p-2 rounded-lg hover:bg-red-500/20 text-muted-foreground hover:text-red-400"
                      title="Remove"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                  </div>  {/* close Row 1: flex items-center */}

                  {/* Row 2: Sample query chips */}
                  <div className="flex flex-wrap gap-1.5 pl-9">
                    <span className="text-xs text-muted-foreground flex items-center gap-1 mr-1">
                      <MessageSquare className="w-3 h-3" /> Ask:
                    </span>
                    {(view.example_queries && view.example_queries.length > 0
                      ? view.example_queries.slice(0, 5).map(eq => ({ label: eq.question, q: eq.question }))
                      : DEFAULT_QUERY_TEMPLATES
                    ).map((chip, idx) => (
                      <button
                        key={idx}
                        onClick={() => navigate(`/chat?view=${view.id}&vname=${encodeURIComponent(view.display_name || view.view_name)}&q=${encodeURIComponent(chip.q)}`)}
                        className="px-2 py-0.5 rounded-full bg-purple-500/15 hover:bg-purple-500/30 text-purple-400 text-xs transition-colors border border-purple-500/20 hover:border-purple-500/40 truncate max-w-[200px]"
                        title={chip.q}
                      >
                        {chip.label.length > 35 ? chip.label.slice(0, 35) + '…' : chip.label}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Add Connection Modal */}
      {showConnectionModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="bg-card rounded-xl border border-border shadow-xl w-full max-w-md mx-4">
            <div className="flex items-center justify-between p-4 border-b border-border">
              <h3 className="font-semibold">Add Database Connection</h3>
              <button
                onClick={() => {
                  setShowConnectionModal(false);
                  setTestResult(null);
                }}
                className="p-1 rounded hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1">Connection Name</label>
                <input
                  type="text"
                  value={connectionForm.name}
                  onChange={e => setConnectionForm(f => ({ ...f, name: e.target.value }))}
                  placeholder="e.g., Production Analytics DB"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-purple-500"
                />
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div className="col-span-2">
                  <label className="block text-sm font-medium mb-1">Host</label>
                  <input
                    type="text"
                    value={connectionForm.host}
                    onChange={e => setConnectionForm(f => ({ ...f, host: e.target.value }))}
                    placeholder="server.database.windows.net"
                    className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-purple-500"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">Port</label>
                  <input
                    type="number"
                    value={connectionForm.port}
                    onChange={e => setConnectionForm(f => ({ ...f, port: parseInt(e.target.value) || 1433 }))}
                    className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-purple-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Database</label>
                <input
                  type="text"
                  value={connectionForm.database}
                  onChange={e => setConnectionForm(f => ({ ...f, database: e.target.value }))}
                  placeholder="analytics"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-purple-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Username</label>
                <input
                  type="text"
                  value={connectionForm.username}
                  onChange={e => setConnectionForm(f => ({ ...f, username: e.target.value }))}
                  placeholder="readonly_user"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-purple-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Password</label>
                <div className="relative">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={connectionForm.password}
                    onChange={e => setConnectionForm(f => ({ ...f, password: e.target.value }))}
                    className="w-full px-3 py-2 pr-10 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-purple-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-2 top-1/2 -translate-y-1/2 p-1 rounded hover:bg-muted"
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </div>

              {/* SSL Options */}
              <div className="flex items-center gap-4">
                <label className="flex items-center gap-2 text-sm cursor-pointer">
                  <input
                    type="checkbox"
                    checked={connectionForm.encrypt_connection}
                    onChange={e => setConnectionForm(f => ({ ...f, encrypt_connection: e.target.checked }))}
                    className="w-4 h-4 rounded border-border bg-muted focus:ring-purple-500"
                  />
                  Encrypt Connection
                </label>
                <label className="flex items-center gap-2 text-sm cursor-pointer">
                  <input
                    type="checkbox"
                    checked={connectionForm.trust_cert}
                    onChange={e => setConnectionForm(f => ({ ...f, trust_cert: e.target.checked }))}
                    className="w-4 h-4 rounded border-border bg-muted focus:ring-purple-500"
                  />
                  Trust Server Certificate
                </label>
              </div>

              {testResult && (
                <div className={clsx(
                  'flex items-center gap-2 p-3 rounded-lg text-sm',
                  testResult.success ? 'bg-emerald-500/20 text-emerald-400' : 'bg-red-500/20 text-red-400'
                )}>
                  {testResult.success ? <Check className="w-4 h-4" /> : <X className="w-4 h-4" />}
                  {testResult.message}
                </div>
              )}
            </div>

            <div className="flex items-center justify-between p-4 border-t border-border">
              <button
                onClick={testConnection}
                disabled={isSaving || !connectionForm.host || !connectionForm.database}
                className="flex items-center gap-2 px-4 py-2 rounded-lg bg-muted hover:bg-muted/80 text-sm font-medium disabled:opacity-50"
              >
                <Play className="w-4 h-4" />
                Test Connection
              </button>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => {
                    setShowConnectionModal(false);
                    setTestResult(null);
                  }}
                  className="px-4 py-2 rounded-lg hover:bg-muted text-sm"
                >
                  Cancel
                </button>
                <button
                  onClick={saveConnection}
                  disabled={isSaving || !connectionForm.name || !connectionForm.host || !connectionForm.database}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg bg-purple-500 hover:bg-purple-600 text-white text-sm font-medium disabled:opacity-50"
                >
                  {isSaving && <Loader2 className="w-4 h-4 animate-spin" />}
                  Save Connection
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Register View Modal */}
      {showViewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="bg-card rounded-xl border border-border shadow-xl w-full max-w-md mx-4">
            <div className="flex items-center justify-between p-4 border-b border-border">
              <h3 className="font-semibold">Register Database View</h3>
              <button
                onClick={() => setShowViewModal(false)}
                className="p-1 rounded hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1">Connection</label>
                <select
                  value={viewForm.connection_id}
                  onChange={e => {
                    setViewForm(f => ({ ...f, connection_id: e.target.value, schema_name: 'dbo', view_name: '' }));
                    if (e.target.value) {
                      loadSchemas(e.target.value);
                      // Also load views for default schema
                      loadAvailableViews(e.target.value, 'dbo');
                    }
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">Select connection...</option>
                  {connections.map(conn => (
                    <option key={conn.id} value={conn.id}>{conn.name}</option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium mb-1">Schema</label>
                  <select
                    value={viewForm.schema_name}
                    onChange={e => {
                      setViewForm(f => ({ ...f, schema_name: e.target.value }));
                      if (viewForm.connection_id) loadAvailableViews(viewForm.connection_id, e.target.value);
                    }}
                    disabled={isLoadingSchema || schemas.length === 0}
                    className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
                  >
                    <option value="dbo">dbo</option>
                    {schemas.map(s => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">View</label>
                  <select
                    value={viewForm.view_name}
                    onChange={e => setViewForm(f => ({ ...f, view_name: e.target.value }))}
                    disabled={isLoadingSchema || availableViews.length === 0}
                    className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
                  >
                    <option value="">Select view...</option>
                    {availableViews.map(v => (
                      <option key={v} value={v}>{v}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium mb-1">Department</label>
                  <input
                    type="text"
                    value={viewForm.department}
                    onChange={e => setViewForm(f => ({ ...f, department: e.target.value }))}
                    placeholder="e.g., Finance"
                    className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1">Access Level</label>
                  <select
                    value={viewForm.access_level}
                    onChange={e => setViewForm(f => ({ ...f, access_level: e.target.value }))}
                    className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                  >
                    <option value="L1">L1 - All Staff</option>
                    <option value="L2">L2 - Manager+</option>
                    <option value="L3">L3 - Senior+</option>
                    <option value="L4">L4 - Admin Only</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Description</label>
                <input
                  type="text"
                  value={viewForm.description}
                  onChange={e => setViewForm(f => ({ ...f, description: e.target.value }))}
                  placeholder="What data does this view contain?"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Keywords (comma-separated)</label>
                <input
                  type="text"
                  value={viewForm.keywords}
                  onChange={e => setViewForm(f => ({ ...f, keywords: e.target.value }))}
                  placeholder="defects, bugs, issues, quality"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Keywords help match user queries to this view
                </p>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 p-4 border-t border-border">
              <button
                onClick={() => setShowViewModal(false)}
                className="px-4 py-2 rounded-lg hover:bg-muted text-sm"
              >
                Cancel
              </button>
              <button
                onClick={registerView}
                disabled={isSaving || !viewForm.connection_id || !viewForm.view_name || !viewForm.department}
                className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-white text-sm font-medium disabled:opacity-50"
              >
                {isSaving && <Loader2 className="w-4 h-4 animate-spin" />}
                Register View
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit View Modal */}
      {editingView && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="bg-card rounded-xl border border-border shadow-xl w-full max-w-lg mx-4 max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between p-4 border-b border-border">
              <h3 className="font-semibold">Edit View: {editingView.view_name}</h3>
              <button
                onClick={() => setEditingView(null)}
                className="p-1 rounded hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-4 space-y-4 overflow-y-auto flex-1">
              <div>
                <label className="block text-sm font-medium mb-1">Display Name</label>
                <input
                  type="text"
                  value={editForm.display_name}
                  onChange={e => setEditForm(f => ({ ...f, display_name: e.target.value }))}
                  placeholder="Friendly name for this view"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Description</label>
                <textarea
                  value={editForm.description}
                  onChange={e => setEditForm(f => ({ ...f, description: e.target.value }))}
                  rows={3}
                  placeholder="Describe what data this view contains and its purpose"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Used by the AI to understand when to query this view
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Keywords (comma-separated)</label>
                <input
                  type="text"
                  value={editForm.keywords}
                  onChange={e => setEditForm(f => ({ ...f, keywords: e.target.value }))}
                  placeholder="revenue, bank, weekly, cost category"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Keywords help match user queries to this view
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Example Queries</label>
                <textarea
                  value={editForm.example_queries}
                  onChange={e => setEditForm(f => ({ ...f, example_queries: e.target.value }))}
                  rows={6}
                  placeholder="Q: ... / SQL: ... (blank line between pairs)"
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none font-mono text-xs"
                />
                <p className="text-xs text-muted-foreground mt-1">
                  Format: Q: question on one line, SQL: query on next line. Separate pairs with blank lines.
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1">Row Limit</label>
                <input
                  type="number"
                  value={editForm.row_limit}
                  onChange={e => setEditForm(f => ({ ...f, row_limit: parseInt(e.target.value) || 1000 }))}
                  min={100}
                  max={10000}
                  className="w-full px-3 py-2 rounded-lg bg-muted border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 p-4 border-t border-border">
              <button
                onClick={() => setEditingView(null)}
                className="px-4 py-2 rounded-lg hover:bg-muted text-sm"
              >
                Cancel
              </button>
              <button
                onClick={saveEdit}
                disabled={isSaving}
                className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-white text-sm font-medium disabled:opacity-50"
              >
                {isSaving && <Loader2 className="w-4 h-4 animate-spin" />}
                Save Changes
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
