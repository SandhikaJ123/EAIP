/**
 * EAIP API Client
 * 
 * Centralized API client for all EAIP backend interactions.
 */

const API_BASE = import.meta.env.VITE_EAIP_API_URL || '';

// Token management
let accessToken: string | null = null;
let refreshToken: string | null = null;

export function setEaipTokens(access: string, refresh: string) {
  accessToken = access;
  refreshToken = refresh;
  localStorage.setItem('eaip_access_token', access);
  localStorage.setItem('eaip_refresh_token', refresh);
}

export function loadEaipTokens() {
  accessToken = localStorage.getItem('eaip_access_token');
  refreshToken = localStorage.getItem('eaip_refresh_token');
}

export function clearEaipTokens() {
  accessToken = null;
  refreshToken = null;
  localStorage.removeItem('eaip_access_token');
  localStorage.removeItem('eaip_refresh_token');
}

export function getEaipAccessToken() {
  return accessToken;
}

// Rate limit tracking
export interface RateLimitInfo {
  remaining: number;
  limit: number;
  resetInSeconds: number;
}

let rateLimitInfo: RateLimitInfo = { remaining: 60, limit: 60, resetInSeconds: 60 };
let rateLimitCallbacks: ((info: RateLimitInfo) => void)[] = [];

export function getRateLimitInfo(): RateLimitInfo {
  return rateLimitInfo;
}

export function onRateLimitChange(callback: (info: RateLimitInfo) => void): () => void {
  rateLimitCallbacks.push(callback);
  return () => {
    rateLimitCallbacks = rateLimitCallbacks.filter(cb => cb !== callback);
  };
}

function updateRateLimitFromHeaders(headers: Headers) {
  const remaining = headers.get('X-RateLimit-Remaining');
  const limit = headers.get('X-RateLimit-Limit');
  const reset = headers.get('X-RateLimit-Reset');
  
  if (remaining !== null && limit !== null) {
    rateLimitInfo = {
      remaining: parseInt(remaining, 10),
      limit: parseInt(limit, 10),
      resetInSeconds: reset ? parseInt(reset, 10) : 60,
    };
    rateLimitCallbacks.forEach(cb => cb(rateLimitInfo));
  }
}

// Initialize on module load
loadEaipTokens();

// API request helper
async function eaipRequest<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  // Read token directly from localStorage every time (most reliable)
  const token = localStorage.getItem('eaip_access_token');
  
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string>),
  };

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  
  // Debug logging
  console.log('[eaipRequest]', path, { hasToken: !!token, tokenPreview: token?.slice(0, 20) });
  

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  
  // Update rate limit info from headers
  updateRateLimitFromHeaders(response.headers);

  if (response.status === 401) {
    // Try to refresh token
    if (refreshToken && path !== '/api/v1/auth/refresh') {
      try {
        const refreshed = await refreshEaipAccessToken();
        if (refreshed) {
          // Retry original request
          headers['Authorization'] = `Bearer ${accessToken}`;
          const retryResponse = await fetch(`${API_BASE}${path}`, {
            ...options,
            headers,
          });
          updateRateLimitFromHeaders(retryResponse.headers);
          if (!retryResponse.ok) {
            throw new Error(`API Error: ${retryResponse.status}`);
          }
          return retryResponse.json();
        }
      } catch {
        clearEaipTokens();
        window.location.href = '/login';
      }
    }
    clearEaipTokens();
    throw new Error('Unauthorized');
  }
  
  if (response.status === 429) {
    const retryAfter = response.headers.get('Retry-After') || '60';
    throw new Error(`Rate limit exceeded. Please wait ${retryAfter} seconds.`);
  }

  if (!response.ok) {
    let errorDetail = `API Error: ${response.status}`;
    try {
      const error = await response.json();
      errorDetail = error.detail || error.message || errorDetail;
    } catch {
      // If JSON parsing fails, try to get text
      try {
        const text = await response.text();
        if (text) errorDetail = text;
      } catch {
        // Ignore
      }
    }
    throw new Error(errorDetail);
  }

  // Handle 204 No Content (empty response)
  if (response.status === 204) {
    return {} as T;
  }

  return response.json();
}

async function refreshEaipAccessToken(): Promise<boolean> {
  if (!refreshToken) return false;

  try {
    const response = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });

    if (response.ok) {
      const data = await response.json();
      setEaipTokens(data.access_token, data.refresh_token);
      return true;
    }
  } catch {
    // Ignore
  }

  return false;
}

// ═══════════════════════════════════════════════════════════════════════════════
// TYPE DEFINITIONS
// ═══════════════════════════════════════════════════════════════════════════════

export interface EaipLoginRequest {
  email: string;
  password: string;
}

export interface EaipTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface EaipUser {
  id: string;
  email: string;
  name: string;
  department: string;
  role_title: string;
  role_level: number;
  access_level: string;
  is_super_admin: boolean;
  is_dept_admin: boolean;
  permitted_departments: string[];
  permitted_levels: string[];
}

// Filter context for per-conversation document/filter selection
export interface SelectedDocument {
  doc_id: string;
  title: string;
  department: string;
  file_type?: string;
}

export type SourceFilter = 'auto' | 'documents' | 'database';

export interface SelectedDBView {
  view_id: string;
  view_name: string;
  department: string;
  row_count?: number;
}

export interface FilterContext {
  documents: SelectedDocument[];
  department: string | null;
  locked: boolean;
  selected_sheet?: string | null;
  source_filter?: SourceFilter;
  db_views?: SelectedDBView[];
}

export interface EaipConversation {
  id: string;
  title: string;
  filter_context?: FilterContext | null;
  is_pinned: boolean;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
  turn_count: number;
  last_message_preview?: string;
}

export interface DocCandidate {
  doc_id: string;
  title: string;
  department: string;
  file_type?: string;
  relevance_score: number;
  match_reason: string;
}

export interface EaipTurn {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  intent?: string;
  engine?: string;
  sources?: EaipSource[];
  followups?: string[];
  understood_as?: string;  // Copilot-style: "User wants to..."
  cost_usd: number;
  latency_ms: number;
  feedback?: 'up' | 'down';
  created_at: string;
  excel_response?: ExcelQueryResponse;  // Excel Query Engine structured response
  database_response?: import('@/components/chat/DBResponseCard').DatabaseQueryResponse;  // Database Query Engine structured response
  // Quality indicators for user visibility
  quality?: string;  // llm_full | llm_low | escalated | fallback | failed
  quality_warning?: string | null;  // User-facing warning message
  timeout_fallback?: boolean;  // True if LLM timed out
  confidence?: number;  // 0.0 to 1.0
  // Conversation state for UI indicators
  conversation_state?: {
    current_topic?: string;
    selected_docs?: string[];
    turn_count?: number;
    active_entities?: Record<string, string[]>;
    suggested_followups?: string[];
    last_intent?: string;
  };
  downloadable_file?: {
    content: string;
    filename: string;
    mime_type: string;
    format: string;
  };
  doc_candidates?: DocCandidate[];
}

export interface EaipSource {
  doc_id: string;
  doc_name: string;
  section?: string;
  confidence: number;
  summary?: string;
  access_level?: string;
}

export interface EaipConversationDetail extends EaipConversation {
  turns: EaipTurn[];
}

// ─── Document Intelligence types (add-on) ────────────────────────────────────
export interface DocGlossaryTerm {
  term: string;
  definition: string;
}

export interface DocSheetRoute {
  topic: string;
  sheet: string;
}

export interface DocColumnHint {
  column: string;
  meaning: string;
}

export interface DocSampleQA {
  question: string;
  hint: string;
}

export interface DocIntelligence {
  glossary: DocGlossaryTerm[];
  calculation_rules: string[];
  sheet_routing: DocSheetRoute[];
  column_hints: DocColumnHint[];
  sample_qa: DocSampleQA[];
  skip_sheets: string[];
  primary_sheet?: string;
}

export interface DocIntelligenceResponse {
  doc_id: string;
  file_type: string;
  intelligence: DocIntelligence | null;
  is_configured: boolean;
}
// ─────────────────────────────────────────────────────────────────────────────

export interface EaipDocument {
  doc_id: string;
  title: string;
  description?: string;
  summary?: string;
  file_type: string;
  file_size: number;
  department: string;
  access_level: string;
  tags?: string[];
  chunk_count: number;
  vectors_indexed: number;  // How many vectors in Qdrant
  status: string;  // pending | processing | indexing | indexed | failed
  uploaded_by: string;
  created_at: string;
  updated_at: string;
  // SharePoint integration fields
  sharepoint_linked: boolean;  // True if synced to SharePoint
  sharepoint_web_url?: string; // URL to view in SharePoint
  // Document Intelligence (add-on — undefined when not configured)
  doc_instructions?: DocIntelligence;
}

export interface EaipQueryResponse {
  answer: string;
  intent: string;
  engine: string;
  confidence: number;
  sources: EaipSource[];
  file_url?: string;
  chart_data?: Record<string, unknown>;
  cost_usd: number;
  followup_suggestions: string[];
  latency_ms: number;
  excel_response?: ExcelQueryResponse;
}

// Excel Query Engine response types
export interface ExcelKPI {
  label: string;
  value: string;
  sub?: string;
}

export interface ExcelChartConfig {
  type: 'line' | 'bar' | 'pie' | 'doughnut';
  labels: string[];
  datasets: {
    label: string;
    data: number[];
    color?: string;
  }[];
}

export interface ExcelQueryResponse {
  output_type: 'AGGREGATE' | 'FILTER' | 'TREND' | 'COMPARISON' | 'LOOKUP' | 'DURATION' | 'GENERAL';
  kpis: ExcelKPI[];
  chart_config?: ExcelChartConfig;
  table_rows: Record<string, unknown>[];
  table_columns: string[];
  insights: string[];
  source_view: string;
  row_count: number;
  filters_applied: Record<string, string>;
  sql_equivalent?: string;
}

// Document metadata (for Excel sheet selector)
export interface DocumentMetadata {
  doc_id: string;
  title: string;
  doc_type: string;
  file_type: string;
  is_excel: boolean;
  sheet_names: string[];
  column_profiles: Record<string, Record<string, unknown>>;
  aggregates: Record<string, Record<string, unknown>>;
  row_count: number;
  column_count: number;
}

export interface EaipAdminUser {
  id: string;
  email: string;
  name: string;
  department: string;
  role_title: string;
  role_level: number;
  access_level: string;
  is_active: boolean;
  is_dept_admin: boolean;
  is_super_admin: boolean;
  created_at: string;
  updated_at: string;
  conversation_count: number;
  last_active?: string;
}

export interface EaipAnalytics {
  period: string;
  total_queries: number;
  total_users: number;
  total_documents: number;
  queries_by_department: Record<string, number>;
  queries_by_engine: Record<string, number>;
  avg_latency_ms: number;
  total_cost_usd: number;
  cache_hit_rate: number;
  top_intents: { intent: string; count: number }[];
}

// ═══════════════════════════════════════════════════════════════════════════════
// API FUNCTIONS
// ═══════════════════════════════════════════════════════════════════════════════

// Auth API
export const eaipAuthApi = {
  login: async (data: EaipLoginRequest): Promise<EaipTokenResponse> => {
    const response = await eaipRequest<EaipTokenResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify(data),
    });
    setEaipTokens(response.access_token, response.refresh_token);
    return response;
  },

  logout: async (): Promise<void> => {
    try {
      await eaipRequest('/api/v1/auth/logout', { method: 'POST' });
    } finally {
      clearEaipTokens();
    }
  },

  getMe: async (): Promise<EaipUser> => {
    return eaipRequest<EaipUser>('/api/v1/auth/me');
  },
};

// Conversations API
export const eaipConversationsApi = {
  list: async (params?: { search?: string; include_archived?: boolean }) => {
    const query = params ? new URLSearchParams(params as Record<string, string>).toString() : '';
    return eaipRequest<{ conversations: EaipConversation[]; total: number }>(
      `/api/v1/conversations${query ? `?${query}` : ''}`
    );
  },

  create: async (title?: string, filterContext?: FilterContext) => {
    return eaipRequest<EaipConversation>('/api/v1/conversations', {
      method: 'POST',
      body: JSON.stringify({ title, filter_context: filterContext }),
    });
  },

  get: async (id: string) => {
    return eaipRequest<EaipConversationDetail>(`/api/v1/conversations/${id}`);
  },

  update: async (id: string, data: { title?: string; is_pinned?: boolean; is_archived?: boolean; filter_context?: FilterContext }) => {
    return eaipRequest<EaipConversation>(`/api/v1/conversations/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  delete: async (id: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/conversations/${id}`, {
      method: 'DELETE',
    });
  },

  export: async (id: string, format: 'json' | 'markdown' | 'txt' = 'markdown') => {
    return eaipRequest<{ content?: string; filename?: string; conversation?: unknown; messages?: unknown[] }>(
      `/api/v1/conversations/${id}/export?format=${format}`
    );
  },

  sendMessage: (
    id: string, 
    content: string,
    contextFilters?: {
      doc_ids?: string[];
      department?: string | null;
      selected_doc_type?: string | null;
      excel_sheet_filter?: string | null;
      source_filter?: string;
      db_view_ids?: string[];
    },
    onStatus?: (status: string) => void  // Callback for progressive status updates
  ): Promise<{ 
    answer: string; 
    sources: EaipSource[]; 
    intent: string; 
    engine: string;
    followups: string[];
    cost_usd: number;
    latency_ms: number;
    turn_id: string;
    understood_as?: string;  // Copilot-style query understanding display
    excel_response?: ExcelQueryResponse;
    database_response?: unknown;
    downloadable_file?: {
      content: string;
      filename: string;
      mime_type: string;
      format: string;
    };
    doc_candidates?: DocCandidate[];
    // Enterprise: Quality warnings for user visibility
    quality_warning?: string;
    from_cache?: boolean;
    cache_age_seconds?: number;
  }> => {
    const url = `${API_BASE}/api/v1/conversations/${id}/messages`;
    
    return new Promise((resolve, reject) => {
      fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${accessToken}`,
        },
        body: JSON.stringify({ 
          content, 
          stream: true,
          context_doc_ids: contextFilters?.doc_ids,
          context_department: contextFilters?.department,
          selected_doc_type: contextFilters?.selected_doc_type,
          excel_sheet_filter: contextFilters?.excel_sheet_filter,
          source_filter: contextFilters?.source_filter || 'auto',
          db_view_ids: contextFilters?.db_view_ids,
        }),
      })
        .then(response => {
          // Update rate limit from headers
          updateRateLimitFromHeaders(response.headers);
          
          if (response.status === 429) {
            const retryAfter = response.headers.get('Retry-After') || '60';
            throw new Error(`Rate limit exceeded. Please wait ${retryAfter} seconds.`);
          }
          
          if (!response.ok) {
            throw new Error(`Failed to send message (${response.status})`);
          }
          
          const reader = response.body?.getReader();
          if (!reader) throw new Error('No response body');

          let answer = '';
          let sources: EaipSource[] = [];
          let intent = '';
          let engine = '';
          let followups: string[] = [];
          let cost_usd = 0;
          let latency_ms = 0;
          let turn_id = '';
          let understood_as: string | undefined = undefined;
          let excel_response: ExcelQueryResponse | undefined = undefined;
          let database_response: unknown | undefined = undefined;
          let downloadable_file: { content: string; filename: string; mime_type: string; format: string; } | undefined = undefined;
          let doc_candidates: DocCandidate[] | undefined = undefined;
          let streamError: Error | null = null;
          
          // Enterprise quality warnings - accumulated during stream
          const warnings: string[] = [];
          let from_cache = false;
          let cache_age_seconds = 0;

          const decoder = new TextDecoder();
          
          const read = async () => {
            try {
              const { done, value } = await reader.read();
              
              if (done) {
                // Stream completed - check if we had any errors
                if (streamError) {
                  reject(streamError);
                } else if (answer.length === 0 && !excel_response && !database_response) {
                  reject(new Error('No response received from server'));
                } else {
                  // Aggregate warnings into single quality_warning string
                  const quality_warning = warnings.length > 0 ? warnings.join(' ') : undefined;
                  resolve({ 
                    answer, sources, intent, engine, followups, cost_usd, latency_ms, turn_id, 
                    understood_as, excel_response, database_response, downloadable_file, doc_candidates,
                    quality_warning, from_cache, cache_age_seconds
                  });
                }
                return;
              }

              const chunk = decoder.decode(value, { stream: true });
              const lines = chunk.split('\n');

              for (const line of lines) {
                if (line.startsWith('data: ')) {
                  try {
                    const data = JSON.parse(line.slice(6));
                    
                    // Handle stream errors from server
                    if (data.type === 'error') {
                      streamError = new Error(data.data?.message || 'Server error during streaming');
                      continue;
                    }
                    
                    if (data.type === 'token') {
                      answer += data.data.text;
                    } else if (data.type === 'status') {
                      // Progressive status updates (Analyzing, Searching, Preparing...)
                      if (onStatus && data.data?.status) {
                        onStatus(data.data.status);
                      }
                    } else if (data.type === 'sources') {
                      sources = data.data.sources;
                    } else if (data.type === 'turn_start') {
                      intent = data.data.intent;
                      engine = data.data.engine;
                      if (data.data.understood_as) {
                        understood_as = data.data.understood_as;
                      }
                    } else if (data.type === 'followups') {
                      followups = data.data.suggestions || [];
                    } else if (data.type === 'turn_end') {
                      cost_usd = data.data.cost_usd || 0;
                      latency_ms = data.data.latency_ms || 0;
                      turn_id = data.data.turn_id || '';
                      // Capture conversation state for UI indicators
                      if (data.data.conversation_state) {
                        (window as unknown as { __eaip_conv_state?: unknown }).__eaip_conv_state = data.data.conversation_state;
                      }
                    } else if (data.type === 'excel_response') {
                      excel_response = data.data;
                    } else if (data.type === 'database_response') {
                      database_response = data.data;
                    } else if (data.type === 'downloadable_file') {
                      downloadable_file = data.data;
                    } else if (data.type === 'doc_candidates') {
                      doc_candidates = data.data.candidates;
                    } else if (data.type === 'confidence_warning') {
                      // Enterprise: Low grounding confidence warning
                      if (data.data?.message) {
                        warnings.push(data.data.message);
                      }
                    } else if (data.type === 'fallback_warning') {
                      // Enterprise: LLM provider fallback warning
                      if (data.data?.message) {
                        warnings.push(data.data.message);
                      }
                    } else if (data.type === 'cache_notice') {
                      // Enterprise: Stale cache notice
                      from_cache = true;
                      cache_age_seconds = data.data?.cache_age_seconds || 0;
                      if (data.data?.message) {
                        warnings.push(data.data.message);
                      }
                    }
                  } catch {
                    // Ignore individual line parse errors - may be partial chunk
                  }
                }
              }

              read();
            } catch (err) {
              // Handle stream read errors (connection dropped, etc.)
              const errorMsg = err instanceof Error ? err.message : 'Stream connection lost';
              
              // If we have partial content, still resolve but with a warning
              if (answer.length > 100) {
                console.warn('Stream interrupted but partial response received');
                const quality_warning = warnings.length > 0 ? warnings.join(' ') : undefined;
                resolve({ 
                  answer: answer + '\n\n[Response may be incomplete due to connection issues]', 
                  sources, intent, engine, followups, cost_usd, latency_ms, turn_id, understood_as, excel_response, downloadable_file, doc_candidates,
                  quality_warning, from_cache, cache_age_seconds
                });
              } else {
                reject(new Error(`Stream error: ${errorMsg}`));
              }
            }
          };

          read();
        })
        .catch(reject);
    });
  },

  submitFeedback: async (conversationId: string, turnId: string, feedback: 'up' | 'down') => {
    return eaipRequest<{ message: string }>(
      `/api/v1/conversations/${conversationId}/turns/${turnId}/feedback?feedback=${feedback}`,
      { method: 'POST' }
    );
  },

  deleteTurn: async (conversationId: string, turnId: string) => {
    return eaipRequest<{ message: string }>(
      `/api/v1/conversations/${conversationId}/turns/${turnId}`,
      { method: 'DELETE' }
    );
  },
};

// Suggestion types
export interface DocumentSuggestion {
  icon: string;
  label: string;
  prompt: string;
  engine: string;
  doc_id?: string;
}

export interface SuggestionsResponse {
  document_suggestions: DocumentSuggestion[];
  quick_actions: DocumentSuggestion[];
}

// Query API (stateless)
export const eaipQueryApi = {
  query: async (data: { query: string; output_format?: string; context_doc_id?: string }) => {
    return eaipRequest<EaipQueryResponse>('/api/v1/query', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  getSuggestions: async () => {
    return eaipRequest<SuggestionsResponse>('/api/v1/query/suggestions');
  },
};

// Documents API
export const eaipDocumentsApi = {
  list: async (params?: Record<string, string>) => {
    const query = params ? new URLSearchParams(params).toString() : '';
    return eaipRequest<{ documents: EaipDocument[]; total: number }>(
      `/api/v1/documents${query ? `?${query}` : ''}`
    );
  },

  getDepartments: async () => {
    return eaipRequest<{ departments: string[] }>('/api/v1/documents/departments');
  },

  get: async (id: string) => {
    return eaipRequest<EaipDocument>(`/api/v1/documents/${id}`);
  },

  getMetadata: async (id: string) => {
    return eaipRequest<DocumentMetadata>(`/api/v1/documents/${id}/metadata`);
  },

  upload: async (file: File, metadata: { title?: string; description?: string; access_level?: string; tags?: string; department?: string }) => {
    const formData = new FormData();
    formData.append('file', file);
    
    const params = new URLSearchParams();
    if (metadata.title) params.append('title', metadata.title);
    if (metadata.description) params.append('description', metadata.description);
    if (metadata.access_level) params.append('access_level', metadata.access_level);
    if (metadata.tags) params.append('tags', metadata.tags);
    if (metadata.department) params.append('department', metadata.department);

    const response = await fetch(`${API_BASE}/api/v1/documents/upload?${params}`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${accessToken}`,
      },
      body: formData,
    });

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Upload failed' }));
      throw new Error(error.detail);
    }

    return response.json();
  },

  delete: async (id: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/documents/${id}`, {
      method: 'DELETE',
    });
  },

  download: async (id: string, fallbackFilename?: string) => {
    const token = localStorage.getItem('eaip_access_token') || accessToken;
    const response = await fetch(`${API_BASE}/api/v1/documents/${id}/download`, {
      headers: {
        ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
      },
    });

    if (!response.ok) {
      const errorText = await response.text().catch(() => '');
      let detail = `Download failed (${response.status})`;
      try { detail = JSON.parse(errorText).detail || detail; } catch { if (errorText) detail = errorText; }
      throw new Error(detail);
    }

    // Extract filename from Content-Disposition header (includes extension)
    const contentDisposition = response.headers.get('Content-Disposition');
    let filename = fallbackFilename || 'document';
    if (contentDisposition) {
      // Parse: attachment; filename="document.pdf" or filename*=UTF-8''document.pdf
      const filenameMatch = contentDisposition.match(/filename\*?=['"]?(?:UTF-8'')?([^'";]+)['"]?/i);
      if (filenameMatch && filenameMatch[1]) {
        filename = decodeURIComponent(filenameMatch[1]);
      }
    }

    const blob = await response.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(url);
  },

  preview: async (id: string): Promise<Blob> => {
    const token = localStorage.getItem('eaip_access_token') || accessToken;
    const response = await fetch(`${API_BASE}/api/v1/documents/${id}/download`, {
      headers: {
        ...(token ? { 'Authorization': `Bearer ${token}` } : {}),
      },
    });

    if (!response.ok) {
      const errorText = await response.text().catch(() => '');
      let detail = `Preview failed (${response.status})`;
      try { detail = JSON.parse(errorText).detail || detail; } catch { if (errorText) detail = errorText; }
      throw new Error(detail);
    }

    return response.blob();
  },

  reprocess: async (id: string) => {
    return eaipRequest<{ message: string; status: string }>(`/api/v1/documents/${id}/reprocess`, {
      method: 'POST',
    });
  },

  // Document Intelligence (add-on) ──────────────────────────────────────────
  getIntelligence: async (id: string) => {
    return eaipRequest<DocIntelligenceResponse>(`/api/v1/documents/${id}/intelligence`);
  },

  saveIntelligence: async (id: string, intelligence: DocIntelligence) => {
    return eaipRequest<DocIntelligenceResponse>(`/api/v1/documents/${id}/intelligence`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(intelligence),
    });
  },
  // ──────────────────────────────────────────────────────────────────────────
};

// Admin API
export const eaipAdminApi = {
  listUsers: async (params?: Record<string, string>) => {
    const query = params ? new URLSearchParams(params).toString() : '';
    return eaipRequest<{ users: EaipAdminUser[]; total: number }>(
      `/api/v1/admin/users${query ? `?${query}` : ''}`
    );
  },

  createUser: async (data: {
    email: string;
    password: string;
    name: string;
    department: string;
    role_title: string;
    role_level: number;
    access_level: string;
  }) => {
    return eaipRequest<EaipAdminUser>('/api/v1/admin/users', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  updateUser: async (id: string, data: Partial<EaipAdminUser & { password?: string }>) => {
    return eaipRequest<EaipAdminUser>(`/api/v1/admin/users/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  deleteUser: async (id: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/admin/users/${id}`, {
      method: 'DELETE',
    });
  },

  getAnalytics: async (days = 30) => {
    return eaipRequest<EaipAnalytics>(`/api/v1/admin/analytics?days=${days}`);
  },

  getAuditLog: async (params?: Record<string, string>) => {
    const query = params ? new URLSearchParams(params).toString() : '';
    return eaipRequest<{ entries: unknown[]; total: number }>(
      `/api/v1/admin/audit-log${query ? `?${query}` : ''}`
    );
  },
};

// Health API
export const eaipHealthApi = {
  check: async () => {
    return eaipRequest<{ status: string; timestamp: string; version: string }>('/health');
  },
};


// =====================================================
// SHAREPOINT API
// =====================================================

export interface SharePointConfig {
  id: string;
  name: string;
  tenant_id: string;
  client_id: string;
  site_url: string;
  is_connected: boolean;
  last_sync_at: string | null;
  sync_status: 'idle' | 'syncing' | 'completed' | 'failed';
  sync_error: string | null;
  created_at: string;
  folder_count: number;
}

export interface SharePointFolder {
  id: string;
  folder_path: string;
  folder_name: string;
  drive_id: string;
  is_enabled: boolean;
  sync_subfolders: boolean;
  department: string;
  access_level: string;
  last_sync_at: string | null;
  file_count: number;
}

export interface SharePointDrive {
  id: string;
  name: string;
  web_url: string;
}

export interface SharePointItem {
  id: string;
  name: string;
  path: string;
  is_folder: boolean;
  size: number;
  modified_at: string | null;
  child_count: number;
  mime_type: string | null;
}

export interface SharePointSyncedDocument {
  id: string;
  sp_name: string;
  sp_path: string;
  sp_size: number;
  sync_status: string;
  last_synced_at: string | null;
  document_id: string | null;
  folder_id: string;
}

export interface SharePointSyncResult {
  folders_synced: number;
  total_files: number;
  new_files: number;
  updated_files: number;
  skipped_files: number;
  failed_files: number;
  errors: string[];
}

// SharePoint API
export const eaipSharePointApi = {
  // Configuration
  listConfigs: async () => {
    return eaipRequest<SharePointConfig[]>('/api/v1/sharepoint/configs');
  },

  createConfig: async (data: {
    name: string;
    tenant_id: string;
    client_id: string;
    client_secret: string;
    site_url: string;
  }) => {
    return eaipRequest<SharePointConfig>('/api/v1/sharepoint/configs', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  deleteConfig: async (configId: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/sharepoint/configs/${configId}`, {
      method: 'DELETE',
    });
  },

  // Authentication
  getAuthUrl: async (configId: string) => {
    return eaipRequest<{ auth_url: string }>(`/api/v1/sharepoint/configs/${configId}/auth-url`);
  },

  disconnect: async (configId: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/sharepoint/configs/${configId}/disconnect`, {
      method: 'POST',
    });
  },

  // Folder Browsing
  listDrives: async (configId: string) => {
    return eaipRequest<SharePointDrive[]>(`/api/v1/sharepoint/configs/${configId}/drives`);
  },

  browseFolder: async (configId: string, driveId: string, path: string = '/') => {
    const params = new URLSearchParams({ drive_id: driveId, path });
    return eaipRequest<SharePointItem[]>(`/api/v1/sharepoint/configs/${configId}/browse?${params}`);
  },

  // Sync Folder Management
  listFolders: async (configId: string) => {
    return eaipRequest<SharePointFolder[]>(`/api/v1/sharepoint/configs/${configId}/folders`);
  },

  addFolder: async (configId: string, data: {
    folder_path: string;
    folder_name: string;
    drive_id: string;
    folder_id: string;
    sync_subfolders?: boolean;
    department?: string;
    access_level?: string;
  }) => {
    return eaipRequest<SharePointFolder>(`/api/v1/sharepoint/configs/${configId}/folders`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  removeFolder: async (configId: string, folderId: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/sharepoint/configs/${configId}/folders/${folderId}`, {
      method: 'DELETE',
    });
  },

  updateFolder: async (configId: string, folderId: string, data: {
    is_enabled?: boolean;
    sync_subfolders?: boolean;
    department?: string;
    access_level?: string;
  }) => {
    const params = new URLSearchParams();
    if (data.is_enabled !== undefined) params.append('is_enabled', String(data.is_enabled));
    if (data.sync_subfolders !== undefined) params.append('sync_subfolders', String(data.sync_subfolders));
    if (data.department) params.append('department', data.department);
    if (data.access_level) params.append('access_level', data.access_level);
    
    return eaipRequest<SharePointFolder>(`/api/v1/sharepoint/configs/${configId}/folders/${folderId}?${params}`, {
      method: 'PATCH',
    });
  },

  // Sync Operations
  triggerSync: async (configId: string, folderId?: string) => {
    const params = folderId ? `?folder_id=${folderId}` : '';
    return eaipRequest<SharePointSyncResult>(`/api/v1/sharepoint/configs/${configId}/sync${params}`, {
      method: 'POST',
    });
  },

  getSyncStatus: async (configId: string) => {
    return eaipRequest<{
      status: string;
      last_sync_at: string | null;
      error: string | null;
      synced_documents: number;
    }>(`/api/v1/sharepoint/configs/${configId}/sync-status`);
  },

  // Synced Documents
  listSyncedDocuments: async (configId: string, params?: {
    folder_id?: string;
    status?: string;
    limit?: number;
    offset?: number;
  }) => {
    const query = params ? new URLSearchParams(params as Record<string, string>).toString() : '';
    return eaipRequest<SharePointSyncedDocument[]>(
      `/api/v1/sharepoint/configs/${configId}/documents${query ? `?${query}` : ''}`
    );
  },

  // Upload Documents to SharePoint
  uploadDocumentsToSharePoint: async (configId: string, docIds?: string[]) => {
    return eaipRequest<{
      total: number;
      uploaded: number;
      skipped: number;
      failed: number;
      errors: string[];
    }>(`/api/v1/sharepoint/configs/${configId}/upload-documents`, {
      method: 'POST',
      body: JSON.stringify(docIds ? { doc_ids: docIds } : {}),
    });
  },
};


// =====================================================
// USER MEMORY API
// =====================================================

export interface UserMemoryItem {
  id: string;
  topic: string;
  fact: string;
  confidence: number;
  mention_count: number;
  last_seen: string;
  created_at: string;
}

export const eaipSettingsApi = {
  getMemories: async (topic?: string) => {
    const params = topic ? `?topic=${encodeURIComponent(topic)}` : '';
    return eaipRequest<{ memories: UserMemoryItem[]; total: number }>(
      `/api/v1/settings/memories${params}`
    );
  },

  deleteMemory: async (memoryId: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/settings/memories/${memoryId}`, {
      method: 'DELETE',
    });
  },

  clearAllMemories: async () => {
    return eaipRequest<{ message: string }>('/api/v1/settings/memories', {
      method: 'DELETE',
    });
  },
};

// =====================================================
// DATABASE SOURCES API
// =====================================================

export interface DBConnection {
  id: string;
  name: string;
  server: string;
  port: number;
  database: string;
  auth_type: string;
  username: string;
  encrypt_connection: boolean;
  trust_cert: boolean;
  connection_timeout: number;
  query_timeout: number;
  pool_size: number;
  allowed_departments: string[] | null;
  is_active: boolean;
  last_used_at: string | null;
  status?: 'connected' | 'disconnected' | 'error';
}

export interface DBView {
  id: string;
  connection_id: string;
  schema_name: string;
  view_name: string;
  display_name?: string | null;
  department?: string;  // not returned by backend; mapped from business_domain if present
  access_level: string;
  description: string | null;
  keywords: string[] | null;
  columns: Array<{ name: string; type: string }> | null;
  example_queries: { question: string; sql: string; notes?: string }[] | null;
  row_count: number | null;
  row_limit?: number | null;
  is_active: boolean;
  last_sync_at: string | null;
}

export const eaipDBSourcesApi = {
  // Connections
  listConnections: async () => {
    return eaipRequest<{ connections: DBConnection[] }>('/api/v1/db-sources/connections');
  },

  createConnection: async (data: {
    name: string;
    server: string;
    port?: number;
    database: string;
    auth_type?: string;
    username: string;
    password: string;
    encrypt_connection?: boolean;
    trust_cert?: boolean;
    connection_timeout?: number;
    query_timeout?: number;
    pool_size?: number;
    allowed_departments?: string[];
  }) => {
    return eaipRequest<DBConnection>('/api/v1/db-sources/connections', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  testConnection: async (data: {
    name?: string;
    server: string;
    port?: number;
    database: string;
    username: string;
    password: string;
    encrypt_connection?: boolean;
    trust_cert?: boolean;
  }) => {
    return eaipRequest<{ success: boolean; message: string; latency_ms?: number }>(
      '/api/v1/db-sources/connections/test',
      {
        method: 'POST',
        body: JSON.stringify(data),
      }
    );
  },

  deleteConnection: async (id: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/db-sources/connections/${id}`, {
      method: 'DELETE',
    });
  },

  // Schema Browser
  listSchemas: async (connectionId: string) => {
    return eaipRequest<{ schemas: string[] }>(
      `/api/v1/db-sources/connections/${connectionId}/schemas`
    );
  },

  browseViews: async (connectionId: string, schema?: string) => {
    const params = schema ? `?schema_name=${encodeURIComponent(schema)}` : '';
    return eaipRequest<{ schema_name: string; objects: Array<{ name: string; type: string }> }>(
      `/api/v1/db-sources/connections/${connectionId}/browse${params}`
    );
  },

  // Views
  listViews: async (department?: string) => {
    const params = department ? `?department=${encodeURIComponent(department)}` : '';
    return eaipRequest<{ views: DBView[] }>(`/api/v1/db-sources/views${params}`);
  },

  registerView: async (data: {
    connection_id: string;
    schema_name: string;
    view_name: string;
    department: string;
    access_level: string;
    description?: string;
    keywords?: string[];
  }) => {
    return eaipRequest<DBView>('/api/v1/db-sources/views', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },


  updateView: async (id: string, data: {
    display_name?: string;
    description?: string;
    keywords?: string[];
    example_queries?: { question: string; sql: string; notes?: string }[];
    row_limit?: number;
  }) => {
    return eaipRequest<DBView>(`/api/v1/db-sources/views/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  },

  deleteView: async (id: string) => {
    return eaipRequest<{ message: string }>(`/api/v1/db-sources/views/${id}`, {
      method: 'DELETE',
    });
  },

  refreshView: async (id: string) => {
    return eaipRequest<DBView>(`/api/v1/db-sources/views/${id}/refresh`, {
      method: 'POST',
    });
  },

  previewView: async (id: string, limit?: number) => {
    const params = limit ? `?limit=${limit}` : '';
    return eaipRequest<{ columns: string[]; rows: Record<string, unknown>[]; total: number }>(
      `/api/v1/db-sources/views/${id}/preview${params}`
    );
  },
};

// ═══════════════════════════════════════════════════════════════════════════
// Microsoft 365 connection + Demi agent
// ═══════════════════════════════════════════════════════════════════════════

export interface M365Status {
  connected: boolean;
  email?: string | null;
  display_name?: string | null;
  scopes?: string[];
  connected_at?: string | null;
}

export interface DemiPerson {
  id: string;
  name: string | null;
  email: string | null;
  job_title?: string | null;
  department?: string | null;
}

export type DemiAction =
  | { type: 'teams_chat'; recipient: DemiPerson; message: string }
  | {
      type: 'teams_channel';
      team: { id: string; name: string | null };
      channel: { id: string; name: string | null };
      message: string;
    };

export type DemiDisplayEntry =
  | { role: 'user' | 'assistant'; text: string; at?: string }
  | {
      role: 'action';
      status: 'pending' | 'sent' | 'cancelled' | 'failed';
      action: DemiAction;
      detail?: string;
      at?: string;
    };

export interface DemiSessionView {
  id: string;
  title: string | null;
  display: DemiDisplayEntry[];
  pending_action: DemiAction | null;
  updated_at: string | null;
}

export interface DemiSessionSummary {
  id: string;
  title: string;
  updated_at: string | null;
}

export const m365Api = {
  status: () => eaipRequest<M365Status>('/api/v1/m365/status'),
  connect: () => eaipRequest<{ auth_url: string }>('/api/v1/m365/connect'),
  disconnect: () => eaipRequest<{ disconnected: boolean }>('/api/v1/m365/disconnect', { method: 'DELETE' }),
};

export const demiApi = {
  listSessions: () => eaipRequest<DemiSessionSummary[]>('/api/v1/demi/sessions'),
  createSession: () => eaipRequest<DemiSessionView>('/api/v1/demi/sessions', { method: 'POST' }),
  getSession: (id: string) => eaipRequest<DemiSessionView>(`/api/v1/demi/sessions/${id}`),
  deleteSession: (id: string) =>
    eaipRequest<{ deleted: boolean }>(`/api/v1/demi/sessions/${id}`, { method: 'DELETE' }),
  sendMessage: (id: string, text: string) =>
    eaipRequest<DemiSessionView>(`/api/v1/demi/sessions/${id}/messages`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
  confirm: (id: string, approve: boolean) =>
    eaipRequest<DemiSessionView>(`/api/v1/demi/sessions/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ approve }),
    }),
};
