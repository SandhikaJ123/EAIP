/**
 * User Preferences Store
 * 
 * Manages user preferences including filter selections for the chat context.
 * Persists to both localStorage (immediate) and server (cross-device).
 */

import { create } from 'zustand';
import { persist } from 'zustand/middleware';

// ═══════════════════════════════════════════════════════════════════════════════
// TYPES
// ═══════════════════════════════════════════════════════════════════════════════

export interface SelectedDocument {
  doc_id: string;
  title: string;
  department: string;
  file_type?: string;
}

export interface FilterSelection {
  documents: SelectedDocument[];
  department: string | null;
  locked: boolean;
  selected_sheet?: string | null;
}

interface PreferencesState {
  // Filter selection state
  filterSelection: FilterSelection;
  
  // Sync status
  isSynced: boolean;
  isLoading: boolean;
  lastSyncedAt: string | null;
  
  // Actions
  setFilterSelection: (selection: FilterSelection) => void;
  updateFilterSelection: (updates: Partial<FilterSelection>) => void;
  clearFilterSelection: () => void;
  addDocument: (doc: SelectedDocument) => void;
  removeDocument: (docId: string) => void;
  setDepartment: (department: string | null) => void;
  setLocked: (locked: boolean) => void;
  setSelectedSheet: (sheet: string | null) => void;
  
  // Server sync
  syncToServer: () => Promise<void>;
  loadFromServer: () => Promise<void>;
}

// ═══════════════════════════════════════════════════════════════════════════════
// DEFAULTS
// ═══════════════════════════════════════════════════════════════════════════════

const emptyFilterSelection: FilterSelection = {
  documents: [],
  department: null,
  locked: false,
  selected_sheet: null,
};

// ═══════════════════════════════════════════════════════════════════════════════
// API HELPER
// ═══════════════════════════════════════════════════════════════════════════════

async function fetchSettingsAPI(endpoint: string, options?: RequestInit) {
  const token = localStorage.getItem('eaip_access_token');
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  
  const response = await fetch(`/api/v1/settings${endpoint}`, {
    ...options,
    headers: { ...headers, ...options?.headers },
  });
  
  if (!response.ok) {
    throw new Error(`API error: ${response.status}`);
  }
  
  return response.json();
}

// ═══════════════════════════════════════════════════════════════════════════════
// STORE
// ═══════════════════════════════════════════════════════════════════════════════

export const usePreferencesStore = create<PreferencesState>()(
  persist(
    (set, get) => ({
      filterSelection: emptyFilterSelection,
      isSynced: false,
      isLoading: false,
      lastSyncedAt: null,
      
      // Set full filter selection
      setFilterSelection: (selection: FilterSelection) => {
        set({ filterSelection: selection, isSynced: false });
        // Debounced sync to server
        get().syncToServer();
      },
      
      // Partial update
      updateFilterSelection: (updates: Partial<FilterSelection>) => {
        const current = get().filterSelection;
        const newSelection = { ...current, ...updates };
        set({ filterSelection: newSelection, isSynced: false });
        get().syncToServer();
      },
      
      // Clear all filters
      clearFilterSelection: () => {
        set({ filterSelection: emptyFilterSelection, isSynced: false });
        get().syncToServer();
      },
      
      // Document management
      addDocument: (doc: SelectedDocument) => {
        const current = get().filterSelection;
        // Avoid duplicates
        if (current.documents.some(d => d.doc_id === doc.doc_id)) return;
        
        const newSelection = {
          ...current,
          documents: [...current.documents, doc],
        };
        set({ filterSelection: newSelection, isSynced: false });
        get().syncToServer();
      },
      
      removeDocument: (docId: string) => {
        const current = get().filterSelection;
        const newSelection = {
          ...current,
          documents: current.documents.filter(d => d.doc_id !== docId),
        };
        set({ filterSelection: newSelection, isSynced: false });
        get().syncToServer();
      },
      
      // Department
      setDepartment: (department: string | null) => {
        const current = get().filterSelection;
        set({
          filterSelection: { ...current, department },
          isSynced: false,
        });
        get().syncToServer();
      },
      
      // Lock toggle
      setLocked: (locked: boolean) => {
        const current = get().filterSelection;
        set({
          filterSelection: { ...current, locked },
          isSynced: false,
        });
        get().syncToServer();
      },
      
      // Excel sheet selection
      setSelectedSheet: (selected_sheet: string | null) => {
        const current = get().filterSelection;
        set({
          filterSelection: { ...current, selected_sheet },
          isSynced: false,
        });
        get().syncToServer();
      },
      
      // Sync to server (debounced)
      syncToServer: (() => {
        let syncTimeout: ReturnType<typeof setTimeout> | null = null;
        
        return async () => {
          // Clear previous timeout
          if (syncTimeout) {
            clearTimeout(syncTimeout);
          }
          
          // Debounce: wait 500ms before syncing
          syncTimeout = setTimeout(async () => {
            const token = localStorage.getItem('eaip_access_token');
            if (!token) return; // Can't sync without auth
            
            const state = get();
            
            try {
              await fetchSettingsAPI('/user', {
                method: 'PUT',
                body: JSON.stringify({
                  filter_selection: {
                    documents: state.filterSelection.documents,
                    department: state.filterSelection.department,
                    locked: state.filterSelection.locked,
                    selected_sheet: state.filterSelection.selected_sheet,
                  },
                }),
              });
              
              set({
                isSynced: true,
                lastSyncedAt: new Date().toISOString(),
              });
            } catch (error) {
              console.warn('Failed to sync filter selection to server:', error);
            }
          }, 500);
        };
      })(),
      
      // Load from server (on login / page load)
      loadFromServer: async () => {
        const token = localStorage.getItem('eaip_access_token');
        if (!token) return; // Can't load without auth
        
        set({ isLoading: true });
        
        try {
          const data = await fetchSettingsAPI('/user');
          
          if (data.filter_selection) {
            // Server data takes precedence if it exists
            const serverSelection: FilterSelection = {
              documents: data.filter_selection.documents || [],
              department: data.filter_selection.department || null,
              locked: data.filter_selection.locked ?? false,
              selected_sheet: data.filter_selection.selected_sheet || null,
            };
            
            set({
              filterSelection: serverSelection,
              isSynced: true,
              lastSyncedAt: new Date().toISOString(),
              isLoading: false,
            });
          } else {
            // No server data - keep localStorage data but mark as not synced
            set({ isLoading: false });
          }
        } catch (error) {
          console.warn('Failed to load filter selection from server:', error);
          set({ isLoading: false });
        }
      },
    }),
    {
      name: 'eaip-preferences', // localStorage key
      partialize: (state) => ({
        filterSelection: state.filterSelection,
        lastSyncedAt: state.lastSyncedAt,
      }),
    }
  )
);

// ═══════════════════════════════════════════════════════════════════════════════
// HELPER HOOK
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * Helper to get the filter selection in ContextSelection format
 * compatible with ContextPicker component
 */
export function useFilterSelectionAsContext() {
  const filterSelection = usePreferencesStore((s) => s.filterSelection);
  
  return {
    documents: filterSelection.documents,
    department: filterSelection.department,
    locked: filterSelection.locked,
    selected_sheet: filterSelection.selected_sheet,
  };
}
