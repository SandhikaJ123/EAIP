/**
 * EAIP Chat Page
 * 
 * Main chatbot interface with conversation history.
 */

import { useState, useEffect, useRef, useMemo } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuthStore } from '@/stores/authStore';
import { useChatStore } from '@/stores/chatStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { eaipQueryApi, eaipConversationsApi, eaipSettingsApi, eaipDocumentsApi, DocumentSuggestion, getRateLimitInfo, onRateLimitChange, RateLimitInfo, UserMemoryItem } from '@/lib/eaipApi';
import { ContextPicker, ContextSelection } from '@/components/ContextPicker';
import { ExcelResponseCard } from '@/components/chat/ExcelResponseCard';
import { DBResponseCard, DatabaseQueryResponse } from '@/components/chat/DBResponseCard';
import { DocCandidatesCard } from '@/components/chat/DocCandidatesCard';
import {
  MessageSquare,
  Send,
  Plus,
  Pin,
  Trash2,
  Archive,
  ThumbsUp,
  ThumbsDown,
  FileText,
  BarChart3,
  FileOutput,
  PenLine,
  Loader2,
  Search,
  Brain,
  Menu,
  X,
  Clock,
  DollarSign,
  FolderOpen,
  Shield,
  Upload,
  Users,
  Copy,
  Check,
  RefreshCw,
  AlertCircle,
  Download,
  Edit3,
  Sparkles,
} from 'lucide-react';
import clsx from 'clsx';

/**
 * Sanitize HTML to prevent XSS attacks while allowing safe formatting tags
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

/**
 * Extract plain text from HTML for copy functionality
 */
function stripHtmlToText(html: string): string {
  if (!html) return '';
  
  // Create temp element to extract text content
  if (typeof document !== 'undefined') {
    const tempDiv = document.createElement('div');
    tempDiv.innerHTML = html;
    return tempDiv.textContent || tempDiv.innerText || '';
  }
  
  // Fallback: strip HTML tags using regex
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/**
 * Copy button component for chat messages
 */
function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  
  const handleCopy = () => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };
  
  return (
    <button
      onClick={handleCopy}
      className="absolute top-2 right-2 p-1.5 rounded-md bg-muted hover:bg-muted text-muted-foreground hover:text-slate-200 opacity-0 group-hover/msg:opacity-100 transition-opacity"
      title={copied ? 'Copied!' : 'Copy'}
    >
      {copied ? (
        <Check className="h-3.5 w-3.5 text-green-400" />
      ) : (
        <Copy className="h-3.5 w-3.5" />
      )}
    </button>
  );
}

const ENGINE_ICONS: Record<string, React.ReactNode> = {
  document: <FileText className="w-4 h-4" />,
  analytics: <BarChart3 className="w-4 h-4" />,
  generation: <PenLine className="w-4 h-4" />,
  file: <FileOutput className="w-4 h-4" />,
};

const ENGINE_COLORS: Record<string, string> = {
  document: 'bg-blue-500/20 text-blue-400 border-blue-500/30',
  analytics: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30',
  generation: 'bg-purple-500/20 text-purple-400 border-purple-500/30',
  file: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
  general: 'bg-muted/20 text-muted-foreground border-slate-500/30',
};

export function Chat() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { user, logout } = useAuthStore();
  const {
    conversations,
    currentConversation,
    currentFilterContext,
    turns,
    isLoading,
    isSending,
    sendingStatus,
    error,
    lastFailedMessage,
    loadConversations,
    selectConversation,
    createConversation,
    deleteConversation,
    sendMessage,
    retryLastMessage,
    pinConversation,
    archiveConversation,
    submitFeedback,
    deleteTurn,
    updateFilterContext,
  } = useChatStore();

  const [input, setInput] = useState('');
  const [showSidebar, setShowSidebar] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [documentSuggestions, setDocumentSuggestions] = useState<DocumentSuggestion[]>([]);
  const [quickActions, setQuickActions] = useState<DocumentSuggestion[]>([]);
  const [rateLimitInfo, setRateLimitInfo] = useState<RateLimitInfo>(getRateLimitInfo());
  const [showMemories, setShowMemories] = useState(false);
  const [memories, setMemories] = useState<UserMemoryItem[]>([]);
  const [loadingMemories, setLoadingMemories] = useState(false);
  const [editingTurnId, setEditingTurnId] = useState<string | null>(null);
  const [editContent, setEditContent] = useState('');
  const [conversationState, setConversationState] = useState<{
    current_topic?: string;
    turn_count?: number;
    last_intent?: string;
  } | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Subscribe to rate limit changes
  useEffect(() => {
    return onRateLimitChange(setRateLimitInfo);
  }, []);

  // Deep-link handler: ?view=<id>&vname=<name>&q=<query>
  // Triggered when user clicks a query chip in DatabaseSourcesPanel
  useEffect(() => {
    const viewId   = searchParams.get('view');
    const viewName = searchParams.get('vname') || '';
    const query    = searchParams.get('q');
    if (!viewId || !query) return;

    // Clear URL params immediately to prevent re-trigger
    setSearchParams({}, { replace: true });

    // Set DB view in filter context and send the query
    const autoSubmit = async () => {
      try {
        updateFilterContext({
          source_filter: 'database',
          db_views: [{ view_id: viewId, view_name: viewName, department: '' }],
          documents: [],
          department: null,
          locked: true,
          selected_sheet: null,
        });
        // Small delay to let filter context settle
        await new Promise(r => setTimeout(r, 100));
        await sendMessage(query, {
          source_filter: 'database',
          db_view_ids: [viewId],
        });
      } catch (e) {
        console.error('Deep-link auto-submit failed:', e);
      }
    };
    autoSubmit();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // run once on mount

  // Load memories when panel is opened

  const loadMemories = async () => {
    if (loadingMemories) return;
    setLoadingMemories(true);
    try {
      const result = await eaipSettingsApi.getMemories();
      setMemories(result.memories);
    } catch (err) {
      console.error('Failed to load memories:', err);
    } finally {
      setLoadingMemories(false);
    }
  };

  const handleDeleteMemory = async (id: string) => {
    try {
      await eaipSettingsApi.deleteMemory(id);
      setMemories(prev => prev.filter(m => m.id !== id));
    } catch (err) {
      console.error('Failed to delete memory:', err);
    }
  };

  // Start editing a user message
  const startEditMessage = (turnId: string, content: string) => {
    setEditingTurnId(turnId);
    setEditContent(content);
  };

  // Cancel editing
  const cancelEdit = () => {
    setEditingTurnId(null);
    setEditContent('');
  };

  // Save edited message - deletes Q+A pair and resends
  const saveEditedMessage = async (turnId: string) => {
    if (!editContent.trim() || isSending) return;
    
    const newContent = editContent.trim();
    cancelEdit();
    
    // Find the user turn's index to locate the assistant response after it
    const turnIndex = turns.findIndex(t => t.id === turnId);
    if (turnIndex === -1) return;
    
    // Check for assistant reply after this user message
    const nextTurn = turns[turnIndex + 1];
    if (nextTurn && nextTurn.role === 'assistant') {
      // Delete the assistant reply (backend also deletes preceding user message)
      await deleteTurn(nextTurn.id);
    } else {
      // No assistant reply yet - just delete the user message directly
      await deleteTurn(turnId);
    }
    
    // Send the edited message
    await sendMessage(newContent, {
      doc_ids: currentFilterContext.documents.map(d => d.doc_id),
      department: currentFilterContext.department,
    });
  };

  // Convert FilterContext to ContextSelection format for ContextPicker
  const contextSelection: ContextSelection = useMemo(() => ({
    documents: currentFilterContext.documents,
    department: currentFilterContext.department,
    locked: currentFilterContext.locked,
    selected_sheet: currentFilterContext.selected_sheet || null,
    source_filter: currentFilterContext.source_filter || 'auto',
    db_views: currentFilterContext.db_views || [],
  }), [currentFilterContext]);
  
  // Handler for ContextPicker changes - updates per-conversation filter context
  const handleContextSelectionChange = (newSelection: ContextSelection) => {
    updateFilterContext({
      documents: newSelection.documents,
      department: newSelection.department,
      locked: newSelection.locked,
      selected_sheet: newSelection.selected_sheet,
      source_filter: newSelection.source_filter,
      db_views: newSelection.db_views,
    });
    // Return focus to textarea so user can start typing immediately
    setTimeout(() => textareaRef.current?.focus(), 50);
  };

  useEffect(() => {
    loadConversations();
    loadSuggestions();
  }, [loadConversations]);

  async function loadSuggestions() {
    try {
      const response = await eaipQueryApi.getSuggestions();
      setDocumentSuggestions(response.document_suggestions);
      setQuickActions(response.quick_actions);
    } catch (error) {
      console.error('Failed to load suggestions:', error);
      // Fallback to empty arrays - will show default message
    }
  }

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    
    // Check for conversation state from window (set by SSE handler)
    const windowState = (window as unknown as { __eaip_conv_state?: {
      current_topic?: string;
      turn_count?: number;
      last_intent?: string;
    } }).__eaip_conv_state;
    if (windowState) {
      setConversationState(windowState);
    }
  }, [turns]);

  const handleSend = async () => {
    if (!input.trim() || isSending) return;
    const message = input.trim();
    setInput('');
    
    // Determine selected document type for Excel engine routing
    const firstDoc = contextSelection.documents[0];
    const selectedDocType = firstDoc?.file_type?.toLowerCase() || 
      (firstDoc?.title?.split('.').pop()?.toLowerCase()) || null;
    
    // Prepare context filters
    const contextFilters = {
      doc_ids: contextSelection.documents.length > 0 
        ? contextSelection.documents.map(d => d.doc_id) 
        : undefined,
      department: contextSelection.department,
      selected_doc_type: selectedDocType,
      excel_sheet_filter: contextSelection.selected_sheet,
      source_filter: contextSelection.source_filter,
      // Only send db_view_ids when explicitly in database mode — guards against
      // stale db_views persisting in the store after switching source_filter.
      db_view_ids: contextSelection.source_filter === 'database' && contextSelection.db_views.length > 0
        ? contextSelection.db_views.map(v => v.view_id)
        : undefined,
    };

    await sendMessage(message, contextFilters);
    // Context persists automatically when selection exists (auto-locked)
    // User clicks "Clear" to reset and search all documents
  };

  // Auto-send when chip is clicked (bypasses input state)
  const handleChipClick = async (prompt: string) => {
    if (isSending) return;
    setInput('');  // Clear any existing input

    const firstDoc = contextSelection.documents[0];
    const selectedDocType = firstDoc?.file_type?.toLowerCase() ||
      (firstDoc?.title?.split('.').pop()?.toLowerCase()) || null;

    // If no documents manually selected, carry doc_ids from the most recent
    // assistant turn's sources (populated by the discovery gate auto-skip).
    let inheritedDocIds: string[] | undefined;
    if (contextSelection.documents.length === 0) {
      const lastAssistantTurn = [...turns].reverse().find(
        (t: any) => t.role === 'assistant' && t.sources && t.sources.length > 0
      );
      if (lastAssistantTurn?.sources) {
        const ids = [...new Set(
          lastAssistantTurn.sources.map((s: any) => s.doc_id).filter(Boolean)
        )] as string[];
        if (ids.length > 0) inheritedDocIds = ids;
      }
    }

    const contextFilters = {
      doc_ids: contextSelection.documents.length > 0
        ? contextSelection.documents.map(d => d.doc_id)
        : inheritedDocIds,
      department: contextSelection.department,
      selected_doc_type: selectedDocType,
      source_filter: contextSelection.source_filter,
      db_view_ids: contextSelection.source_filter === 'database' && contextSelection.db_views.length > 0
        ? contextSelection.db_views.map(v => v.view_id)
        : undefined,
      excel_sheet_filter: contextSelection.selected_sheet,
    };

    await sendMessage(prompt, contextFilters);
  };

  // Handle document suggestion chip click - sets context then sends
  const handleDocSuggestionClick = async (suggestion: { prompt: string; doc_id?: string; label: string }) => {
    if (isSending) return;
    setInput('');

    // Build context filters for this specific document
    const docTitle = suggestion.label.replace(/^(Summarize|Search in|Details|About):\s*/i, '');
    const contextFilters = {
      doc_ids: suggestion.doc_id ? [suggestion.doc_id] : undefined,
      department: null,
      selected_doc_type: null,
      excel_sheet_filter: null,
    };

    // Update the filter context in store for display
    if (suggestion.doc_id) {
      updateFilterContext({
        documents: [{
          doc_id: suggestion.doc_id,
          title: docTitle,
          department: '',
          file_type: undefined,
        }],
        department: null,
        locked: false,
        selected_sheet: null,
      });
    }

    await sendMessage(suggestion.prompt, contextFilters);
  };

  const handleExportConversation = async (convId: string, convTitle: string) => {
    try {
      const result = await eaipConversationsApi.export(convId, 'markdown');
      if (result.content) {
        const blob = new Blob([result.content], { type: 'text/markdown' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = result.filename || `${convTitle}.md`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }
    } catch (err) {
      console.error('Failed to export conversation:', err);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const filteredConversations = conversations.filter((c) => {
    const query = searchQuery.toLowerCase();
    return (
      c.title.toLowerCase().includes(query) ||
      (c.last_message_preview?.toLowerCase().includes(query) ?? false)
    );
  });

  return (
    <div className="flex h-screen bg-background text-foreground">
      {/* Sidebar */}
      <aside
        className={clsx(
          'w-80 bg-card border-r border-border flex flex-col transition-all duration-300',
          showSidebar ? 'translate-x-0' : '-translate-x-full absolute z-20 h-full'
        )}
      >
        {/* Header */}
        <div className="p-4 border-b border-border">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              {useSettingsStore.getState().logoUrl ? (
                <img
                  src={useSettingsStore.getState().logoUrl}
                  alt="Logo"
                  className="w-8 h-8 object-contain"
                />
              ) : (
                <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-500 to-cyan-400 flex items-center justify-center">
                  <Brain className="w-5 h-5 text-white" />
                </div>
              )}
              <span className="font-semibold">{useSettingsStore.getState().productName || 'EAIP'}</span>
            </div>
            <button
              onClick={() => setShowSidebar(false)}
              className="p-1.5 rounded-lg hover:bg-muted lg:hidden"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          <button
            onClick={() => {
              // Guard: don't create a new session if the current one has no messages yet.
              // A session is auto-created when the first message is sent (sendMessage handles this).
              if (turns.length === 0) return;
              createConversation();
            }}
            disabled={turns.length === 0}
            className="w-full py-2.5 px-4 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-400 text-white font-medium flex items-center justify-center gap-2 hover:opacity-90 transition-opacity disabled:opacity-40 disabled:cursor-not-allowed"
            title={turns.length === 0 ? 'Start chatting first before opening a new session' : 'New Chat'}
          >
            <Plus className="w-5 h-5" />
            New Chat
          </button>
        </div>

        {/* Search */}
        <div className="p-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search conversations..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 pr-4 py-2 rounded-xl bg-muted/50 border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>

        {/* Conversation List */}
        <div className="flex-1 overflow-y-auto px-2">
          {isLoading && conversations.length === 0 ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="w-6 h-6 animate-spin text-blue-400" />
            </div>
          ) : filteredConversations.length === 0 ? (
            <p className="text-center text-muted-foreground py-8">No conversations</p>
          ) : (
            <div className="space-y-1">
              {filteredConversations.map((conv) => (
                <div
                  key={conv.id}
                  className={clsx(
                    'group relative rounded-xl p-3 cursor-pointer transition-colors',
                    currentConversation === conv.id
                      ? 'bg-muted'
                      : 'hover:bg-muted/50'
                  )}
                  onClick={() => selectConversation(conv.id)}
                >
                  <div className="flex items-start gap-3">
                    <MessageSquare className="w-5 h-5 text-muted-foreground mt-0.5 flex-shrink-0" />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-medium truncate">{conv.title}</span>
                        {conv.is_pinned && (
                          <Pin className="w-3 h-3 text-blue-400 flex-shrink-0" />
                        )}
                      </div>
                      {conv.last_message_preview && (
                        <p className="text-sm text-muted-foreground truncate mt-0.5">
                          {(() => {
                            const tmp = document.createElement('div');
                            tmp.innerHTML = conv.last_message_preview.replace(/<[^>]*>/g, '');
                            return tmp.textContent || tmp.innerText || '';
                          })()}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Actions */}
                  <div className="absolute right-2 top-2 hidden group-hover:flex items-center gap-1">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        pinConversation(conv.id, !conv.is_pinned);
                      }}
                      className="p-1.5 rounded-lg hover:bg-muted"
                      title={conv.is_pinned ? 'Unpin' : 'Pin'}
                    >
                      <Pin className={clsx('w-4 h-4', conv.is_pinned && 'text-blue-400')} />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        archiveConversation(conv.id);
                      }}
                      className="p-1.5 rounded-lg hover:bg-muted"
                      title="Archive"
                    >
                      <Archive className="w-4 h-4" />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleExportConversation(conv.id, conv.title);
                      }}
                      className="p-1.5 rounded-lg hover:bg-muted"
                      title="Export"
                    >
                      <Download className="w-4 h-4" />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        if (confirm('Delete this conversation?')) {
                          deleteConversation(conv.id);
                        }
                      }}
                      className="p-1.5 rounded-lg hover:bg-muted text-red-400"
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

        {/* Navigation Links */}
        <div className="px-4 py-2 border-t border-border">
          <button
            onClick={() => navigate('/documents')}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-muted-foreground hover:bg-muted transition-colors"
          >
            <FolderOpen className="w-5 h-5" />
            <span>Documents</span>
          </button>
          <button
            onClick={() => navigate('/demi')}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-muted-foreground hover:bg-muted transition-colors"
          >
            <Sparkles className="w-5 h-5" />
            <span>Demi</span>
          </button>
          {(user?.is_super_admin || user?.is_dept_admin) && (
            <button
              onClick={() => navigate('/admin')}
              className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-muted-foreground hover:bg-muted transition-colors"
            >
              <Shield className="w-5 h-5" />
              <span>Admin</span>
            </button>
          )}
          
          {/* Memory Section (hidden: user memory is switched off) */}
          {false && (<>
          <button
            onClick={() => {
              setShowMemories(!showMemories);
              if (!showMemories && memories.length === 0) loadMemories();
            }}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-muted-foreground hover:bg-muted transition-colors"
          >
            <Brain className="w-5 h-5" />
            <span>What I know about you</span>
            {memories.length > 0 && (
              <span className="ml-auto text-xs bg-blue-500/20 text-blue-400 px-1.5 py-0.5 rounded">
                {memories.length}
              </span>
            )}
          </button>
          
          {showMemories && (
            <div className="mt-2 bg-muted/30 rounded-lg p-2 max-h-48 overflow-y-auto">
              {loadingMemories ? (
                <div className="flex items-center justify-center py-4">
                  <Loader2 className="w-4 h-4 animate-spin text-muted-foreground" />
                </div>
              ) : memories.length === 0 ? (
                <p className="text-xs text-muted-foreground text-center py-3">
                  No memories yet. I'll learn your preferences as we chat!
                </p>
              ) : (
                <div className="space-y-2">
                  {memories.slice(0, 10).map((m) => (
                    <div key={m.id} className="flex items-start gap-2 text-xs group">
                      <span className="text-muted-foreground">{m.topic}:</span>
                      <span className="flex-1 text-foreground">{m.fact}</span>
                      <button
                        onClick={() => handleDeleteMemory(m.id)}
                        className="opacity-0 group-hover:opacity-100 text-red-400 hover:text-red-500"
                        title="Forget this"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                  {memories.length > 10 && (
                    <p className="text-xs text-muted-foreground text-center">
                      +{memories.length - 10} more
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
          </>)}
        </div>

        {/* User */}
        <div className="p-4 border-t border-border">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-full bg-gradient-to-br from-blue-500 to-cyan-400 flex items-center justify-center font-medium">
              {user?.name?.charAt(0).toUpperCase() || 'U'}
            </div>
            <div className="flex-1 min-w-0">
              <p className="font-medium truncate">{user?.name}</p>
              <p className="text-sm text-muted-foreground truncate">{user?.department}</p>
            </div>
            <button
              onClick={logout}
              className="text-sm text-muted-foreground hover:text-foreground"
            >
              Logout
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 flex flex-col">
        {/* Header */}
        <header className="h-14 border-b border-border flex items-center px-4 gap-4">
          {!showSidebar && (
            <button
              onClick={() => setShowSidebar(true)}
              className="p-2 rounded-lg hover:bg-muted"
            >
              <Menu className="w-5 h-5" />
            </button>
          )}
          <h1 className="font-semibold">
            {currentConversation
              ? conversations.find((c) => c.id === currentConversation)?.title || 'Chat'
              : 'New Chat'}
          </h1>
        </header>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-4">
          {turns.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center">
              <div className="w-20 h-20 rounded-2xl bg-gradient-to-br from-blue-500/20 to-cyan-400/20 flex items-center justify-center mb-6">
                <Brain className="w-10 h-10 text-blue-400" />
              </div>
              <h2 className="text-2xl font-semibold mb-2">How can I help you today?</h2>
              <p className="text-muted-foreground max-w-md mb-8">
                {documentSuggestions.length > 0 
                  ? "Here are some suggestions based on your documents:" 
                  : "Ask me about documents, analyze data, generate content, or export files."}
              </p>

              {/* Document-based Suggestions */}
              {documentSuggestions.length > 0 && (
                <div className="w-full max-w-2xl mb-6">
                  <h3 className="text-sm font-medium text-muted-foreground mb-3 text-left">📄 Your Documents</h3>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {documentSuggestions.map((suggestion, idx) => (
                      <button
                        key={idx}
                        onClick={() => handleDocSuggestionClick(suggestion)}
                        className="flex items-center gap-3 p-3 rounded-xl bg-card border border-border hover:border-blue-500/50 hover:bg-card/80 transition-colors text-left"
                      >
                        <div className={clsx('p-2 rounded-lg', ENGINE_COLORS[suggestion.engine] || ENGINE_COLORS.document)}>
                          <FileText className="w-4 h-4" />
                        </div>
                        <span className="text-sm truncate">{suggestion.label}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Quick Actions */}
              <div className="w-full max-w-2xl">
                <h3 className="text-sm font-medium text-muted-foreground mb-3 text-left">⚡ Quick Actions</h3>
                <div className="grid grid-cols-2 gap-3">
                  {(quickActions.length > 0 ? quickActions : [
                    { icon: 'FileText', label: 'Search Documents', engine: 'document', prompt: 'What documents are available?' },
                    { icon: 'BarChart3', label: 'Analyze Data', engine: 'analytics', prompt: 'Show usage statistics' },
                    { icon: 'PenLine', label: 'Generate Content', engine: 'generation', prompt: 'Help me write a summary' },
                    { icon: 'FileOutput', label: 'Export Files', engine: 'file', prompt: 'Export data to Excel' },
                  ]).map((action, idx) => {
                    const IconComponent = {
                      FileText,
                      BarChart3,
                      PenLine,
                      FileOutput,
                      Search,
                      Upload,
                      Users,
                      Shield,
                    }[action.icon] || FileText;
                    
                    return (
                      <button
                        key={idx}
                        onClick={() => handleChipClick(action.prompt)}
                        className="flex items-center gap-3 p-4 rounded-xl bg-card border border-border hover:border-border transition-colors text-left"
                      >
                        <div className={clsx('p-2 rounded-lg', ENGINE_COLORS[action.engine] || ENGINE_COLORS.general)}>
                          <IconComponent className="w-5 h-5" />
                        </div>
                        <span className="text-sm">{action.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          ) : (
            <div className="max-w-4xl mx-auto space-y-6">
              {/* Conversation Context Indicator */}
              {conversationState?.current_topic && (
                <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-blue-500/10 border border-blue-500/20 text-sm text-blue-400">
                  <MessageSquare className="w-4 h-4" />
                  <span>Current topic: <strong>{conversationState.current_topic}</strong></span>
                  {conversationState.turn_count && conversationState.turn_count > 1 && (
                    <span className="text-blue-400/60">• {conversationState.turn_count} turns</span>
                  )}
                </div>
              )}
              {turns.map((turn) => (
                <div
                  key={turn.id}
                  className={clsx(
                    'flex gap-4',
                    turn.role === 'user' && 'flex-row-reverse'
                  )}
                >
                  {/* Avatar */}
                  <div
                    className={clsx(
                      'w-10 h-10 rounded-full flex-shrink-0 flex items-center justify-center font-medium',
                      turn.role === 'user'
                        ? 'bg-gradient-to-br from-blue-500 to-cyan-400'
                        : 'bg-muted'
                    )}
                  >
                    {turn.role === 'user' ? (
                      user?.name?.charAt(0).toUpperCase() || 'U'
                    ) : (
                      <Brain className="w-5 h-5 text-blue-400" />
                    )}
                  </div>

                  {/* Message */}
                  <div
                    className={clsx(
                      'flex-1 max-w-[80%]',
                      turn.role === 'user' && 'text-right'
                    )}
                  >
                    {/* Engine badge */}
                    {turn.engine && turn.role === 'assistant' && (
                      <div className="flex items-center gap-2 mb-2">
                        <span
                          className={clsx(
                            'inline-flex items-center gap-1.5 px-2 py-1 rounded-lg text-xs font-medium border',
                            ENGINE_COLORS[turn.engine] || ENGINE_COLORS.general
                          )}
                        >
                          {ENGINE_ICONS[turn.engine]}
                          {turn.engine.charAt(0).toUpperCase() + turn.engine.slice(1)} Engine
                        </span>
                      </div>
                    )}

                    {/* Content */}
                    <div
                      className={clsx(
                        'rounded-2xl p-4 relative group/msg',
                        turn.role === 'user'
                          ? 'bg-blue-600 text-white inline-block'
                          : 'bg-card'
                      )}
                    >
                      {turn.role === 'assistant' && (
                        <CopyButton text={stripHtmlToText(turn.content)} />
                      )}
                      {/* Query Understanding Display (Copilot-style) */}
                      {turn.role === 'assistant' && turn.understood_as && (
                        <div className="mb-3 text-xs text-muted-foreground/70 italic border-l-2 border-blue-500/30 pl-2">
                          <Brain className="w-3 h-3 inline mr-1" />
                          {turn.understood_as}
                        </div>
                      )}
                      {/* Quality Warning Banner */}
                      {turn.role === 'assistant' && turn.quality_warning && (
                        <div className="mb-3 px-3 py-2 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg text-xs text-amber-700 dark:text-amber-300 flex items-center gap-2">
                          <AlertCircle className="h-3.5 w-3.5 flex-shrink-0" />
                          <span>{turn.quality_warning}</span>
                        </div>
                      )}
                      {turn.role === 'user' ? (
                        editingTurnId === turn.id ? (
                          // Editing mode
                          <div className="min-w-[300px]">
                            <textarea
                              value={editContent}
                              onChange={(e) => setEditContent(e.target.value)}
                              className="w-full bg-blue-700 text-white text-sm rounded-lg p-2 border border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-300 resize-none"
                              rows={3}
                              autoFocus
                            />
                            <div className="flex justify-end gap-2 mt-2">
                              <button
                                onClick={cancelEdit}
                                className="px-3 py-1 text-xs bg-blue-700 hover:bg-blue-800 rounded-lg transition-colors"
                              >
                                Cancel
                              </button>
                              <button
                                onClick={() => saveEditedMessage(turn.id)}
                                disabled={!editContent.trim() || isSending}
                                className="px-3 py-1 text-xs bg-white text-blue-600 rounded-lg hover:bg-blue-50 disabled:opacity-50 transition-colors flex items-center gap-1"
                              >
                                <Send className="w-3 h-3" />
                                Re-send
                              </button>
                            </div>
                          </div>
                        ) : (
                          // View mode
                          <div className="relative">
                            <div className="text-sm max-w-none whitespace-pre-wrap pr-6">
                              {turn.content}
                            </div>
                            <button
                              onClick={() => startEditMessage(turn.id, turn.content)}
                              className="absolute -right-1 top-0 p-1 rounded opacity-0 group-hover/msg:opacity-100 transition-opacity hover:bg-blue-700"
                              title="Edit message"
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        )
                      ) : (
                        <>
                          {/* Document Candidates Card (Discovery Gate) */}
                          {turn.doc_candidates && turn.doc_candidates.length > 0 && (
                            <div className="mb-4">
                              <DocCandidatesCard
                                candidates={turn.doc_candidates}
                                originalQuery={turns[turns.indexOf(turn) - 1]?.content ?? ''}
                                onConfirm={(docIds) => {
                                  const originalQuery = turns[turns.indexOf(turn) - 1]?.content ?? '';
                                  // Re-send the query with selected doc_ids as context filter
                                  sendMessage(originalQuery, { doc_ids: docIds });
                                }}
                              />
                            </div>
                          )}
                          {/* Database Response Card (if Database engine response) */}
                          {turn.database_response && (
                            <div className="mb-4">
                              <DBResponseCard response={turn.database_response as DatabaseQueryResponse} />
                            </div>
                          )}

                          {/* Excel Response Card (if Excel engine response) */}
                          {turn.excel_response && (
                            <div className="mb-4">
                              <ExcelResponseCard response={turn.excel_response} />
                            </div>
                          )}
                          
                          {/* Text content - skip if excel/db response has full content */}
                          {(!turn.excel_response || !turn.excel_response.insights?.length) && !turn.database_response && (
                            <div 
                              className="eaip-response-content text-sm max-w-none"
                              dangerouslySetInnerHTML={{ __html: sanitizeHtml(turn.content) }}
                            />
                          )}
                        </>
                      )}
                    </div>

                    {/* Sources */}
                    {turn.sources && turn.sources.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        {turn.sources.map((source, i) => {
                          const docName = source.doc_name || `Document ${i + 1}`;
                          return (
                            <button
                              key={i}
                              onClick={async () => {
                                try {
                                  await eaipDocumentsApi.download(source.doc_id, docName);
                                } catch (error) {
                                  console.error('Download failed:', error);
                                }
                              }}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-muted/50 text-xs text-muted-foreground hover:bg-muted/50 hover:text-blue-300 cursor-pointer transition-colors"
                              title={`Download ${docName}`}
                            >
                              <FileText className="w-3 h-3" />
                              {docName}
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {/* Downloadable File Button */}
                    {turn.role === 'assistant' && turn.downloadable_file && (
                      <div className="mt-3">
                        <button
                          onClick={() => {
                            const file = turn.downloadable_file!;
                            const blob = new Blob([file.content], { type: file.mime_type });
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url;
                            a.download = file.filename;
                            document.body.appendChild(a);
                            a.click();
                            document.body.removeChild(a);
                            URL.revokeObjectURL(url);
                          }}
                          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-emerald-500/20 border border-emerald-500/40 text-emerald-400 text-sm font-medium hover:bg-emerald-500/30 transition-colors"
                        >
                          <Download className="w-4 h-4" />
                          Download {turn.downloadable_file.format.toUpperCase()} ({turn.downloadable_file.filename})
                        </button>
                      </div>
                    )}

                    {/* Follow-up Chips */}
                    {turn.role === 'assistant' && turn.followups && turn.followups.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        {turn.followups.map((followup, i) => (
                          <button
                            key={i}
                            onClick={() => handleChipClick(followup)}
                            className="px-3 py-1.5 rounded-full bg-blue-500/10 border border-blue-500/30 text-blue-400 text-sm hover:bg-blue-500/20 transition-colors"
                          >
                            {followup}
                          </button>
                        ))}
                      </div>
                    )}

                    {/* Message Metadata (cost, latency, tokens) */}
                    {turn.role === 'assistant' && (turn.cost_usd > 0 || turn.latency_ms > 0 || turn.content.length > 0) && (
                      <div className="mt-2 flex items-center gap-3 text-xs text-muted-foreground">
                        {turn.latency_ms > 0 && (
                          <span className="flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            {(turn.latency_ms / 1000).toFixed(1)}s
                          </span>
                        )}
                        {turn.cost_usd > 0 && (
                          <span className="flex items-center gap-1">
                            <DollarSign className="w-3 h-3" />
                            ${turn.cost_usd.toFixed(6)}
                          </span>
                        )}
                        {turn.content.length > 0 && (
                          <span className="text-muted-foreground/60" title="Estimated tokens (chars/4)">
                            ~{Math.ceil(turn.content.length / 4)} tokens
                          </span>
                        )}
                      </div>
                    )}

                    {/* Feedback */}
                    {turn.role === 'assistant' && (
                      <div className="mt-2 flex items-center gap-2">
                        <button
                          onClick={() => submitFeedback(turn.id, 'up')}
                          className={clsx(
                            'p-1.5 rounded-lg transition-colors',
                            turn.feedback === 'up'
                              ? 'bg-emerald-500/20 text-emerald-400'
                              : 'hover:bg-muted text-muted-foreground'
                          )}
                        >
                          <ThumbsUp className="w-4 h-4" />
                        </button>
                        <button
                          onClick={() => submitFeedback(turn.id, 'down')}
                          className={clsx(
                            'p-1.5 rounded-lg transition-colors',
                            turn.feedback === 'down'
                              ? 'bg-red-500/20 text-red-400'
                              : 'hover:bg-muted text-muted-foreground'
                          )}
                        >
                          <ThumbsDown className="w-4 h-4" />
                        </button>
                        <div className="border-l border-border h-4 mx-1" />
                        <button
                          onClick={() => {
                            if (confirm('Delete this message and its question?')) {
                              deleteTurn(turn.id);
                            }
                          }}
                          className="p-1.5 rounded-lg transition-colors hover:bg-muted text-muted-foreground hover:text-red-400"
                          title="Delete message"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {/* Loading indicator */}
              {isSending && (
                <div className="flex gap-4">
                  <div className="w-10 h-10 rounded-full bg-muted flex items-center justify-center">
                    <Brain className="w-5 h-5 text-blue-400" />
                  </div>
                  <div className="flex-1">
                    <div className="rounded-2xl bg-card p-4 inline-flex items-center gap-2">
                      <Loader2 className="w-5 h-5 animate-spin text-blue-400" />
                      <span className="text-muted-foreground">{sendingStatus || 'Thinking...'}</span>
                    </div>
                  </div>
                </div>
              )}

              {/* Error with retry button */}
              {error && lastFailedMessage && !isSending && (
                <div className="flex gap-4">
                  <div className="w-10 h-10 rounded-full bg-red-100 dark:bg-red-900/30 flex items-center justify-center">
                    <AlertCircle className="w-5 h-5 text-red-500" />
                  </div>
                  <div className="flex-1">
                    <div className="rounded-2xl bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 p-4">
                      <p className="text-red-700 dark:text-red-300 text-sm mb-3">
                        Failed to send message: {error}
                      </p>
                      <div className="flex gap-2">
                        <button
                          onClick={retryLastMessage}
                          className="inline-flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg bg-red-600 hover:bg-red-700 text-white transition-colors"
                        >
                          <RefreshCw className="w-4 h-4" />
                          Retry
                        </button>
                        <span className="text-xs text-red-500 dark:text-red-400 self-center">
                          "{lastFailedMessage.content.slice(0, 50)}{lastFailedMessage.content.length > 50 ? '...' : ''}"
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* Input */}
        <div className="border-t border-border">
          {/* Message Input */}
          <div className="p-4 pb-2">
            <div className="max-w-4xl mx-auto">
              <div className="relative">
                <textarea
                  ref={textareaRef}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder="Ask me anything..."
                  rows={1}
                  className="w-full px-4 py-3 pr-14 rounded-xl bg-card border border-border text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                  style={{ maxHeight: '200px' }}
                />
                <button
                  onClick={handleSend}
                  disabled={!input.trim() || isSending}
                  data-send-btn
                  className="absolute right-2 top-1/2 -translate-y-1/2 p-2 rounded-lg bg-gradient-to-r from-blue-500 to-cyan-400 text-white disabled:opacity-50 disabled:cursor-not-allowed hover:opacity-90 transition-opacity"
                >
                  <Send className="w-5 h-5" />
                </button>
              </div>
              
              {/* Rate limit indicator */}
              {rateLimitInfo.remaining < 15 && (
                <div className={clsx(
                  "mt-2 text-xs flex items-center gap-1.5 px-2 py-1 rounded-md",
                  rateLimitInfo.remaining < 5 
                    ? "text-red-500 bg-red-500/10" 
                    : "text-amber-500 bg-amber-500/10"
                )}>
                  <AlertCircle className="w-3.5 h-3.5" />
                  {rateLimitInfo.remaining === 0 ? (
                    <span>Rate limit reached. Resets in {rateLimitInfo.resetInSeconds}s</span>
                  ) : (
                    <span>{rateLimitInfo.remaining}/{rateLimitInfo.limit} requests remaining</span>
                  )}
                </div>
              )}
            </div>
          </div>
          
          {/* Context Picker - Below input */}
          <ContextPicker 
            selection={contextSelection} 
            onSelectionChange={handleContextSelectionChange} 
          />
          
          <p className="text-xs text-muted-foreground py-2 text-center">
            EAIP can make mistakes. Please verify important information.
          </p>
        </div>
      </main>
    </div>
  );
}
