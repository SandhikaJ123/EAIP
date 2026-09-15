/**
 * DocCandidatesCard
 *
 * Rendered when the backend returns doc_candidates instead of an answer.
 * Lets the user select which documents to search, then re-submits the
 * original query scoped to the confirmed doc_ids.
 */

import { useState } from 'react';
import { FileText, Search, ChevronDown, ChevronUp } from 'lucide-react';
import type { DocCandidate } from '@/lib/eaipApi';

interface Props {
  candidates: DocCandidate[];
  originalQuery: string;
  onConfirm: (docIds: string[]) => void;
}

export function DocCandidatesCard({ candidates, originalQuery: _originalQuery, onConfirm }: Props) {
  const [selected, setSelected] = useState<Set<string>>(
    new Set(candidates.map((c) => c.doc_id))  // all pre-checked
  );
  const [expanded, setExpanded] = useState(true);

  const toggle = (docId: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(docId)) {
        next.delete(docId);
      } else {
        next.add(docId);
      }
      return next;
    });
  };

  const handleConfirm = () => {
    const confirmed = [...selected];
    if (confirmed.length === 0) return;
    onConfirm(confirmed);
  };

  const relevancePct = (score: number) => Math.round(score * 100);

  return (
    <div className="mt-3 border border-border rounded-xl overflow-hidden bg-background">
      {/* Header */}
      <button
        className="w-full flex items-center justify-between px-4 py-3 bg-muted/40 hover:bg-muted/60 transition-colors text-left"
        onClick={() => setExpanded((v) => !v)}
      >
        <div className="flex items-center gap-2">
          <Search className="w-4 h-4 text-blue-500 shrink-0" />
          <span className="text-sm font-medium text-foreground">
            Found {candidates.length} relevant document{candidates.length !== 1 ? 's' : ''} — confirm which to search
          </span>
        </div>
        {expanded ? (
          <ChevronUp className="w-4 h-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="w-4 h-4 text-muted-foreground" />
        )}
      </button>

      {expanded && (
        <>
          {/* Document list */}
          <ul className="divide-y divide-border max-h-72 overflow-y-auto">
            {candidates.map((doc) => (
              <li
                key={doc.doc_id}
                className="flex items-start gap-3 px-4 py-3 hover:bg-muted/20 cursor-pointer transition-colors"
                onClick={() => toggle(doc.doc_id)}
              >
                {/* Checkbox */}
                <div
                  role="checkbox"
                  aria-checked={selected.has(doc.doc_id)}
                  aria-label={`Select ${doc.title}`}
                  className={`mt-0.5 w-4 h-4 rounded border shrink-0 flex items-center justify-center transition-colors ${
                    selected.has(doc.doc_id)
                      ? 'bg-blue-500 border-blue-500'
                      : 'border-border bg-background'
                  }`}
                >
                  {selected.has(doc.doc_id) && (
                    <svg className="w-2.5 h-2.5 text-white" fill="none" viewBox="0 0 12 12">
                      <path d="M2 6l3 3 5-5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  )}
                </div>

                {/* Doc info */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <FileText className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    <span className="text-sm font-medium text-foreground truncate">{doc.title}</span>
                    {doc.department && (
                      <span className="text-xs px-1.5 py-0.5 rounded bg-muted text-muted-foreground shrink-0">
                        {doc.department}
                      </span>
                    )}
                  </div>
                  {/* Relevance bar */}
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="flex-1 h-1 rounded-full bg-muted overflow-hidden">
                      <div
                        className="h-full rounded-full bg-blue-500 transition-all"
                        style={{ width: `${relevancePct(doc.relevance_score)}%` }}
                      />
                    </div>
                    <span className="text-xs text-muted-foreground shrink-0 tabular-nums">
                      {relevancePct(doc.relevance_score)}%
                    </span>
                  </div>
                </div>
              </li>
            ))}
          </ul>

          {/* Footer */}
          <div className="px-4 py-3 flex items-center justify-between gap-3 border-t border-border bg-muted/20">
            <span className="text-xs text-muted-foreground">
              {selected.size} of {candidates.length} selected
            </span>
            <div className="flex items-center gap-2">
              <button
                className="text-xs px-3 py-1.5 rounded-lg border border-border text-muted-foreground hover:bg-muted transition-colors"
                onClick={() =>
                  setSelected(
                    selected.size === candidates.length
                      ? new Set()
                      : new Set(candidates.map((c) => c.doc_id))
                  )
                }
              >
                {selected.size === candidates.length ? 'Deselect all' : 'Select all'}
              </button>
              <button
                disabled={selected.size === 0}
                className="text-xs px-4 py-1.5 rounded-lg bg-blue-500 text-white font-medium hover:bg-blue-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                onClick={handleConfirm}
              >
                Search selected ({selected.size})
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
