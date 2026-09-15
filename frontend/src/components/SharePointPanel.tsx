/**
 * SharePoint Panel Component
 * 
 * Manages SharePoint folder integration for document syncing.
 */

import { useState, useEffect } from 'react';
import {
  Cloud,
  FolderOpen,
  ChevronRight,
  Plus,
  Trash2,
  RefreshCw,
  Check,
  X,
  Loader2,
  Link as LinkIcon,
  Unlink,
  AlertCircle,
  Settings,
  HardDrive,
} from 'lucide-react';
import {
  eaipSharePointApi,
  SharePointConfig,
  SharePointFolder,
  SharePointDrive,
  SharePointItem,
} from '@/lib/eaipApi';
import clsx from 'clsx';

interface SharePointPanelProps {
  onDocumentsSynced?: () => void;
}

export function SharePointPanel({ onDocumentsSynced }: SharePointPanelProps) {
  // State
  const [configs, setConfigs] = useState<SharePointConfig[]>([]);
  const [selectedConfig, setSelectedConfig] = useState<SharePointConfig | null>(null);
  const [folders, setFolders] = useState<SharePointFolder[]>([]);
  const [drives, setDrives] = useState<SharePointDrive[]>([]);
  const [selectedDrive, setSelectedDrive] = useState<SharePointDrive | null>(null);
  const [currentPath, setCurrentPath] = useState('/');
  const [currentFolderId, setCurrentFolderId] = useState('root');
  const [folderContents, setFolderContents] = useState<SharePointItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isBrowsing, setIsBrowsing] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [showConfigModal, setShowConfigModal] = useState(false);
  const [showBrowser, setShowBrowser] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  // New config form
  const [newConfig, setNewConfig] = useState({
    name: '',
    tenant_id: '',
    client_id: '',
    client_secret: '',
    site_url: '',
  });

  // Load configurations on mount
  useEffect(() => {
    loadConfigs();
    
    // Check for OAuth callback params
    const params = new URLSearchParams(window.location.search);
    const connectedId = params.get('sharepoint_connected');
    const oauthError = params.get('sharepoint_error');
    
    if (connectedId) {
      // Clear URL params and reload
      window.history.replaceState({}, '', window.location.pathname);
      loadConfigs();
    } else if (oauthError) {
      setError(`SharePoint connection failed: ${oauthError}`);
      window.history.replaceState({}, '', window.location.pathname);
    }
  }, []);

  // Load folders when config selected
  useEffect(() => {
    if (selectedConfig) {
      loadFolders();
      if (selectedConfig.is_connected) {
        loadDrives();
      }
    }
  }, [selectedConfig]);

  async function loadConfigs() {
    setIsLoading(true);
    try {
      const data = await eaipSharePointApi.listConfigs();
      setConfigs(data);
      if (data.length > 0 && !selectedConfig) {
        setSelectedConfig(data[0]);
      }
    } catch (err) {
      console.error('Failed to load SharePoint configs:', err);
      setError(err instanceof Error ? err.message : 'Failed to load configurations');
    } finally {
      setIsLoading(false);
    }
  }

  async function loadFolders() {
    if (!selectedConfig) return;
    try {
      const data = await eaipSharePointApi.listFolders(selectedConfig.id);
      setFolders(data);
    } catch (err) {
      console.error('Failed to load folders:', err);
    }
  }

  async function loadDrives() {
    if (!selectedConfig?.is_connected) return;
    try {
      const data = await eaipSharePointApi.listDrives(selectedConfig.id);
      setDrives(data);
      if (data.length > 0) {
        setSelectedDrive(data[0]);
      }
    } catch (err) {
      console.error('Failed to load drives:', err);
    }
  }

  async function browseFolder(path: string = '/', folderId: string = 'root') {
    if (!selectedConfig?.is_connected || !selectedDrive) return;
    setIsBrowsing(true);
    try {
      const items = await eaipSharePointApi.browseFolder(selectedConfig.id, selectedDrive.id, path);
      setFolderContents(items);
      setCurrentPath(path);
      setCurrentFolderId(folderId);
    } catch (err) {
      console.error('Failed to browse folder:', err);
      setError(err instanceof Error ? err.message : 'Failed to browse folder');
    } finally {
      setIsBrowsing(false);
    }
  }

  async function handleCreateConfig(e: React.FormEvent) {
    e.preventDefault();
    try {
      const config = await eaipSharePointApi.createConfig(newConfig);
      setConfigs([...configs, config]);
      setSelectedConfig(config);
      setShowConfigModal(false);
      setNewConfig({ name: '', tenant_id: '', client_id: '', client_secret: '', site_url: '' });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create configuration');
    }
  }

  async function handleDeleteConfig(configId: string) {
    if (!confirm('Delete this SharePoint configuration? All synced folders will be removed.')) return;
    try {
      await eaipSharePointApi.deleteConfig(configId);
      setConfigs(configs.filter(c => c.id !== configId));
      if (selectedConfig?.id === configId) {
        setSelectedConfig(configs.find(c => c.id !== configId) || null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete configuration');
    }
  }

  async function handleConnect() {
    if (!selectedConfig) return;
    try {
      const { auth_url } = await eaipSharePointApi.getAuthUrl(selectedConfig.id);
      // Redirect to Microsoft login
      window.location.href = auth_url;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start authentication');
    }
  }

  async function handleDisconnect() {
    if (!selectedConfig) return;
    if (!confirm('Disconnect from SharePoint? You can reconnect later.')) return;
    try {
      await eaipSharePointApi.disconnect(selectedConfig.id);
      setSelectedConfig({ ...selectedConfig, is_connected: false });
      loadConfigs();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to disconnect');
    }
  }

  async function handleAddFolder(item: SharePointItem) {
    if (!selectedConfig || !selectedDrive) return;
    try {
      const folder = await eaipSharePointApi.addFolder(selectedConfig.id, {
        folder_path: currentPath === '/' ? `/${item.name}` : `${currentPath}/${item.name}`,
        folder_name: item.name,
        drive_id: selectedDrive.id,
        folder_id: item.id,
        sync_subfolders: true,
        department: 'GENERAL',
        access_level: 'L2',
      });
      setFolders([...folders, folder]);
      setShowBrowser(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to add folder');
    }
  }

  async function handleAddCurrentFolder() {
    if (!selectedConfig || !selectedDrive) return;
    try {
      const folderName = currentPath === '/' ? 'Root' : currentPath.split('/').filter(Boolean).pop() || 'Root';
      const folder = await eaipSharePointApi.addFolder(selectedConfig.id, {
        folder_path: currentPath,
        folder_name: folderName,
        drive_id: selectedDrive.id,
        folder_id: currentFolderId,
        sync_subfolders: true,
        department: 'GENERAL',
        access_level: 'L2',
      });
      setFolders([...folders, folder]);
      setShowBrowser(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to add folder');
    }
  }

  async function handleRemoveFolder(folderId: string) {
    if (!selectedConfig) return;
    if (!confirm('Remove this folder from sync?')) return;
    try {
      await eaipSharePointApi.removeFolder(selectedConfig.id, folderId);
      setFolders(folders.filter(f => f.id !== folderId));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove folder');
    }
  }

  async function handleSync(folderId?: string) {
    if (!selectedConfig) return;
    setIsSyncing(true);
    setError(null);
    try {
      const result = await eaipSharePointApi.triggerSync(selectedConfig.id, folderId);
      
      // Show results
      const message = [
        `Sync completed!`,
        `- New files: ${result.new_files}`,
        `- Updated: ${result.updated_files}`,
        `- Skipped: ${result.skipped_files}`,
        result.failed_files > 0 ? `- Failed: ${result.failed_files}` : '',
      ].filter(Boolean).join('\n');
      
      alert(message);
      
      if (result.errors.length > 0) {
        console.error('Sync errors:', result.errors);
      }
      
      // Refresh folders and notify parent
      loadFolders();
      loadConfigs();
      onDocumentsSynced?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync failed');
    } finally {
      setIsSyncing(false);
    }
  }

  async function handleUploadToSharePoint() {
    if (!selectedConfig) return;
    setIsUploading(true);
    setError(null);
    try {
      const result = await eaipSharePointApi.uploadDocumentsToSharePoint(selectedConfig.id);
      
      // Show results
      const message = [
        `Upload completed!`,
        `- Uploaded: ${result.uploaded}`,
        `- Skipped (already synced): ${result.skipped}`,
        result.failed > 0 ? `- Failed: ${result.failed}` : '',
      ].filter(Boolean).join('\n');
      
      alert(message);
      
      if (result.errors.length > 0) {
        console.error('Upload errors:', result.errors);
        setError(`Some files failed: ${result.errors.slice(0, 3).join(', ')}`);
      }
      
      loadConfigs();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setIsUploading(false);
    }
  }

  // Render
  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="w-8 h-8 animate-spin text-blue-400" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Error Banner */}
      {error && (
        <div className="flex items-center gap-3 p-4 rounded-xl bg-red-500/20 border border-red-500/30">
          <AlertCircle className="w-5 h-5 text-red-400 flex-shrink-0" />
          <p className="text-red-300 text-sm flex-1">{error}</p>
          <button onClick={() => setError(null)} className="p-1 hover:bg-red-500/20 rounded">
            <X className="w-4 h-4 text-red-400" />
          </button>
        </div>
      )}

      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Cloud className="w-6 h-6 text-blue-400" />
          <h2 className="text-lg font-semibold">SharePoint Integration</h2>
        </div>
        <button
          onClick={() => setShowConfigModal(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-sm transition-colors"
        >
          <Plus className="w-4 h-4" />
          Add Connection
        </button>
      </div>

      {/* No configurations */}
      {configs.length === 0 ? (
        <div className="text-center py-16 bg-card/50 rounded-xl border border-border">
          <Cloud className="w-16 h-16 text-slate-600 mx-auto mb-4" />
          <h3 className="text-xl font-semibold mb-2">No SharePoint Connections</h3>
          <p className="text-muted-foreground mb-6 max-w-md mx-auto">
            Connect your SharePoint or OneDrive for Business to sync documents automatically.
          </p>
          <button
            onClick={() => setShowConfigModal(true)}
            className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
          >
            <Plus className="w-5 h-5" />
            Add SharePoint Connection
          </button>
        </div>
      ) : (
        <>
          {/* Configuration Selector */}
          <div className="flex items-center gap-4">
            <select
              value={selectedConfig?.id || ''}
              onChange={(e) => setSelectedConfig(configs.find(c => c.id === e.target.value) || null)}
              className="flex-1 px-4 py-2.5 rounded-xl bg-card border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {configs.map(config => (
                <option key={config.id} value={config.id}>
                  {config.name} - {config.site_url}
                </option>
              ))}
            </select>
            
            {selectedConfig && (
              <button
                onClick={() => handleDeleteConfig(selectedConfig.id)}
                className="p-2.5 rounded-lg bg-card hover:bg-red-500/20 text-red-400 border border-border transition-colors"
                title="Delete configuration"
              >
                <Trash2 className="w-5 h-5" />
              </button>
            )}
          </div>

          {/* Selected Configuration Details */}
          {selectedConfig && (
            <div className="bg-card rounded-xl border border-border p-5 space-y-4">
              {/* Connection Status */}
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className={clsx(
                    'w-3 h-3 rounded-full',
                    selectedConfig.is_connected ? 'bg-emerald-400' : 'bg-muted'
                  )} />
                  <span className="text-sm">
                    {selectedConfig.is_connected ? 'Connected' : 'Not Connected'}
                  </span>
                </div>
                
                {selectedConfig.is_connected ? (
                  <button
                    onClick={handleDisconnect}
                    className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-muted hover:bg-muted text-sm transition-colors"
                  >
                    <Unlink className="w-4 h-4" />
                    Disconnect
                  </button>
                ) : (
                  <button
                    onClick={handleConnect}
                    className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 text-sm transition-colors"
                  >
                    <LinkIcon className="w-4 h-4" />
                    Connect with Microsoft
                  </button>
                )}
              </div>

              {/* Site Info */}
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <p className="text-muted-foreground text-xs mb-1">Site URL</p>
                  <p className="truncate">{selectedConfig.site_url}</p>
                </div>
                <div>
                  <p className="text-muted-foreground text-xs mb-1">Tenant ID</p>
                  <p className="font-mono text-xs truncate">{selectedConfig.tenant_id}</p>
                </div>
                <div>
                  <p className="text-muted-foreground text-xs mb-1">Last Sync</p>
                  <p>{selectedConfig.last_sync_at ? new Date(selectedConfig.last_sync_at).toLocaleString() : 'Never'}</p>
                </div>
                <div>
                  <p className="text-muted-foreground text-xs mb-1">Sync Status</p>
                  <span className={clsx(
                    'px-2 py-0.5 rounded text-xs',
                    selectedConfig.sync_status === 'completed' && 'bg-emerald-500/20 text-emerald-400',
                    selectedConfig.sync_status === 'syncing' && 'bg-amber-500/20 text-amber-400',
                    selectedConfig.sync_status === 'failed' && 'bg-red-500/20 text-red-400',
                    selectedConfig.sync_status === 'idle' && 'bg-muted/20 text-muted-foreground',
                  )}>
                    {selectedConfig.sync_status}
                  </span>
                </div>
              </div>

              {/* Show error if any */}
              {selectedConfig.sync_error && (
                <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20">
                  <p className="text-sm text-red-400">{selectedConfig.sync_error}</p>
                </div>
              )}
            </div>
          )}

          {/* Sync Folders Section */}
          {selectedConfig?.is_connected && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="font-medium">Folders to Sync</h3>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      setShowBrowser(true);
                      browseFolder('/');
                    }}
                    className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-muted hover:bg-muted text-sm transition-colors"
                  >
                    <FolderOpen className="w-4 h-4" />
                    Browse Folders
                  </button>
                  <button
                    onClick={() => handleSync()}
                    disabled={isSyncing || folders.length === 0}
                    className="flex items-center gap-2 px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-600 disabled:opacity-50 disabled:cursor-not-allowed text-sm transition-colors"
                  >
                    {isSyncing ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Syncing...
                      </>
                    ) : (
                      <>
                        <RefreshCw className="w-4 h-4" />
                        Sync All
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* Folders List */}
              {folders.length === 0 ? (
                <div className="text-center py-8 bg-card/50 rounded-xl border border-dashed border-border">
                  <FolderOpen className="w-12 h-12 text-slate-600 mx-auto mb-3" />
                  <p className="text-muted-foreground text-sm">No folders added yet</p>
                  <p className="text-muted-foreground text-xs mt-1">Browse and select folders to sync</p>
                </div>
              ) : (
                <div className="space-y-2">
                  {folders.map(folder => (
                    <div
                      key={folder.id}
                      className="flex items-center justify-between p-4 rounded-xl bg-card border border-border"
                    >
                      <div className="flex items-center gap-3 flex-1 min-w-0">
                        <FolderOpen className="w-5 h-5 text-blue-400 flex-shrink-0" />
                        <div className="min-w-0">
                          <p className="font-medium truncate">{folder.folder_name}</p>
                          <p className="text-xs text-muted-foreground truncate">{folder.folder_path}</p>
                        </div>
                      </div>
                      
                      <div className="flex items-center gap-3 ml-4">
                        <span className="text-sm text-muted-foreground">{folder.file_count} files</span>
                        <span className="px-2 py-0.5 rounded text-xs bg-blue-500/20 text-blue-400">
                          {folder.access_level}
                        </span>
                        <button
                          onClick={() => handleSync(folder.id)}
                          disabled={isSyncing}
                          className="p-2 rounded-lg hover:bg-muted text-slate-300 transition-colors"
                          title="Sync this folder"
                        >
                          <RefreshCw className={clsx('w-4 h-4', isSyncing && 'animate-spin')} />
                        </button>
                        <button
                          onClick={() => handleRemoveFolder(folder.id)}
                          className="p-2 rounded-lg hover:bg-red-500/20 text-red-400 transition-colors"
                          title="Remove folder"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Upload Local Documents Section */}
              <div className="pt-4 border-t border-border">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="font-medium">Upload Local Documents</h3>
                    <p className="text-xs text-muted-foreground mt-1">
                      Sync uploaded documents to SharePoint (/{'{Department}'}/{'{Level}'})
                    </p>
                  </div>
                  <button
                    onClick={handleUploadToSharePoint}
                    disabled={isUploading}
                    className="flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 disabled:opacity-50 disabled:cursor-not-allowed text-sm transition-colors"
                  >
                    {isUploading ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Uploading...
                      </>
                    ) : (
                      <>
                        <Cloud className="w-4 h-4" />
                        Upload to SharePoint
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          )}
        </>
      )}

      {/* Add Configuration Modal */}
      {showConfigModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-card rounded-2xl border border-border w-full max-w-lg p-6">
            <div className="flex items-center justify-between mb-6">
              <div className="flex items-center gap-3">
                <Settings className="w-6 h-6 text-blue-400" />
                <h2 className="text-xl font-semibold">Add SharePoint Connection</h2>
              </div>
              <button
                onClick={() => setShowConfigModal(false)}
                className="p-2 rounded-lg hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleCreateConfig} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-2">Connection Name</label>
                <input
                  type="text"
                  value={newConfig.name}
                  onChange={(e) => setNewConfig({ ...newConfig, name: e.target.value })}
                  placeholder="e.g., Company SharePoint"
                  required
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-300 mb-2">SharePoint Site URL</label>
                <input
                  type="url"
                  value={newConfig.site_url}
                  onChange={(e) => setNewConfig({ ...newConfig, site_url: e.target.value })}
                  placeholder="https://company-my.sharepoint.com"
                  required
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-muted-foreground mt-1">Your SharePoint or OneDrive for Business URL</p>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-300 mb-2">Azure AD Tenant ID</label>
                <input
                  type="text"
                  value={newConfig.tenant_id}
                  onChange={(e) => setNewConfig({ ...newConfig, tenant_id: e.target.value })}
                  placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                  required
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground font-mono text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-muted-foreground mt-1">Found in Azure Portal → Azure Active Directory</p>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-300 mb-2">Azure App Client ID</label>
                <input
                  type="text"
                  value={newConfig.client_id}
                  onChange={(e) => setNewConfig({ ...newConfig, client_id: e.target.value })}
                  placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                  required
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground font-mono text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-muted-foreground mt-1">From your Azure App Registration</p>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-300 mb-2">Azure App Client Secret</label>
                <input
                  type="password"
                  value={newConfig.client_secret}
                  onChange={(e) => setNewConfig({ ...newConfig, client_secret: e.target.value })}
                  placeholder="Enter client secret value"
                  required
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground font-mono text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-muted-foreground mt-1">From Certificates & secrets in your App Registration</p>
              </div>

              {/* Setup Instructions */}
              <div className="p-4 rounded-xl bg-blue-500/10 border border-blue-500/20">
                <h4 className="text-sm font-medium text-blue-400 mb-2">Setup Instructions</h4>
                <ol className="text-xs text-muted-foreground space-y-1 list-decimal list-inside">
                  <li>Go to Azure Portal → Azure Active Directory → App Registrations</li>
                  <li>Create a new registration with redirect URI: <code className="text-blue-400">http://localhost:8000/api/v1/sharepoint/callback</code></li>
                  <li>Under API Permissions, add Microsoft Graph: Files.Read.All, Sites.Read.All</li>
                  <li>Go to Certificates & secrets → New client secret → Copy the Value</li>
                  <li>Copy the Application (client) ID and Directory (tenant) ID</li>
                </ol>
              </div>

              <div className="flex gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowConfigModal(false)}
                  className="flex-1 px-4 py-2.5 rounded-xl bg-muted hover:bg-muted transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
                >
                  <Check className="w-5 h-5" />
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Folder Browser Modal */}
      {showBrowser && selectedConfig && selectedDrive && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-card rounded-2xl border border-border w-full max-w-2xl max-h-[80vh] flex flex-col">
            <div className="flex items-center justify-between p-5 border-b border-border">
              <div className="flex items-center gap-3">
                <FolderOpen className="w-6 h-6 text-blue-400" />
                <h2 className="text-xl font-semibold">Browse SharePoint</h2>
              </div>
              <button
                onClick={() => setShowBrowser(false)}
                className="p-2 rounded-lg hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Drive Selector */}
            <div className="px-5 py-3 border-b border-border flex items-center gap-4">
              <HardDrive className="w-5 h-5 text-muted-foreground" />
              <select
                value={selectedDrive.id}
                onChange={(e) => {
                  const drive = drives.find(d => d.id === e.target.value);
                  if (drive) {
                    setSelectedDrive(drive);
                    browseFolder('/');
                  }
                }}
                className="flex-1 px-3 py-2 rounded-lg bg-muted border border-border text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                {drives.map(drive => (
                  <option key={drive.id} value={drive.id}>{drive.name}</option>
                ))}
              </select>
            </div>

            {/* Breadcrumb */}
            <div className="px-5 py-3 border-b border-border flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm">
                <button
                  onClick={() => browseFolder('/')}
                  className="text-blue-400 hover:text-blue-300"
                >
                  Root
                </button>
                {currentPath !== '/' && currentPath.split('/').filter(Boolean).map((part, idx, arr) => (
                  <div key={idx} className="flex items-center gap-2">
                    <ChevronRight className="w-4 h-4 text-muted-foreground" />
                    <button
                      onClick={() => browseFolder('/' + arr.slice(0, idx + 1).join('/'))}
                      className={clsx(
                        idx === arr.length - 1 ? 'text-foreground font-medium' : 'text-blue-400 hover:text-blue-300'
                      )}
                    >
                      {part}
                    </button>
                  </div>
                ))}
              </div>
              <button
                onClick={handleAddCurrentFolder}
                className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-sm transition-colors"
              >
                <Plus className="w-4 h-4" />
                Sync This Folder
              </button>
            </div>

            {/* Contents */}
            <div className="flex-1 overflow-auto p-5">
              {isBrowsing ? (
                <div className="flex items-center justify-center h-32">
                  <Loader2 className="w-6 h-6 animate-spin text-blue-400" />
                </div>
              ) : folderContents.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground">
                  <p>This folder is empty</p>
                </div>
              ) : (
                <div className="space-y-1">
                  {folderContents.map(item => (
                    <div
                      key={item.id}
                      className={clsx(
                        'flex items-center justify-between p-3 rounded-lg',
                        item.is_folder ? 'hover:bg-muted cursor-pointer' : 'bg-muted/30'
                      )}
                      onClick={() => item.is_folder && browseFolder(
                        currentPath === '/' ? `/${item.name}` : `${currentPath}/${item.name}`,
                        item.id
                      )}
                    >
                      <div className="flex items-center gap-3">
                        {item.is_folder ? (
                          <FolderOpen className="w-5 h-5 text-amber-400" />
                        ) : (
                          <FolderOpen className="w-5 h-5 text-muted-foreground" />
                        )}
                        <span className={item.is_folder ? '' : 'text-muted-foreground'}>{item.name}</span>
                        {item.is_folder && item.child_count > 0 && (
                          <span className="text-xs text-muted-foreground">({item.child_count} items)</span>
                        )}
                      </div>
                      
                      {item.is_folder && (
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleAddFolder(item);
                          }}
                          className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-500 hover:bg-blue-600 text-sm transition-colors"
                        >
                          <Plus className="w-4 h-4" />
                          Add
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
