/**
 * Chat Store
 * 
 * Manages conversation and chat state for EAIP.
 */

import { create } from 'zustand';
import { toast } from 'sonner';
import { 
  eaipConversationsApi, 
  EaipConversation, 
  EaipTurn, 
  FilterContext,
} from '@/lib/eaipApi';

// Empty filter context
export const emptyFilterContext: FilterContext = {
  documents: [],
  department: null,
  locked: false,
  selected_sheet: null,
  source_filter: 'auto',
  db_views: [],
};

interface FailedMessage {
  content: string;
  contextFilters?: {
    doc_ids?: string[];
    department?: string | null;
    selected_doc_type?: string | null;
    excel_sheet_filter?: string | null;
    source_filter?: string;
    db_view_ids?: string[];
  };
}

interface ChatState {
  conversations: EaipConversation[];
  currentConversation: string | null;
  currentFilterContext: FilterContext;
  turns: EaipTurn[];
  isLoading: boolean;
  isSending: boolean;
  sendingStatus: string | null;  // Progressive status message during sending
  error: string | null;
  lastFailedMessage: FailedMessage | null;

  // Actions
  loadConversations: () => Promise<void>;
  selectConversation: (id: string) => Promise<void>;
  createConversation: (filterContext?: FilterContext) => Promise<string>;
  deleteConversation: (id: string) => Promise<void>;
  sendMessage: (content: string, contextFilters?: { 
    doc_ids?: string[]; 
    department?: string | null;
    selected_doc_type?: string | null;
    excel_sheet_filter?: string | null;
    source_filter?: string;
    db_view_ids?: string[];
  }) => Promise<void>;
  retryLastMessage: () => Promise<void>;
  pinConversation: (id: string, pinned: boolean) => Promise<void>;
  archiveConversation: (id: string) => Promise<void>;
  submitFeedback: (turnId: string, feedback: 'up' | 'down') => Promise<void>;
  deleteTurn: (turnId: string) => Promise<void>;
  updateFilterContext: (filterContext: FilterContext) => Promise<void>;
  clearFilterContext: () => void;
  clearError: () => void;
}

export const useChatStore = create<ChatState>((set, get) => ({
  conversations: [],
  currentConversation: null,
  currentFilterContext: emptyFilterContext,
  turns: [],
  isLoading: false,
  isSending: false,
  sendingStatus: null,
  error: null,
  lastFailedMessage: null,

  loadConversations: async () => {
    set({ isLoading: true, error: null });
    try {
      const result = await eaipConversationsApi.list();
      set({ conversations: result.conversations, isLoading: false });
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to load conversations',
        isLoading: false,
      });
    }
  },

  selectConversation: async (id: string) => {
    set({ isLoading: true, error: null, currentConversation: id });
    try {
      const conversation = await eaipConversationsApi.get(id);
      // Load filter context from conversation or use empty
      const filterContext = conversation.filter_context || emptyFilterContext;
      set({ 
        turns: conversation.turns, 
        currentFilterContext: filterContext,
        isLoading: false 
      });
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to load conversation',
        isLoading: false,
      });
    }
  },

  createConversation: async (filterContext?: FilterContext) => {
    try {
      const conversation = await eaipConversationsApi.create(undefined, filterContext);
      set((state) => ({
        conversations: [conversation, ...state.conversations],
        currentConversation: conversation.id,
        currentFilterContext: filterContext || emptyFilterContext,
        turns: [],
      }));
      return conversation.id;
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to create conversation',
      });
      throw err;
    }
  },

  deleteConversation: async (id: string) => {
    try {
      await eaipConversationsApi.delete(id);
      set((state) => ({
        conversations: state.conversations.filter((c) => c.id !== id),
        currentConversation: state.currentConversation === id ? null : state.currentConversation,
        turns: state.currentConversation === id ? [] : state.turns,
      }));
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to delete conversation',
      });
    }
  },

  sendMessage: async (content: string, contextFilters?: { 
    doc_ids?: string[]; 
    department?: string | null;
    selected_doc_type?: string | null;
    excel_sheet_filter?: string | null;
    source_filter?: string;
    db_view_ids?: string[];
  }) => {
    const { currentConversation, currentFilterContext } = get();
    
    if (!currentConversation) {
      // Create new conversation first - pass current filter context to persist selection
      const id = await get().createConversation(currentFilterContext);
      set({ currentConversation: id });
    }

    const conversationId = get().currentConversation!;

    // Add user message immediately
    const userTurn: EaipTurn = {
      id: `temp-${Date.now()}`,
      role: 'user',
      content,
      cost_usd: 0,
      latency_ms: 0,
      created_at: new Date().toISOString(),
    };

    set((state) => ({
      turns: [...state.turns, userTurn],
      isSending: true,
      sendingStatus: 'Thinking...',  // Initial status
      error: null,
    }));

    try {
      // Pass status callback to update UI progressively
      const onStatus = (status: string) => {
        set({ sendingStatus: status });
      };
      
      const response = await eaipConversationsApi.sendMessage(conversationId, content, contextFilters, onStatus);

      // Add assistant response with all metadata
      const assistantTurn: EaipTurn = {
        id: response.turn_id || `temp-${Date.now()}-assistant`,
        role: 'assistant',
        content: response.answer,
        intent: response.intent,
        engine: response.engine,
        sources: response.sources,
        followups: response.followups,
        understood_as: response.understood_as,  // Copilot-style query understanding
        cost_usd: response.cost_usd,
        latency_ms: response.latency_ms,
        created_at: new Date().toISOString(),
        excel_response: response.excel_response,  // Include Excel engine structured data
        database_response: response.database_response as import('@/components/chat/DBResponseCard').DatabaseQueryResponse | undefined,  // Include Database engine structured data
        downloadable_file: response.downloadable_file,  // Include downloadable file for transforms
        doc_candidates: response.doc_candidates,  // Discovery gate candidates for confirmation
        // Enterprise: Quality warnings for user visibility
        quality_warning: response.quality_warning,
      };

      set((state) => ({
        turns: [...state.turns, assistantTurn],
        isSending: false,
        sendingStatus: null,  // Clear status on success
        lastFailedMessage: null,  // Clear failed message on success
      }));

      // Update conversation in list
      set((state) => ({
        conversations: state.conversations.map((c) =>
          c.id === conversationId
            ? {
                ...c,
                turn_count: c.turn_count + 2,
                last_message_preview: content.slice(0, 100),
                updated_at: new Date().toISOString(),
              }
            : c
        ),
      }));
    } catch (err) {
      // Remove the failed user message from turns
      set((state) => ({
        turns: state.turns.filter(t => t.id !== userTurn.id),
        error: err instanceof Error ? err.message : 'Failed to send message',
        isSending: false,
        sendingStatus: null,  // Clear status on error
        lastFailedMessage: { content, contextFilters },  // Store for retry
      }));
    }
  },

  retryLastMessage: async () => {
    const { lastFailedMessage } = get();
    if (!lastFailedMessage) return;
    
    // Clear the error and retry
    set({ error: null, lastFailedMessage: null });
    await get().sendMessage(lastFailedMessage.content, lastFailedMessage.contextFilters);
  },

  pinConversation: async (id: string, pinned: boolean) => {
    try {
      await eaipConversationsApi.update(id, { is_pinned: pinned });
      set((state) => {
        const updated = state.conversations.map((c) =>
          c.id === id ? { ...c, is_pinned: pinned } : c
        );
        // Re-sort: pinned first, then by updated_at descending
        updated.sort((a, b) => {
          if (a.is_pinned !== b.is_pinned) return a.is_pinned ? -1 : 1;
          return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
        });
        return { conversations: updated };
      });
      toast.success(pinned ? 'Conversation pinned' : 'Conversation unpinned');
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to update conversation',
      });
      toast.error('Failed to pin conversation');
    }
  },

  archiveConversation: async (id: string) => {
    try {
      await eaipConversationsApi.update(id, { is_archived: true });
      set((state) => ({
        conversations: state.conversations.filter((c) => c.id !== id),
        currentConversation: state.currentConversation === id ? null : state.currentConversation,
      }));
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to archive conversation',
      });
    }
  },

  submitFeedback: async (turnId: string, feedback: 'up' | 'down') => {
    const { currentConversation } = get();
    if (!currentConversation) return;

    try {
      await eaipConversationsApi.submitFeedback(currentConversation, turnId, feedback);
      set((state) => ({
        turns: state.turns.map((t) =>
          t.id === turnId ? { ...t, feedback } : t
        ),
      }));
      toast.success(feedback === 'up' ? 'Thanks for the positive feedback!' : 'Thanks for the feedback. We\'ll improve!');
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to submit feedback',
      });
      toast.error('Failed to submit feedback');
    }
  },

  deleteTurn: async (turnId: string) => {
    const { currentConversation, turns } = get();
    if (!currentConversation) return;

    const turn = turns.find(t => t.id === turnId);
    if (!turn) return;

    try {
      await eaipConversationsApi.deleteTurn(currentConversation, turnId);
      
      // If deleting assistant response, also remove preceding user message
      if (turn.role === 'assistant') {
        const turnIndex = turns.findIndex(t => t.id === turnId);
        const precedingUserTurn = turnIndex > 0 && turns[turnIndex - 1].role === 'user' 
          ? turns[turnIndex - 1] 
          : null;
        
        set((state) => ({
          turns: state.turns.filter(t => 
            t.id !== turnId && (precedingUserTurn ? t.id !== precedingUserTurn.id : true)
          ),
        }));
      } else {
        set((state) => ({
          turns: state.turns.filter(t => t.id !== turnId),
        }));
      }
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to delete message',
      });
    }
  },

  updateFilterContext: async (filterContext: FilterContext) => {
    const { currentConversation } = get();
    
    // Update local state immediately
    set({ currentFilterContext: filterContext });
    
    // If we have a conversation, persist to server
    if (currentConversation) {
      try {
        await eaipConversationsApi.update(currentConversation, { filter_context: filterContext });
        // Update in conversations list
        set((state) => ({
          conversations: state.conversations.map((c) =>
            c.id === currentConversation ? { ...c, filter_context: filterContext } : c
          ),
        }));
      } catch (err) {
        console.warn('Failed to sync filter context to server:', err);
      }
    }
  },

  clearFilterContext: () => {
    set({ currentFilterContext: emptyFilterContext });
  },

  clearError: () => set({ error: null }),
}));
