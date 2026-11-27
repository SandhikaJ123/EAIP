/**
 * Context Picker Component
 * 
 * Allows users to select documents and departments to scope their queries.
 * Copilot-style UI with:
 * - Source selector (All / Documents) - currently hidden (SHOW_SOURCE_SELECTOR)
 * - [+ Files] button for multi-select document picker
 * - [+ Views] button for database view picker
 * - Department dropdown, placed next to [+ Files]
 * - Selected file/view chips with remove option
 * - Lock toggle for context persistence
 */

import { useState, useEffect, useRef } from 'react';
import { 
  Plus, 
  X, 
  FileText, 
  FolderOpen, 
  Lock,
  Search,
  ChevronDown,
  Check,
  Database,
  Table2,
} from 'lucide-react';
import clsx from 'clsx';
import { eaipDocumentsApi, eaipDBSourcesApi } from '@/lib/eaipApi';

// Types
export type SourceFilter = 'auto' | 'documents' | 'database';

export interface SelectedDocument {
  doc_id: string;
  title: string;
  department: string;
  file_type?: string;  // e.g., 'xlsx', 'pdf', 'docx'
}

export interface SelectedDBView {
  view_id: string;
  view_name: string;
  department: string;
  row_count?: number;
}

export interface ContextSelection {
  documents: SelectedDocument[];
  department: string | null; // null means "All Departments"
  locked: boolean;
  selected_sheet?: string | null;  // For Excel files: selected sheet name
  source_filter: SourceFilter;  // NEW: Source routing
  db_views: SelectedDBView[];   // NEW: Selected database views
}

interface ContextPickerProps {
  selection: ContextSelection;
  onSelectionChange: (selection: ContextSelection) => void;
}

interface DocumentItem {
  doc_id: string;
  title: string;
  department: string;
  file_type: string;
}

interface DBViewItem {
  view_id: string;
  view_name: string;
  department: string;
  row_count?: number;
  description?: string;
}

// Excel file extensions
const EXCEL_EXTENSIONS = ['xlsx', 'xls', 'xlsm', 'xlsb', 'csv'];

// Source filter options
const SOURCE_OPTIONS: { value: SourceFilter; label: string; icon: typeof FileText }[] = [
  { value: 'auto', label: 'All', icon: Search },
  { value: 'documents', label: 'Docs', icon: FileText },
];

// The All / Docs toggle is hidden: database views are not offered in the picker,
// so 'All' and 'Docs' searched the same documents. Queries use 'auto'.
// Set to true to show the toggle again.
const SHOW_SOURCE_SELECTOR = false;

export function ContextPicker({ selection, onSelectionChange }: ContextPickerProps) {
  const [showFilePicker, setShowFilePicker] = useState(false);
  const [showViewPicker, setShowViewPicker] = useState(false);
  const [showDeptDropdown, setShowDeptDropdown] = useState(false);
  const [showSheetDropdown, setShowSheetDropdown] = useState(false);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [dbViews, setDbViews] = useState<DBViewItem[]>([]);
  const [departments, setDepartments] = useState<string[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [viewSearchQuery, setViewSearchQuery] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingViews, setIsLoadingViews] = useState(false);
  const [sheetNames, setSheetNames] = useState<string[]>([]);
  const [isLoadingSheets, setIsLoadingSheets] = useState(false);
  
  const filePickerRef = useRef<HTMLDivElement>(null);
  const viewPickerRef = useRef<HTMLDivElement>(null);
  const deptDropdownRef = useRef<HTMLDivElement>(null);
  const sheetDropdownRef = useRef<HTMLDivElement>(null);

  // Load documents and extract departments
  useEffect(() => {
    loadDocuments();
  }, []);

  // Load sheet names when an Excel file is selected
  useEffect(() => {
    async function loadSheetNames() {
      // Check if first selected document is an Excel file
      const firstDoc = selection.documents[0];
      if (!firstDoc) {
        setSheetNames([]);
        return;
      }
      
      const fileType = firstDoc.file_type?.toLowerCase() || 
        firstDoc.title.split('.').pop()?.toLowerCase() || '';
      
      if (!EXCEL_EXTENSIONS.includes(fileType)) {
        setSheetNames([]);
        return;
      }
      
      setIsLoadingSheets(true);
      try {
        const metadata = await eaipDocumentsApi.getMetadata(firstDoc.doc_id);
        setSheetNames(metadata.sheet_names || []);
      } catch (error) {
        console.error('Failed to load sheet names:', error);
        setSheetNames([]);
      } finally {
        setIsLoadingSheets(false);
      }
    }
    
    loadSheetNames();
  }, [selection.documents]);

  // Close dropdowns on outside click
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (filePickerRef.current && !filePickerRef.current.contains(event.target as Node)) {
        setShowFilePicker(false);
      }
      if (viewPickerRef.current && !viewPickerRef.current.contains(event.target as Node)) {
        setShowViewPicker(false);
      }
      if (deptDropdownRef.current && !deptDropdownRef.current.contains(event.target as Node)) {
        setShowDeptDropdown(false);
      }
      if (sheetDropdownRef.current && !sheetDropdownRef.current.contains(event.target as Node)) {
        setShowSheetDropdown(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Load DB views when database source selected
  useEffect(() => {
    if (selection.source_filter === 'database' && dbViews.length === 0) {
      loadDBViews();
    }
  }, [selection.source_filter]);

  async function loadDBViews() {
    setIsLoadingViews(true);
    try {
      const result = await eaipDBSourcesApi.listViews();
      const views = result.views || [];
      setDbViews(views.map(v => ({
        view_id: v.id,
        view_name: v.view_name,
        department: v.department ?? '',   // backend has no department field; default to empty string
        row_count: v.row_count ?? undefined,
        description: v.description ?? undefined,
      })));
      // Extract departments from views (merge with document departments)
      const viewDepts = [...new Set(views.filter(v => v.department).map(v => v.department))] as string[];
      setDepartments(prev => [...new Set([...prev, ...viewDepts])].sort() as string[]);
    } catch (error) {
      console.error('Failed to load DB views:', error);
    } finally {
      setIsLoadingViews(false);
    }
  }

  async function loadDocuments() {
    setIsLoading(true);
    try {
      const response = await eaipDocumentsApi.list({ limit: '200', status: 'indexed' });
      setDocuments(response.documents.map(d => ({
        doc_id: d.doc_id,
        title: d.title,
        department: d.department,
        file_type: d.file_type,
      })));
      
      // Extract unique departments
      const depts = [...new Set(response.documents.map(d => d.department))].sort();
      setDepartments(depts);
    } catch (error) {
      console.error('Failed to load documents:', error);
    } finally {
      setIsLoading(false);
    }
  }

  function toggleDocument(doc: DocumentItem) {
    const isSelected = selection.documents.some(d => d.doc_id === doc.doc_id);
    
    if (isSelected) {
      const newDocs = selection.documents.filter(d => d.doc_id !== doc.doc_id);
      const hasAnySelection = newDocs.length > 0 || !!selection.department;
      onSelectionChange({
        ...selection,
        documents: newDocs,
        locked: hasAnySelection, // Auto-unlock if no selection left
        selected_sheet: null, // Clear sheet when document removed
      });
    } else {
      onSelectionChange({
        ...selection,
        documents: [...selection.documents, {
          doc_id: doc.doc_id,
          title: doc.title,
          department: doc.department,
          file_type: doc.file_type,  // Include file type for Excel detection
        }],
        locked: true, // Auto-lock when selecting
        selected_sheet: null, // Clear sheet when new document added
      });
    }
  }

  function removeDocument(docId: string) {
    const newDocs = selection.documents.filter(d => d.doc_id !== docId);
    const hasAnySelection = newDocs.length > 0 || !!selection.department || selection.db_views.length > 0;
    onSelectionChange({
      ...selection,
      documents: newDocs,
      locked: hasAnySelection, // Auto-unlock if no selection left
      selected_sheet: newDocs.length === 0 ? null : selection.selected_sheet, // Clear sheet if no docs
    });
  }

  function toggleDBView(view: DBViewItem) {
    const isSelected = selection.db_views.some(v => v.view_id === view.view_id);

    if (isSelected) {
      const newViews = selection.db_views.filter(v => v.view_id !== view.view_id);
      const hasAnySelection = newViews.length > 0 || !!selection.department || selection.documents.length > 0;
      onSelectionChange({
        ...selection,
        source_filter: newViews.length > 0 ? 'database' : 'auto',  // revert when last view removed
        db_views: newViews,
        locked: hasAnySelection,
      });
    } else {
      onSelectionChange({
        ...selection,
        source_filter: 'database',   // signal backend to skip doc cache and route to DB engine
        db_views: [...selection.db_views, {
          view_id: view.view_id,
          view_name: view.view_name,
          department: view.department,
          row_count: view.row_count,
        }],
        locked: true,
      });
    }
    // Close picker after selecting/deselecting so focus returns to the chat textarea
    setShowViewPicker(false);
  }

  function removeDBView(viewId: string) {
    const newViews = selection.db_views.filter(v => v.view_id !== viewId);
    const hasAnySelection = newViews.length > 0 || !!selection.department || selection.documents.length > 0;
    onSelectionChange({
      ...selection,
      source_filter: newViews.length > 0 ? 'database' : 'auto',
      db_views: newViews,
      locked: hasAnySelection,
    });
  }

  function setSourceFilter(source: SourceFilter) {
    // When leaving 'database' mode, clear db_views so db_view_ids is never
    // sent for non-database queries (prevents hard-routing to DB engine).
    const clearDbViews = source !== 'database';
    const hasAnySelection =
      selection.documents.length > 0 ||
      !!selection.department ||
      (!clearDbViews && selection.db_views.length > 0);

    onSelectionChange({
      ...selection,
      source_filter: source,
      db_views: clearDbViews ? [] : selection.db_views,
      locked: hasAnySelection,
    });
  }

  function setDepartment(dept: string | null) {
    const hasAnySelection = selection.documents.length > 0 || !!dept || selection.db_views.length > 0;
    onSelectionChange({
      ...selection,
      department: dept,
      locked: hasAnySelection, // Auto-lock/unlock based on selection
    });
    setShowDeptDropdown(false);
  }

  function clearAll() {
    onSelectionChange({
      documents: [],
      department: null,
      locked: false, // Cleared = unlocked
      selected_sheet: null,
      source_filter: 'auto',
      db_views: [],
    });
  }

  // Filter documents by search and department
  const filteredDocuments = documents.filter(doc => {
    const matchesSearch = !searchQuery || 
      doc.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      doc.department.toLowerCase().includes(searchQuery.toLowerCase());
    const matchesDept = !selection.department || doc.department === selection.department;
    return matchesSearch && matchesDept;
  });

  // Filter DB views by search and department
  const filteredDBViews = dbViews.filter(view => {
    const matchesSearch = !viewSearchQuery || 
      view.view_name.toLowerCase().includes(viewSearchQuery.toLowerCase()) ||
      view.department.toLowerCase().includes(viewSearchQuery.toLowerCase());
    const matchesDept = !selection.department || view.department === selection.department;
    return matchesSearch && matchesDept;
  });

  const hasSelection = selection.documents.length > 0 || selection.department || selection.db_views.length > 0;

  return (
    <div className="w-full">
      {/* Context Bar - Always shown but collapses when empty */}
      <div className={clsx(
        'flex items-center gap-2 px-4 py-2 bg-card/50 border-b border-border transition-all',
        !hasSelection && 'py-1.5'
      )}>
        {/* Source Selector (All / Docs) - hidden, see SHOW_SOURCE_SELECTOR */}
        {SHOW_SOURCE_SELECTOR && (
          <div className="flex items-center rounded-lg bg-muted p-0.5">
            {SOURCE_OPTIONS.map(opt => (
              <button
                key={opt.value}
                onClick={() => setSourceFilter(opt.value)}
                className={clsx(
                  'flex items-center gap-1 px-2 py-1 rounded text-xs font-medium transition-colors',
                  selection.source_filter === opt.value
                    ? 'bg-blue-500/20 text-blue-400'
                    : 'text-muted-foreground hover:text-foreground'
                )}
              >
                <opt.icon className="w-3 h-3" />
                {opt.label}
              </button>
            ))}
          </div>
        )}

        {/* Department Dropdown - first: choosing a department also narrows the [+ Files] list */}
        <div className="relative" ref={deptDropdownRef}>
          <button
            onClick={() => setShowDeptDropdown(!showDeptDropdown)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-muted hover:bg-muted text-sm transition-colors"
          >
            <FolderOpen className="w-4 h-4" />
            <span>{selection.department || 'All Depts'}</span>
            <ChevronDown className="w-4 h-4" />
          </button>

          {showDeptDropdown && (
            <div className="absolute bottom-full left-0 mb-2 w-48 bg-card rounded-xl border border-border shadow-xl z-50 py-1">
              <button
                onClick={() => setDepartment(null)}
                className={clsx(
                  'w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted text-left',
                  !selection.department && 'text-blue-400'
                )}
              >
                <FolderOpen className="w-4 h-4" />
                All Departments
                {!selection.department && <Check className="w-4 h-4 ml-auto" />}
              </button>
              <div className="h-px bg-muted my-1" />
              {departments.map(dept => (
                <button
                  key={dept}
                  onClick={() => setDepartment(dept)}
                  className={clsx(
                    'w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted text-left',
                    selection.department === dept && 'text-blue-400'
                  )}
                >
                  <FolderOpen className="w-4 h-4" />
                  {dept}
                  {selection.department === dept && <Check className="w-4 h-4 ml-auto" />}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Add Files Button (visible for auto/documents source) */}
        {(selection.source_filter === 'auto' || selection.source_filter === 'documents') && (
          <div className="relative" ref={filePickerRef}>
            <button
              onClick={() => setShowFilePicker(!showFilePicker)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-muted hover:bg-muted text-sm transition-colors"
            >
              <Plus className="w-4 h-4" />
              <span>Files</span>
            </button>

            {/* File Picker Modal */}
          {showFilePicker && (
            <div className="absolute bottom-full left-0 mb-2 w-80 bg-card rounded-xl border border-border shadow-xl z-50">
              <div className="p-3 border-b border-border">
                <div className="flex items-center justify-between mb-2">
                  <span className="font-medium">Select Documents</span>
                  <button
                    onClick={() => setShowFilePicker(false)}
                    className="p-1 rounded hover:bg-muted"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <div className="relative">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                  <input
                    type="text"
                    placeholder="Search documents..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="w-full pl-9 pr-3 py-2 rounded-lg bg-muted border border-border text-sm placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
              </div>

              <div className="max-h-64 overflow-y-auto p-2">
                {isLoading ? (
                  <div className="text-center py-4 text-muted-foreground text-sm">Loading...</div>
                ) : filteredDocuments.length === 0 ? (
                  <div className="text-center py-4 text-muted-foreground text-sm">No documents found</div>
                ) : (
                  <div className="space-y-1">
                    {filteredDocuments.map(doc => {
                      const isSelected = selection.documents.some(d => d.doc_id === doc.doc_id);
                      return (
                        <button
                          key={doc.doc_id}
                          onClick={() => toggleDocument(doc)}
                          className={clsx(
                            'w-full flex items-center gap-2 p-2 rounded-lg text-left text-sm transition-colors',
                            isSelected ? 'bg-blue-500/20 text-blue-400' : 'hover:bg-muted'
                          )}
                        >
                          <div className={clsx(
                            'w-5 h-5 rounded border flex items-center justify-center flex-shrink-0',
                            isSelected ? 'bg-blue-500 border-blue-500' : 'border-slate-500'
                          )}>
                            {isSelected && <Check className="w-3 h-3 text-white" />}
                          </div>
                          <FileText className="w-4 h-4 text-muted-foreground flex-shrink-0" />
                          <div className="flex-1 min-w-0">
                            <div className="truncate">{doc.title}</div>
                            <div className="text-xs text-muted-foreground">{doc.department}</div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="p-3 border-t border-border flex items-center justify-between">
                <span className="text-sm text-muted-foreground">
                  {selection.documents.length} selected
                </span>
                <button
                  onClick={() => setShowFilePicker(false)}
                  className="px-3 py-1.5 rounded-lg bg-blue-500 hover:bg-blue-600 text-sm font-medium transition-colors"
                >
                  Done
                </button>
              </div>
            </div>
          )}
        </div>
        )}

        {/* Add Views Button (visible for auto/database source) */}
        {false && (
          <div className="relative" ref={viewPickerRef}>
            <button
              onClick={() => setShowViewPicker(!showViewPicker)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-muted hover:bg-muted text-sm transition-colors"
            >
              <Plus className="w-4 h-4" />
              <Database className="w-4 h-4" />
              <span>Views</span>
            </button>

            {/* View Picker Modal */}
            {showViewPicker && (
              <div className="absolute bottom-full left-0 mb-2 w-80 bg-card rounded-xl border border-border shadow-xl z-50">
                <div className="p-3 border-b border-border">
                  <div className="flex items-center justify-between mb-2">
                    <span className="font-medium">Select Database Views</span>
                    <button
                      onClick={() => setShowViewPicker(false)}
                      className="p-1 rounded hover:bg-muted"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                  <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                    <input
                      type="text"
                      placeholder="Search views..."
                      value={viewSearchQuery}
                      onChange={(e) => setViewSearchQuery(e.target.value)}
                      className="w-full pl-9 pr-3 py-2 rounded-lg bg-muted border border-border text-sm placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-purple-500"
                    />
                  </div>
                </div>

                <div className="max-h-64 overflow-y-auto p-2">
                  {isLoadingViews ? (
                    <div className="text-center py-4 text-muted-foreground text-sm">Loading...</div>
                  ) : filteredDBViews.length === 0 ? (
                    <div className="text-center py-4 text-muted-foreground text-sm">No views found</div>
                  ) : (
                    <div className="space-y-1">
                      {filteredDBViews.map(view => {
                        const isSelected = selection.db_views.some(v => v.view_id === view.view_id);
                        return (
                          <button
                            key={view.view_id}
                            onClick={() => toggleDBView(view)}
                            className={clsx(
                              'w-full flex items-center gap-2 p-2 rounded-lg text-left text-sm transition-colors',
                              isSelected ? 'bg-purple-500/20 text-purple-400' : 'hover:bg-muted'
                            )}
                          >
                            <div className={clsx(
                              'w-5 h-5 rounded border flex items-center justify-center flex-shrink-0',
                              isSelected ? 'bg-purple-500 border-purple-500' : 'border-slate-500'
                            )}>
                              {isSelected && <Check className="w-3 h-3 text-white" />}
                            </div>
                            <Table2 className="w-4 h-4 text-muted-foreground flex-shrink-0" />
                            <div className="flex-1 min-w-0">
                              <div className="truncate">{view.view_name}</div>
                              <div className="text-xs text-muted-foreground">
                                {view.department} {view.row_count ? `• ${view.row_count.toLocaleString()} rows` : ''}
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                <div className="p-3 border-t border-border flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">
                    {selection.db_views.length} selected
                  </span>
                  <button
                    onClick={() => setShowViewPicker(false)}
                    className="px-3 py-1.5 rounded-lg bg-purple-500 hover:bg-purple-600 text-sm font-medium transition-colors"
                  >
                    Done
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Selected Documents Chips */}
        {selection.documents.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            {selection.documents.map(doc => (
              <div
                key={doc.doc_id}
                className="flex items-center gap-1.5 px-2 py-1 rounded-lg bg-blue-500/20 text-blue-400 text-sm"
              >
                <FileText className="w-3.5 h-3.5" />
                <span className="max-w-32 truncate">{doc.title}</span>
                <button
                  onClick={() => removeDocument(doc.doc_id)}
                  className="p-0.5 rounded hover:bg-blue-500/30"
                >
                  <X className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Selected DB Views Chips */}
        {selection.db_views.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            {selection.db_views.map(view => (
              <div
                key={view.view_id}
                className="flex items-center gap-1.5 px-2 py-1 rounded-lg bg-purple-500/20 text-purple-400 text-sm"
              >
                <Table2 className="w-3.5 h-3.5" />
                <span className="max-w-32 truncate">{view.view_name}</span>
                <button
                  onClick={() => removeDBView(view.view_id)}
                  className="p-0.5 rounded hover:bg-purple-500/30"
                >
                  <X className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Sheet Selector (for Excel files) */}
        {sheetNames.length > 0 && (
          <div className="relative" ref={sheetDropdownRef}>
            <button
              onClick={() => setShowSheetDropdown(!showSheetDropdown)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-green-500/20 hover:bg-green-500/30 text-green-400 text-sm transition-colors"
              disabled={isLoadingSheets}
            >
              {isLoadingSheets ? (
                <span className="animate-pulse">Loading...</span>
              ) : (
                <>
                  <FileText className="w-3.5 h-3.5" />
                  <span>{selection.selected_sheet || 'All Sheets'}</span>
                  <ChevronDown className="w-3.5 h-3.5" />
                </>
              )}
            </button>

            {showSheetDropdown && (
              <div className="absolute bottom-full left-0 mb-2 w-48 bg-card rounded-xl border border-border shadow-xl z-50 py-1">
                <button
                  onClick={() => {
                    onSelectionChange({ ...selection, selected_sheet: null });
                    setShowSheetDropdown(false);
                  }}
                  className={clsx(
                    'w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted text-left',
                    !selection.selected_sheet && 'text-green-400'
                  )}
                >
                  <FileText className="w-4 h-4" />
                  All Sheets
                  {!selection.selected_sheet && <Check className="w-4 h-4 ml-auto" />}
                </button>
                <div className="h-px bg-muted my-1" />
                {sheetNames.map(sheet => (
                  <button
                    key={sheet}
                    onClick={() => {
                      onSelectionChange({ ...selection, selected_sheet: sheet });
                      setShowSheetDropdown(false);
                    }}
                    className={clsx(
                      'w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted text-left',
                      selection.selected_sheet === sheet && 'text-green-400'
                    )}
                  >
                    <FileText className="w-4 h-4" />
                    <span className="truncate">{sheet}</span>
                    {selection.selected_sheet === sheet && <Check className="w-4 h-4 ml-auto flex-shrink-0" />}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Spacer */}
        <div className="flex-1" />

        {/* Clear All Button */}
        {hasSelection && (
          <button
            onClick={clearAll}
            className="text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            Clear
          </button>
        )}

        {/* Lock Status Indicator (auto-managed) */}
        {hasSelection && (
          <div
            className="p-1.5 rounded-lg bg-amber-500/20 text-amber-400"
            title="Context locked - will persist across messages until cleared"
          >
            <Lock className="w-4 h-4" />
          </div>
        )}
      </div>
    </div>
  );
}

// Default/empty selection
export const emptyContextSelection: ContextSelection = {
  documents: [],
  department: null,
  locked: false,
  selected_sheet: null,
  source_filter: 'auto',
  db_views: [],
};
