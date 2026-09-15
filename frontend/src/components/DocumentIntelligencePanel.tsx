/**
 * DocumentIntelligencePanel
 *
 * Add-on component for configuring Document Intelligence per Excel file.
 * Opened via the brain icon on the document card in Documents.tsx.
 *
 * Zero impact on existing functionality — this is a standalone panel
 * that reads/writes only to extra_data['doc_instructions'] via the new
 * GET/PUT /intelligence endpoints.
 */

import { useState, useEffect } from 'react';
import {
  X,
  BookOpen,
  Calculator,
  Route,
  Columns,
  MessageSquare,
  Plus,
  Trash2,
  Save,
  Loader2,
  Sparkles,
} from 'lucide-react';
import clsx from 'clsx';
import {
  DocIntelligence,
  DocGlossaryTerm,
  DocSheetRoute,
  DocColumnHint,
  DocSampleQA,
  EaipDocument,
  eaipDocumentsApi,
} from '@/lib/eaipApi';

// ─── Tab definition ──────────────────────────────────────────────────────────

type TabId = 'glossary' | 'rules' | 'routing' | 'hints' | 'qa';

const TABS: { id: TabId; label: string; icon: React.ReactNode }[] = [
  { id: 'glossary', label: 'Glossary',           icon: <BookOpen className="w-4 h-4" /> },
  { id: 'rules',    label: 'Calculation Rules',  icon: <Calculator className="w-4 h-4" /> },
  { id: 'routing',  label: 'Sheet Routing',      icon: <Route className="w-4 h-4" /> },
  { id: 'hints',    label: 'Column Hints',       icon: <Columns className="w-4 h-4" /> },
  { id: 'qa',       label: 'Sample Q&A',         icon: <MessageSquare className="w-4 h-4" /> },
];

// ─── Empty defaults ───────────────────────────────────────────────────────────

const emptyIntelligence = (): DocIntelligence => ({
  glossary: [],
  calculation_rules: [],
  sheet_routing: [],
  column_hints: [],
  sample_qa: [],
  skip_sheets: [],
  primary_sheet: undefined,
});

// ─── Props ────────────────────────────────────────────────────────────────────

interface Props {
  doc: EaipDocument;
  availableSheets?: string[];   // sheet names from agg.json if available
  onClose: () => void;
  onSaved: (doc: EaipDocument) => void;
}

// ─── Component ───────────────────────────────────────────────────────────────

export function DocumentIntelligencePanel({ doc, availableSheets = [], onClose, onSaved }: Props) {
  const [activeTab, setActiveTab] = useState<TabId>('glossary');
  const [intelligence, setIntelligence] = useState<DocIntelligence>(emptyIntelligence());
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [skipInput, setSkipInput] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  // ── Load existing intelligence on mount ──────────────────────────────────
  useEffect(() => {
    async function load() {
      setIsLoading(true);
      try {
        const res = await eaipDocumentsApi.getIntelligence(doc.doc_id);
        if (res.intelligence) {
          setIntelligence(res.intelligence);
        }
      } catch {
        // No intelligence yet — start empty
      } finally {
        setIsLoading(false);
      }
    }
    load();
  }, [doc.doc_id]);

  // ── Save ─────────────────────────────────────────────────────────────────
  async function handleSave() {
    setIsSaving(true);
    setError(null);
    try {
      await eaipDocumentsApi.saveIntelligence(doc.doc_id, intelligence);
      setSaved(true);
      // Propagate updated doc_instructions to parent list
      onSaved({ ...doc, doc_instructions: intelligence });
      setTimeout(() => setSaved(false), 2000);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to save intelligence');
    } finally {
      setIsSaving(false);
    }
  }

  // ── Generic list mutators ────────────────────────────────────────────────
  function addGlossary() {
    setIntelligence(prev => ({
      ...prev,
      glossary: [...prev.glossary, { term: '', definition: '' }],
    }));
  }
  function updateGlossary(i: number, field: keyof DocGlossaryTerm, value: string) {
    setIntelligence(prev => ({
      ...prev,
      glossary: prev.glossary.map((g, idx) => idx === i ? { ...g, [field]: value } : g),
    }));
  }
  function removeGlossary(i: number) {
    setIntelligence(prev => ({ ...prev, glossary: prev.glossary.filter((_, idx) => idx !== i) }));
  }

  function addRule() {
    setIntelligence(prev => ({ ...prev, calculation_rules: [...prev.calculation_rules, ''] }));
  }
  function updateRule(i: number, value: string) {
    setIntelligence(prev => ({
      ...prev,
      calculation_rules: prev.calculation_rules.map((r, idx) => idx === i ? value : r),
    }));
  }
  function removeRule(i: number) {
    setIntelligence(prev => ({ ...prev, calculation_rules: prev.calculation_rules.filter((_, idx) => idx !== i) }));
  }

  function addRoute() {
    setIntelligence(prev => ({
      ...prev,
      sheet_routing: [...prev.sheet_routing, { topic: '', sheet: '' }],
    }));
  }
  function updateRoute(i: number, field: keyof DocSheetRoute, value: string) {
    setIntelligence(prev => ({
      ...prev,
      sheet_routing: prev.sheet_routing.map((r, idx) => idx === i ? { ...r, [field]: value } : r),
    }));
  }
  function removeRoute(i: number) {
    setIntelligence(prev => ({ ...prev, sheet_routing: prev.sheet_routing.filter((_, idx) => idx !== i) }));
  }

  function addHint() {
    setIntelligence(prev => ({
      ...prev,
      column_hints: [...prev.column_hints, { column: '', meaning: '' }],
    }));
  }
  function updateHint(i: number, field: keyof DocColumnHint, value: string) {
    setIntelligence(prev => ({
      ...prev,
      column_hints: prev.column_hints.map((h, idx) => idx === i ? { ...h, [field]: value } : h),
    }));
  }
  function removeHint(i: number) {
    setIntelligence(prev => ({ ...prev, column_hints: prev.column_hints.filter((_, idx) => idx !== i) }));
  }

  function addQA() {
    setIntelligence(prev => ({
      ...prev,
      sample_qa: [...prev.sample_qa, { question: '', hint: '' }],
    }));
  }
  function updateQA(i: number, field: keyof DocSampleQA, value: string) {
    setIntelligence(prev => ({
      ...prev,
      sample_qa: prev.sample_qa.map((q, idx) => idx === i ? { ...q, [field]: value } : q),
    }));
  }
  function removeQA(i: number) {
    setIntelligence(prev => ({ ...prev, sample_qa: prev.sample_qa.filter((_, idx) => idx !== i) }));
  }

  function addSkipSheet() {
    const s = skipInput.trim();
    if (s && !intelligence.skip_sheets.includes(s)) {
      setIntelligence(prev => ({ ...prev, skip_sheets: [...prev.skip_sheets, s] }));
    }
    setSkipInput('');
  }
  function removeSkipSheet(s: string) {
    setIntelligence(prev => ({ ...prev, skip_sheets: prev.skip_sheets.filter(x => x !== s) }));
  }

  // ── Shared input style ───────────────────────────────────────────────────
  const inputCls = 'w-full px-3 py-2 rounded-lg bg-muted border border-border text-foreground text-sm placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-blue-500';
  const rowCls   = 'flex gap-2 items-start mb-2';

  // ── Render ───────────────────────────────────────────────────────────────
  return (
    <div className="fixed inset-0 z-50 flex">
      {/* Backdrop */}
      <div className="flex-1 bg-black/40" onClick={onClose} />

      {/* Panel */}
      <div className="w-full max-w-xl bg-card border-l border-border flex flex-col h-full overflow-hidden shadow-2xl">

        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-3">
            <Sparkles className="w-5 h-5 text-blue-400" />
            <div>
              <p className="font-semibold text-sm">Document Intelligence</p>
              <p className="text-xs text-muted-foreground truncate max-w-[260px]">{doc.title} · {doc.department}</p>
            </div>
          </div>
          <button onClick={onClose} className="p-2 rounded-lg hover:bg-muted transition-colors" aria-label="Close">
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-border overflow-x-auto shrink-0">
          {TABS.map(tab => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={clsx(
                'flex items-center gap-1.5 px-4 py-2.5 text-xs font-medium whitespace-nowrap border-b-2 transition-colors',
                activeTab === tab.id
                  ? 'border-blue-500 text-blue-400'
                  : 'border-transparent text-muted-foreground hover:text-foreground'
              )}
            >
              {tab.icon}
              {tab.label}
            </button>
          ))}
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {isLoading ? (
            <div className="flex items-center justify-center h-32">
              <Loader2 className="w-6 h-6 animate-spin text-blue-400" />
            </div>
          ) : (
            <>
              {/* ── GLOSSARY ──────────────────────────────────────────────── */}
              {activeTab === 'glossary' && (
                <div>
                  <p className="text-xs text-muted-foreground mb-4">
                    Define abbreviations and business terms so the agent understands your data's language.
                    Example: <code className="text-xs bg-muted px-1 rounded">AFDA = Allowance for doubtful accounts — exclude from revenue</code>
                  </p>
                  <div className="grid grid-cols-[1fr_1.5fr_auto] gap-x-2 mb-2">
                    <span className="text-xs text-muted-foreground font-medium">Term</span>
                    <span className="text-xs text-muted-foreground font-medium">Meaning</span>
                    <span />
                  </div>
                  {intelligence.glossary.map((g, i) => (
                    <div key={i} className="grid grid-cols-[1fr_1.5fr_auto] gap-x-2 mb-2 items-center">
                      <input
                        className={inputCls}
                        placeholder="e.g. PS"
                        value={g.term}
                        onChange={e => updateGlossary(i, 'term', e.target.value)}
                      />
                      <input
                        className={inputCls}
                        placeholder="e.g. Professional Services"
                        value={g.definition}
                        onChange={e => updateGlossary(i, 'definition', e.target.value)}
                      />
                      <button onClick={() => removeGlossary(i)} className="p-1.5 rounded hover:bg-muted text-red-400" aria-label="Remove">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                  <button onClick={addGlossary} className="flex items-center gap-1.5 text-sm text-blue-400 hover:text-blue-300 mt-1">
                    <Plus className="w-4 h-4" /> Add term
                  </button>

                  {/* Skip sheets + Primary sheet (shown on every tab for convenience) */}
                  <div className="mt-6 pt-5 border-t border-border">
                    <p className="text-xs font-medium mb-2">Exclude sheets from queries</p>
                    <div className="flex flex-wrap gap-1.5 mb-2">
                      {intelligence.skip_sheets.map(s => (
                        <span key={s} className="inline-flex items-center gap-1 bg-muted rounded-md px-2 py-1 text-xs">
                          {s}
                          <button onClick={() => removeSkipSheet(s)} className="text-muted-foreground hover:text-red-400 ml-0.5">×</button>
                        </span>
                      ))}
                    </div>
                    <div className="flex gap-2">
                      <input
                        className={clsx(inputCls, 'flex-1')}
                        placeholder="Sheet name to skip"
                        value={skipInput}
                        onChange={e => setSkipInput(e.target.value)}
                        onKeyDown={e => e.key === 'Enter' && addSkipSheet()}
                      />
                      <button onClick={addSkipSheet} className="px-3 py-2 rounded-lg bg-muted hover:bg-muted/80 text-sm">Add</button>
                    </div>

                    <p className="text-xs font-medium mt-4 mb-2">Primary sheet (default when no routing rule matches)</p>
                    <select
                      className={clsx(inputCls, 'w-auto min-w-[180px]')}
                      value={intelligence.primary_sheet || ''}
                      onChange={e => setIntelligence(prev => ({ ...prev, primary_sheet: e.target.value || undefined }))}
                    >
                      <option value="">— auto-detect —</option>
                      {availableSheets.map(s => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </div>
                </div>
              )}

              {/* ── CALCULATION RULES ─────────────────────────────────────── */}
              {activeTab === 'rules' && (
                <div>
                  <p className="text-xs text-muted-foreground mb-4">
                    Define how the agent should calculate key metrics. Use plain English.
                    Example: <code className="text-xs bg-muted px-1 rounded">Total Revenue = SUM(Revenue Amount USD) WHERE Rev/AFDA = 'Revenue'</code>
                  </p>
                  {intelligence.calculation_rules.map((rule, i) => (
                    <div key={i} className={rowCls}>
                      <input
                        className={clsx(inputCls, 'flex-1')}
                        placeholder="e.g. Net Revenue = SUM(Revenue Amount USD) excluding AFDA rows"
                        value={rule}
                        onChange={e => updateRule(i, e.target.value)}
                      />
                      <button onClick={() => removeRule(i)} className="p-2 rounded hover:bg-muted text-red-400 mt-0.5" aria-label="Remove">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                  <button onClick={addRule} className="flex items-center gap-1.5 text-sm text-blue-400 hover:text-blue-300 mt-1">
                    <Plus className="w-4 h-4" /> Add rule
                  </button>
                </div>
              )}

              {/* ── SHEET ROUTING ─────────────────────────────────────────── */}
              {activeTab === 'routing' && (
                <div>
                  <p className="text-xs text-muted-foreground mb-4">
                    Tell the agent which sheet to use for which type of question. Topic keywords are matched against the user's query.
                  </p>
                  <div className="grid grid-cols-[1fr_1fr_auto] gap-x-2 mb-2">
                    <span className="text-xs text-muted-foreground font-medium">Query topic / keywords</span>
                    <span className="text-xs text-muted-foreground font-medium">Use this sheet</span>
                    <span />
                  </div>
                  {intelligence.sheet_routing.map((r, i) => (
                    <div key={i} className="grid grid-cols-[1fr_1fr_auto] gap-x-2 mb-2 items-center">
                      <input
                        className={inputCls}
                        placeholder="e.g. revenue customer"
                        value={r.topic}
                        onChange={e => updateRoute(i, 'topic', e.target.value)}
                      />
                      <input
                        className={inputCls}
                        placeholder="e.g. Data Conso"
                        value={r.sheet}
                        onChange={e => updateRoute(i, 'sheet', e.target.value)}
                      />
                      <button onClick={() => removeRoute(i)} className="p-1.5 rounded hover:bg-muted text-red-400" aria-label="Remove">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                  <button onClick={addRoute} className="flex items-center gap-1.5 text-sm text-blue-400 hover:text-blue-300 mt-1">
                    <Plus className="w-4 h-4" /> Add routing rule
                  </button>
                </div>
              )}

              {/* ── COLUMN HINTS ──────────────────────────────────────────── */}
              {activeTab === 'hints' && (
                <div>
                  <p className="text-xs text-muted-foreground mb-4">
                    Explain what each column means in business terms so the agent uses the right column for each query.
                  </p>
                  <div className="grid grid-cols-[1fr_1.5fr_auto] gap-x-2 mb-2">
                    <span className="text-xs text-muted-foreground font-medium">Column name</span>
                    <span className="text-xs text-muted-foreground font-medium">Business meaning</span>
                    <span />
                  </div>
                  {intelligence.column_hints.map((h, i) => (
                    <div key={i} className="grid grid-cols-[1fr_1.5fr_auto] gap-x-2 mb-2 items-center">
                      <input
                        className={inputCls}
                        placeholder="e.g. Rev/AFDA"
                        value={h.column}
                        onChange={e => updateHint(i, 'column', e.target.value)}
                      />
                      <input
                        className={inputCls}
                        placeholder="e.g. Inclusion flag: Revenue=include, AFDA=exclude"
                        value={h.meaning}
                        onChange={e => updateHint(i, 'meaning', e.target.value)}
                      />
                      <button onClick={() => removeHint(i)} className="p-1.5 rounded hover:bg-muted text-red-400" aria-label="Remove">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                  <button onClick={addHint} className="flex items-center gap-1.5 text-sm text-blue-400 hover:text-blue-300 mt-1">
                    <Plus className="w-4 h-4" /> Add column hint
                  </button>
                </div>
              )}

              {/* ── SAMPLE Q&A ────────────────────────────────────────────── */}
              {activeTab === 'qa' && (
                <div>
                  <p className="text-xs text-muted-foreground mb-4">
                    Pre-seed expected questions with routing hints. Used as few-shot examples for the agent and as test cases after reindexing.
                  </p>
                  {intelligence.sample_qa.map((qa, i) => (
                    <div key={i} className="bg-muted/50 rounded-xl p-3 mb-3 border border-border">
                      <div className="flex justify-between items-center mb-2">
                        <span className="text-xs text-muted-foreground font-medium">Q&A #{i + 1}</span>
                        <button onClick={() => removeQA(i)} className="p-1 rounded hover:bg-muted text-red-400" aria-label="Remove">
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                      <input
                        className={clsx(inputCls, 'mb-2')}
                        placeholder="Sample question e.g. What is our total 2025 revenue?"
                        value={qa.question}
                        onChange={e => updateQA(i, 'question', e.target.value)}
                      />
                      <input
                        className={inputCls}
                        placeholder="Hint e.g. Use 2025 sheet, sum Revenue Amount USD where Rev/AFDA=Revenue"
                        value={qa.hint}
                        onChange={e => updateQA(i, 'hint', e.target.value)}
                      />
                    </div>
                  ))}
                  <button onClick={addQA} className="flex items-center gap-1.5 text-sm text-blue-400 hover:text-blue-300 mt-1">
                    <Plus className="w-4 h-4" /> Add sample Q&A
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-4 border-t border-border flex items-center justify-between gap-3 shrink-0">
          <div className="text-xs text-muted-foreground">
            {saved
              ? <span className="text-emerald-400">✓ Saved — applies to all future queries on this file</span>
              : 'Changes apply immediately after saving.'}
          </div>
          {error && <p className="text-xs text-red-400 flex-1">{error}</p>}
          <div className="flex gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2 rounded-lg text-sm border border-border hover:bg-muted transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              disabled={isSaving}
              className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm bg-blue-500 hover:bg-blue-600 text-white transition-colors disabled:opacity-50"
            >
              {isSaving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              Save Intelligence
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
