/**
 * EAIP Documents Page
 * 
 * Document management interface with SharePoint integration.
 */

import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';
import { eaipDocumentsApi, EaipDocument } from '@/lib/eaipApi';
import { SharePointPanel } from '@/components/SharePointPanel';
import { DatabaseSourcesPanel } from '@/components/DatabaseSourcesPanel';
import { DocumentIntelligencePanel } from '@/components/DocumentIntelligencePanel';
import {
  FileText,
  Upload,
  Search,
  Download,
  Trash2,
  Eye,
  ChevronLeft,
  File,
  FileSpreadsheet,
  FileImage,
  Loader2,
  X,
  Check,
  RefreshCw,
  Cloud,
  FolderOpen,
  Database,
  Brain,
} from 'lucide-react';
import clsx from 'clsx';

const FILE_ICONS: Record<string, React.ReactNode> = {
  pdf: <FileText className="w-6 h-6 text-red-400" />,
  docx: <FileText className="w-6 h-6 text-blue-400" />,
  doc: <FileText className="w-6 h-6 text-blue-400" />,
  xlsx: <FileSpreadsheet className="w-6 h-6 text-emerald-400" />,
  xls: <FileSpreadsheet className="w-6 h-6 text-emerald-400" />,
  csv: <FileSpreadsheet className="w-6 h-6 text-emerald-400" />,
  txt: <File className="w-6 h-6 text-muted-foreground" />,
  pptx: <FileImage className="w-6 h-6 text-orange-400" />,
  ppt: <FileImage className="w-6 h-6 text-orange-400" />,
};

const STATUS_COLORS: Record<string, string> = {
  indexed: 'bg-emerald-500/20 text-emerald-400',
  processing: 'bg-cyan-500/20 text-cyan-400',
  pending: 'bg-blue-500/20 text-blue-400',
  failed: 'bg-red-500/20 text-red-400',
};

export function Documents() {
  const { user } = useAuthStore();
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement>(null);
  
  // Tab state
  const [activeTab, setActiveTab] = useState<'uploaded' | 'sharepoint' | 'database'>('uploaded');
  
  const [documents, setDocuments] = useState<EaipDocument[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterDepartment, setFilterDepartment] = useState<string>('');
  const [filterStatus, setFilterStatus] = useState<string>('');
  const [isUploading, setIsUploading] = useState(false);
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [departments, setDepartments] = useState<string[]>([]);
  const [uploadMetadata, setUploadMetadata] = useState({
    title: '',
    description: '',
    access_level: 'L1',
    tags: '',
    department: user?.department || '',
  });
  const [selectedDocument, setSelectedDocument] = useState<EaipDocument | null>(null);
  const [isProcessing, setIsProcessing] = useState<string | null>(null);
  // Document Intelligence panel (add-on, zero impact on existing features)
  const [intelligenceDoc, setIntelligenceDoc] = useState<EaipDocument | null>(null);

  // Check if user is admin (can upload to any department)
  const isAdmin = user?.is_super_admin || user?.is_dept_admin;

  useEffect(() => {
    loadDocuments();
    // Load departments for all users (used by filter dropdown)
    loadDepartments();
  }, [filterDepartment, filterStatus]);

  async function loadDepartments() {
    try {
      const result = await eaipDocumentsApi.getDepartments();
      setDepartments(result.departments);
    } catch (error) {
      console.error('Failed to load departments:', error);
      // Fallback to user's department
      if (user?.department) {
        setDepartments([user.department]);
      }
    }
  }

  // Auto-refresh when documents are being processed/indexed
  useEffect(() => {
    const hasProcessingDocs = documents.some(d =>
      d.status === 'processing' || d.status === 'pending'
    );
    
    if (hasProcessingDocs) {
      const interval = setInterval(() => {
        loadDocuments();
      }, 10000); // Refresh every 10 seconds when docs are processing
      
      return () => clearInterval(interval);
    }
  }, [documents]);

  async function loadDocuments() {
    setIsLoading(true);
    try {
      const params: Record<string, string> = {
        limit: '200',  // Show all documents (default was 50)
      };
      if (searchQuery) params.search = searchQuery;
      if (filterDepartment) params.department = filterDepartment;
      if (filterStatus) params.status = filterStatus;
      
      const result = await eaipDocumentsApi.list(params);
      setDocuments(result.documents);
    } catch (error) {
      console.error('Failed to load documents:', error);
    } finally {
      setIsLoading(false);
    }
  }

  function handleSearch() {
    loadDocuments();
  }

  function handleFileSelect(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    console.log('File selected:', file?.name, file?.size, file?.type);
    if (file) {
      setUploadFile(file);
      setUploadMetadata((prev) => ({
        ...prev,
        title: file.name.replace(/\.[^/.]+$/, ''),
      }));
      setShowUploadModal(true);
    }
    // Reset the input so the same file can be selected again
    e.target.value = '';
  }

  async function handleUpload() {
    if (!uploadFile) {
      alert('Please select a file first');
      return;
    }

    setIsUploading(true);
    try {
      const result = await eaipDocumentsApi.upload(uploadFile, uploadMetadata);
      console.log('Upload result:', result);
      setShowUploadModal(false);
      setUploadFile(null);
      setUploadMetadata({
        title: '',
        description: '',
        access_level: 'L1',
        tags: '',
        department: user?.department || '',
      });
      loadDocuments();
      alert(`Document uploaded successfully! Processing in background.`);
      // Refresh again after a few seconds to catch processing completion
      setTimeout(() => loadDocuments(), 3000);
      setTimeout(() => loadDocuments(), 10000);
    } catch (error) {
      console.error('Upload failed:', error);
      alert(`Upload failed: ${error instanceof Error ? error.message : 'Unknown error'}`);
    } finally {
      setIsUploading(false);
    }
  }

  async function handleDelete(docId: string, title: string) {
    if (!confirm(`Delete "${title}"?`)) return;

    try {
      await eaipDocumentsApi.delete(docId);
      setDocuments((docs) => docs.filter((d) => d.doc_id !== docId));
    } catch (error) {
      console.error('Delete failed:', error);
    }
  }

  async function handleDownload(docId: string, title: string, fileType: string) {
    try {
      await eaipDocumentsApi.download(docId, `${title}.${fileType}`);
    } catch (error) {
      console.error('Download failed:', error);
      alert('Failed to download file');
    }
  }

  async function handleView(doc: EaipDocument) {
    setSelectedDocument(doc);
  }

  async function handleReprocess(docId: string) {
    setIsProcessing(docId);
    try {
      const result = await eaipDocumentsApi.reprocess(docId);
      // Update the document in the list
      setDocuments(docs => docs.map(d => 
        d.doc_id === docId 
          ? { ...d, status: result.status, chunk_count: (result as any).chunk_count || d.chunk_count }
          : d
      ));
      const chunkCount = (result as any).chunk_count || 0;
      alert(`Document processed: ${chunkCount} chunks created`);
    } catch (error) {
      console.error('Reprocess failed:', error);
      alert('Failed to reprocess document');
    } finally {
      setIsProcessing(null);
    }
  }

  function formatFileSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  return (
    <div className="min-h-screen bg-background text-foreground">
      {/* Header */}
      <header className="h-16 border-b border-border flex items-center px-6 gap-4">
        <button
          onClick={() => navigate('/chat')}
          className="p-2 rounded-lg hover:bg-muted"
        >
          <ChevronLeft className="w-5 h-5" />
        </button>
        <FileText className="w-6 h-6 text-blue-400" />
        <h1 className="text-xl font-semibold">Documents</h1>
      </header>

      <main className="p-6 max-w-7xl mx-auto">
        {/* Tabs */}
        <div className="flex items-center gap-1 mb-6 p-1 bg-card/50 rounded-xl w-fit">
          <button
            onClick={() => setActiveTab('uploaded')}
            className={clsx(
              'flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors',
              activeTab === 'uploaded'
                ? 'bg-muted text-foreground'
                : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
            )}
          >
            <FolderOpen className="w-4 h-4" />
            Uploaded Documents
          </button>
          <button
            onClick={() => setActiveTab('sharepoint')}
            className={clsx(
              'flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors',
              activeTab === 'sharepoint'
                ? 'bg-muted text-foreground'
                : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
            )}
          >
            <Cloud className="w-4 h-4" />
            SharePoint
          </button>
          {isAdmin && (
            <button
              onClick={() => setActiveTab('database')}
              className={clsx(
                'flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors',
                activeTab === 'database'
                  ? 'bg-muted text-foreground'
                  : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
              )}
            >
              <Database className="w-4 h-4" />
              Database Sources
            </button>
          )}
        </div>

        {/* Database Tab */}
        {activeTab === 'database' ? (
          <DatabaseSourcesPanel />
        ) : activeTab === 'sharepoint' ? (
          <SharePointPanel onDocumentsSynced={loadDocuments} />
        ) : (
          <>
            {/* Actions Bar */}
        <div className="flex flex-wrap items-center gap-4 mb-6">
          {/* Search */}
          <div className="relative flex-1 min-w-[300px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search documents..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
              className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-card border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          {/* Filters */}
          <select
            value={filterDepartment}
            onChange={(e) => setFilterDepartment(e.target.value)}
            className="px-4 py-2.5 rounded-xl bg-card border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All Departments</option>
            {departments.map((dept) => (
              <option key={dept} value={dept}>{dept}</option>
            ))}
          </select>

          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            className="px-4 py-2.5 rounded-xl bg-card border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All Status</option>
            <option value="indexed">Indexed</option>
            <option value="processing">Processing</option>
            <option value="pending">Pending</option>
            <option value="failed">Failed</option>
          </select>

          {/* Refresh Button */}
          <button
            onClick={() => loadDocuments()}
            disabled={isLoading}
            className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-muted hover:bg-muted transition-colors disabled:opacity-50"
            title="Refresh document list"
          >
            <RefreshCw className={`w-5 h-5 ${isLoading ? 'animate-spin' : ''}`} />
          </button>

          {/* Upload Button */}
          <button
            onClick={() => fileInputRef.current?.click()}
            className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
          >
            <Upload className="w-5 h-5" />
            Upload
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx,.doc,.xlsx,.xls,.csv,.txt,.pptx,.ppt"
            onChange={handleFileSelect}
            className="hidden"
          />
        </div>

        {/* Documents Grid */}
        {isLoading ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="w-8 h-8 animate-spin text-blue-400" />
          </div>
        ) : documents.length === 0 ? (
          <div className="text-center py-16">
            <FileText className="w-16 h-16 text-muted-foreground mx-auto mb-4" />
            <h2 className="text-xl font-semibold mb-2">No documents found</h2>
            <p className="text-muted-foreground mb-6">Upload your first document to get started.</p>
            <button
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
            >
              <Upload className="w-5 h-5" />
              Upload Document
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {documents.map((doc) => {
              // Check if document is linked to SharePoint (from API field)
              const isFromSharePoint = doc.sharepoint_linked || doc.tags?.some(tag => 
                tag.toLowerCase().trim().includes('sharepoint')
              ) || doc.description?.toLowerCase().includes('sharepoint');
              
              return (
              <div
                key={doc.doc_id}
                className="bg-card rounded-xl border border-border p-5 hover:border-border transition-colors relative"
              >
                {/* Source indicator */}
                {isFromSharePoint && (
                  <div 
                    className="absolute top-3 right-3 cursor-pointer hover:scale-110 transition-transform" 
                    title={doc.sharepoint_web_url ? "Open in SharePoint" : "Synced from SharePoint"}
                    onClick={(e) => {
                      if (doc.sharepoint_web_url) {
                        e.stopPropagation();
                        window.open(doc.sharepoint_web_url, '_blank');
                      }
                    }}
                  >
                    <Cloud className={`w-4 h-4 text-cyan-400 ${doc.sharepoint_web_url ? 'hover:text-cyan-300' : ''}`} />
                  </div>
                )}
                
                <div className="flex items-start gap-4">
                  <div className="w-12 h-12 rounded-xl bg-muted flex items-center justify-center">
                    {FILE_ICONS[doc.file_type] || <File className="w-6 h-6 text-muted-foreground" />}
                  </div>
                  <div className="flex-1 min-w-0">
                    <h3 className="font-medium truncate" title={doc.title}>
                      {doc.title}
                    </h3>
                    <p className="text-sm text-muted-foreground truncate">
                      {doc.department} • {formatFileSize(doc.file_size)}
                    </p>
                  </div>
                </div>

                {doc.description && (
                  <p className="text-sm text-muted-foreground mt-3 line-clamp-2">
                    {doc.description}
                  </p>
                )}

                <div className="flex items-center gap-2 mt-4 flex-wrap">
                  <span className={clsx('px-2 py-1 rounded-lg text-xs', STATUS_COLORS[doc.status] || STATUS_COLORS.pending)}>
                    {doc.status === 'processing' && doc.chunk_count > 0 && doc.vectors_indexed > 0
                      ? `indexing ${doc.vectors_indexed}/${doc.chunk_count}`
                      : doc.status === 'processing'
                      ? 'processing…'
                      : doc.status}
                  </span>
                  <span className="px-2 py-1 rounded-lg text-xs bg-blue-500/20 text-blue-400">
                    {doc.access_level}
                  </span>
                  {isFromSharePoint && (
                    <span 
                      className={`px-2 py-1 rounded-lg text-xs bg-cyan-500/20 text-cyan-400 flex items-center gap-1 ${doc.sharepoint_web_url ? 'cursor-pointer hover:bg-cyan-500/30' : ''}`}
                      title={doc.sharepoint_web_url ? "Open in SharePoint" : "Synced from SharePoint"}
                      onClick={(e) => {
                        if (doc.sharepoint_web_url) {
                          e.stopPropagation();
                          window.open(doc.sharepoint_web_url, '_blank');
                        }
                      }}
                    >
                      <Cloud className="w-3 h-3" />
                      SharePoint
                    </span>
                  )}
                  {doc.status === 'indexed' && doc.chunk_count > 0 && (
                    <span className="text-xs text-muted-foreground">
                      {doc.chunk_count} chunks
                    </span>
                  )}
                </div>
                
                {/* Progress bar for processing status — real progress when available */}
                {doc.status === 'processing' && doc.chunk_count > 0 && doc.vectors_indexed > 0 && (
                  <div className="mt-2">
                    <div className="h-1.5 bg-muted rounded-full overflow-hidden">
                      <div
                        className="h-full bg-cyan-500 transition-all duration-500"
                        style={{ width: `${Math.min(100, (doc.vectors_indexed / doc.chunk_count) * 100)}%` }}
                      />
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      {Math.round((doc.vectors_indexed / doc.chunk_count) * 100)}% indexed ({doc.vectors_indexed}/{doc.chunk_count} chunks)
                    </p>
                  </div>
                )}
                {/* Pulse bar when processing but no progress data yet */}
                {doc.status === 'processing' && (doc.chunk_count === 0 || doc.vectors_indexed === 0) && (
                  <div className="mt-2">
                    <div className="h-1.5 bg-muted rounded-full overflow-hidden">
                      <div className="h-full bg-cyan-500/60 animate-pulse w-full" />
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">Extracting &amp; indexing document…</p>
                  </div>
                )}
                
                {/* Pending status - show loading indicator */}
                {doc.status === 'pending' && (
                  <div className="mt-2">
                    <div className="h-1.5 bg-muted rounded-full overflow-hidden">
                      <div className="h-full bg-cyan-500/50 animate-pulse w-full" />
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      Preparing to process...
                    </p>
                  </div>
                )}

                <div className="flex items-center gap-2 mt-4 pt-4 border-t border-border">
                  <button
                    onClick={() => handleView(doc)}
                    className="flex-1 flex items-center justify-center gap-2 px-3 py-2 rounded-lg hover:bg-muted text-sm text-muted-foreground transition-colors"
                    title="View Details"
                  >
                    <Eye className="w-4 h-4" />
                    View
                  </button>
                  <button
                    onClick={() => handleDownload(doc.doc_id, doc.title, doc.file_type)}
                    className="flex-1 flex items-center justify-center gap-2 px-3 py-2 rounded-lg hover:bg-muted text-sm text-muted-foreground transition-colors"
                    title="Download"
                  >
                    <Download className="w-4 h-4" />
                    Download
                  </button>
                  {/* Document Intelligence — only for admins on spreadsheet files */}
                  {isAdmin && ['xlsx', 'xls', 'csv'].includes(doc.file_type) && (
                    <button
                      onClick={() => setIntelligenceDoc(doc)}
                      className={clsx(
                        'p-2 rounded-lg transition-colors',
                        doc.doc_instructions
                          ? 'text-blue-400 hover:bg-blue-500/10'
                          : 'text-muted-foreground hover:bg-muted'
                      )}
                      title={doc.doc_instructions ? 'Document Intelligence configured' : 'Configure Document Intelligence'}
                    >
                      <Brain className="w-4 h-4" />
                    </button>
                  )}
                  <button
                    onClick={() => handleDelete(doc.doc_id, doc.title)}
                    className="p-2 rounded-lg hover:bg-muted text-red-400 transition-colors"
                    title="Delete"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
                {/* Always show reprocess option - useful when Qdrant sync is broken */}
                <button
                  onClick={() => handleReprocess(doc.doc_id)}
                  disabled={isProcessing === doc.doc_id}
                  className={`w-full mt-2 flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors disabled:opacity-50 ${
                    doc.status === 'failed' 
                      ? 'bg-red-500/20 text-red-400 hover:bg-red-500/30'
                      : doc.status === 'pending'
                      ? 'bg-amber-500/20 text-amber-400 hover:bg-amber-500/30'
                      : 'bg-muted/50 text-muted-foreground hover:bg-muted'
                  }`}
                >
                  {isProcessing === doc.doc_id ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <RefreshCw className="w-4 h-4" />
                  )}
                  {doc.status === 'failed' ? 'Retry Processing' : doc.status === 'pending' ? 'Process Now' : 'Reprocess'}
                </button>
              </div>
            );
            })}
          </div>
        )}
          </>
        )}
      </main>

      {/* Upload Modal */}
      {showUploadModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-card rounded-2xl border border-border w-full max-w-md p-6">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-xl font-semibold">Upload Document</h2>
              <button
                onClick={() => setShowUploadModal(false)}
                className="p-2 rounded-lg hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4">
              {/* File Preview */}
              <div className="flex items-center gap-3 p-4 rounded-xl bg-muted/50">
                {FILE_ICONS[uploadFile?.name.split('.').pop() || ''] || <File className="w-6 h-6 text-muted-foreground" />}
                <div className="flex-1 min-w-0">
                  <p className="font-medium truncate">{uploadFile?.name}</p>
                  <p className="text-sm text-muted-foreground">{formatFileSize(uploadFile?.size || 0)}</p>
                </div>
              </div>

              {/* Title */}
              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-2">Title</label>
                <input
                  type="text"
                  value={uploadMetadata.title}
                  onChange={(e) => setUploadMetadata((prev) => ({ ...prev, title: e.target.value }))}
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              {/* Description */}
              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-2">Description (optional)</label>
                <textarea
                  value={uploadMetadata.description}
                  onChange={(e) => setUploadMetadata((prev) => ({ ...prev, description: e.target.value }))}
                  rows={2}
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                />
              </div>

              {/* Access Level */}
              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-2">Access Level</label>
                <select
                  value={uploadMetadata.access_level}
                  onChange={(e) => setUploadMetadata((prev) => ({ ...prev, access_level: e.target.value }))}
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="L1">L1 - Public</option>
                  <option value="L2">L2 - Internal</option>
                  <option value="L3">L3 - Confidential</option>
                  <option value="L4">L4 - Restricted</option>
                </select>
              </div>

              {/* Department - Only selectable for admins */}
              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-2">Department</label>
                {isAdmin ? (
                  <select
                    value={uploadMetadata.department}
                    onChange={(e) => setUploadMetadata((prev) => ({ ...prev, department: e.target.value }))}
                    className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                  >
                    {departments.map((dept) => (
                      <option key={dept} value={dept}>{dept}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    value={user?.department || ''}
                    disabled
                    className="w-full px-4 py-2.5 rounded-xl bg-muted/50 border border-border text-muted-foreground cursor-not-allowed"
                  />
                )}
              </div>

              {/* Tags */}
              <div>
                <label className="block text-sm font-medium text-muted-foreground mb-2">Tags (comma separated)</label>
                <input
                  type="text"
                  value={uploadMetadata.tags}
                  onChange={(e) => setUploadMetadata((prev) => ({ ...prev, tags: e.target.value }))}
                  placeholder="policy, hr, onboarding"
                  className="w-full px-4 py-2.5 rounded-xl bg-muted border border-border text-foreground placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>

            {/* Actions */}
            <div className="flex gap-3 mt-6">
              <button
                onClick={() => setShowUploadModal(false)}
                className="flex-1 px-4 py-2.5 rounded-xl bg-muted hover:bg-muted transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleUpload}
                disabled={isUploading || !uploadMetadata.title}
                className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {isUploading ? (
                  <>
                    <Loader2 className="w-5 h-5 animate-spin" />
                    Uploading...
                  </>
                ) : (
                  <>
                    <Check className="w-5 h-5" />
                    Upload
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Document Intelligence Panel (add-on — zero impact on existing features) */}
      {intelligenceDoc && (
        <DocumentIntelligencePanel
          doc={intelligenceDoc}
          onClose={() => setIntelligenceDoc(null)}
          onSaved={(updatedDoc) => {
            // Update the doc in the list so the brain icon reflects configured state
            setDocuments(docs => docs.map(d => d.doc_id === updatedDoc.doc_id ? updatedDoc : d));
            setIntelligenceDoc(null);
          }}
        />
      )}

      {/* Document Detail Modal */}
      {selectedDocument && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-card rounded-2xl border border-border w-full max-w-lg p-6">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-xl font-semibold">Document Details</h2>
              <button
                onClick={() => setSelectedDocument(null)}
                className="p-2 rounded-lg hover:bg-muted"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4">
              {/* File Info */}
              <div className="flex items-center gap-4 p-4 rounded-xl bg-muted/50">
                <div className="w-14 h-14 rounded-xl bg-muted flex items-center justify-center">
                  {FILE_ICONS[selectedDocument.file_type] || <File className="w-7 h-7 text-muted-foreground" />}
                </div>
                <div className="flex-1 min-w-0">
                  <h3 className="font-semibold text-lg truncate" title={selectedDocument.title}>
                    {selectedDocument.title}
                  </h3>
                  <p className="text-sm text-muted-foreground">
                    {selectedDocument.file_type.toUpperCase()} • {formatFileSize(selectedDocument.file_size)}
                  </p>
                </div>
              </div>

              {/* Status & Info */}
              <div className="grid grid-cols-2 gap-4">
                <div className="p-3 rounded-xl bg-muted/50">
                  <p className="text-xs text-muted-foreground mb-1">Status</p>
                  <span className={clsx('px-2 py-1 rounded-lg text-xs', STATUS_COLORS[selectedDocument.status])}>
                    {selectedDocument.status}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-muted/50">
                  <p className="text-xs text-muted-foreground mb-1">Access Level</p>
                  <span className="px-2 py-1 rounded-lg text-xs bg-blue-500/20 text-blue-400">
                    {selectedDocument.access_level}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-muted/50">
                  <p className="text-xs text-muted-foreground mb-1">Department</p>
                  <p className="text-sm font-medium">{selectedDocument.department}</p>
                </div>
                <div className="p-3 rounded-xl bg-muted/50">
                  <p className="text-xs text-muted-foreground mb-1">Chunks</p>
                  <p className="text-sm font-medium">{selectedDocument.chunk_count || 0}</p>
                </div>
              </div>

              {/* Description */}
              {selectedDocument.description && (
                <div className="p-3 rounded-xl bg-muted/50">
                  <p className="text-xs text-muted-foreground mb-1">Description</p>
                  <p className="text-sm">{selectedDocument.description}</p>
                </div>
              )}

              {/* Summary */}
              {selectedDocument.summary && (
                <div className="p-3 rounded-xl bg-muted/50">
                  <p className="text-xs text-muted-foreground mb-1">AI Summary</p>
                  <div className="max-h-40 overflow-y-auto">
                    <p className="text-sm text-muted-foreground">{selectedDocument.summary}</p>
                  </div>
                </div>
              )}

              {/* Tags */}
              {selectedDocument.tags && selectedDocument.tags.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {selectedDocument.tags.map((tag: string, idx: number) => (
                    <span key={idx} className="px-2 py-1 rounded-lg text-xs bg-muted text-muted-foreground">
                      #{tag}
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* Actions */}
            <div className="flex gap-3 mt-6">
              <button
                onClick={() => {
                  handleDownload(selectedDocument.doc_id, selectedDocument.title, selectedDocument.file_type);
                  setSelectedDocument(null);
                }}
                className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-muted hover:bg-muted transition-colors"
              >
                <Download className="w-5 h-5" />
                Download
              </button>
              <button
                onClick={async () => {
                  try {
                    // If SharePoint linked, open SharePoint URL directly
                    if (selectedDocument.sharepoint_web_url) {
                      window.open(selectedDocument.sharepoint_web_url, '_blank');
                      return;
                    }
                    
                    // For local files, get the blob and create URL with proper MIME type
                    const mimeTypes: Record<string, string> = {
                      'pdf': 'application/pdf',
                      'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                      'xls': 'application/vnd.ms-excel',
                      'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                      'doc': 'application/msword',
                      'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
                      'ppt': 'application/vnd.ms-powerpoint',
                      'txt': 'text/plain',
                      'csv': 'text/csv',
                      'json': 'application/json',
                      'html': 'text/html',
                      'md': 'text/markdown',
                    };
                    
                    const blob = await eaipDocumentsApi.preview(selectedDocument.doc_id);
                    const mimeType = mimeTypes[selectedDocument.file_type?.toLowerCase()] || blob.type || 'application/octet-stream';
                    const typedBlob = new Blob([blob], { type: mimeType });
                    const url = URL.createObjectURL(typedBlob);
                    
                    // For viewable types (PDF, images, text), open in new tab
                    // For others (Excel, Word), trigger download instead
                    const viewableTypes = ['pdf', 'txt', 'html', 'md', 'json', 'csv'];
                    if (viewableTypes.includes(selectedDocument.file_type?.toLowerCase())) {
                      window.open(url, '_blank');
                    } else {
                      // For non-viewable types, trigger download with proper filename
                      const a = document.createElement('a');
                      a.href = url;
                      a.download = `${selectedDocument.title}.${selectedDocument.file_type}`;
                      document.body.appendChild(a);
                      a.click();
                      document.body.removeChild(a);
                      URL.revokeObjectURL(url);
                    }
                  } catch (err) {
                    console.error('Preview error:', err);
                    alert('Failed to open document');
                  }
                }}
                className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-500 hover:bg-blue-600 transition-colors"
              >
                <Eye className="w-5 h-5" />
                Open File
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
