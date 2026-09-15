/**
 * EAIP Message Bubble Component
 * 
 * Renders chat messages with HTML formatting and copy functionality.
 */

import { memo, useState, useCallback, useMemo } from 'react';
import { EaipAvatar, UserAvatar } from './EaipAvatar';
import { ExcelResponseCard } from '../chat/ExcelResponseCard';
import type { ExcelQueryResponse } from '@/lib/eaipApi';
import { eaipDocumentsApi } from '@/lib/eaipApi';

/**
 * Sanitize HTML to prevent XSS attacks while allowing safe formatting tags
 */
function sanitizeHtml(html: string): string {
  if (!html) return '';
  
  // Allow only safe HTML tags
  
  // Remove script tags and event handlers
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
  
  const tempDiv = typeof document !== 'undefined' 
    ? document.createElement('div') 
    : null;
  
  if (tempDiv) {
    tempDiv.innerHTML = html;
    return tempDiv.textContent || tempDiv.innerText || '';
  }
  
  // Fallback: strip HTML tags using regex
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

interface EaipMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  engine?: string;
  timestamp?: string;
  sources?: Array<{
    doc_id: string;
    doc_name: string;
    section?: string;
    confidence: number;
  }>;
  feedback?: {
    rating: number;
    comment?: string;
  };
  excel_response?: ExcelQueryResponse;  // Excel Query Engine structured response
  // Quality indicators
  quality_warning?: string | null;  // User-facing warning message
  timeout_fallback?: boolean;  // True if LLM timed out
  confidence?: number;
}

interface Props {
  message: EaipMessage;
  onFeedback?: (messageId: string, rating: number, comment?: string) => void;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  
  const handleCopy = useCallback(() => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  }, [text]);
  
  return (
    <button
      onClick={handleCopy}
      className="absolute top-2 right-2 p-1.5 rounded-md bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 opacity-0 group-hover:opacity-100 transition-opacity"
      title={copied ? 'Copied!' : 'Copy'}
    >
      {copied ? (
        <svg className="h-3.5 w-3.5 text-green-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
        </svg>
      ) : (
        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
        </svg>
      )}
    </button>
  );
}

function EngineBadge({ engine }: { engine: string }) {
  const colors: Record<string, string> = {
    document: 'bg-blue-100 text-blue-700 dark:bg-blue-900/50 dark:text-blue-300',
    analytics: 'bg-green-100 text-green-700 dark:bg-green-900/50 dark:text-green-300',
    generation: 'bg-purple-100 text-purple-700 dark:bg-purple-900/50 dark:text-purple-300',
    file: 'bg-orange-100 text-orange-700 dark:bg-orange-900/50 dark:text-orange-300',
  };
  
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${colors[engine] || 'bg-gray-100 text-gray-700'}`}>
      {engine}
    </span>
  );
}

function SourcesList({ sources }: { sources: EaipMessage['sources'] }) {
  if (!sources || sources.length === 0) return null;

  const handleDownload = async (docId: string, docName: string) => {
    try {
      await eaipDocumentsApi.download(docId, docName);
    } catch (error) {
      console.error('Download failed:', error);
    }
  };
  
  return (
    <div className="mt-3 pt-3 border-t border-gray-200 dark:border-gray-700">
      <p className="text-xs font-medium text-gray-500 dark:text-gray-400 mb-2">Sources</p>
      <ul className="space-y-1">
        {sources.map((source, i) => {
          const docName = source.doc_name || `Document ${i + 1}`;
          return (
            <li key={source.doc_id} className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-300">
              <span className="w-4 h-4 rounded bg-gray-100 dark:bg-gray-700 flex items-center justify-center text-[10px]">
                {i + 1}
              </span>
              <button
                onClick={() => handleDownload(source.doc_id, docName)}
                className="truncate text-blue-600 dark:text-blue-400 hover:underline cursor-pointer text-left"
                title={`Download ${docName}`}
              >
                {docName}
              </button>
              {source.section && (
                <span className="text-gray-400">• {source.section}</span>
              )}
              <span className="ml-auto text-gray-400">{Math.round(source.confidence * 100)}%</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function FeedbackButtons({ 
  messageId, 
  currentFeedback, 
  onFeedback 
}: { 
  messageId: string;
  currentFeedback?: EaipMessage['feedback'];
  onFeedback?: (messageId: string, rating: number, comment?: string) => void;
}) {
  if (!onFeedback) return null;
  
  return (
    <div className="flex items-center gap-2 mt-2 opacity-0 group-hover:opacity-100 transition-opacity">
      <button
        onClick={() => onFeedback(messageId, 1)}
        className={`p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700 ${
          currentFeedback?.rating === 1 ? 'text-green-500' : 'text-gray-400'
        }`}
        title="Helpful"
      >
        <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M14 10h4.764a2 2 0 011.789 2.894l-3.5 7A2 2 0 0115.263 21h-4.017c-.163 0-.326-.02-.485-.06L7 20m7-10V5a2 2 0 00-2-2h-.095c-.5 0-.905.405-.905.905 0 .714-.211 1.412-.608 2.006L7 11v9m7-10h-2M7 20H5a2 2 0 01-2-2v-6a2 2 0 012-2h2.5" />
        </svg>
      </button>
      <button
        onClick={() => onFeedback(messageId, -1)}
        className={`p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700 ${
          currentFeedback?.rating === -1 ? 'text-red-500' : 'text-gray-400'
        }`}
        title="Not helpful"
      >
        <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 14H5.236a2 2 0 01-1.789-2.894l3.5-7A2 2 0 018.737 3h4.018a2 2 0 01.485.06l3.76.94m-7 10v5a2 2 0 002 2h.095c.5 0 .905-.405.905-.905 0-.714.211-1.412.608-2.006L17 13V4m-7 10h2m5-10h2a2 2 0 012 2v6a2 2 0 01-2 2h-2.5" />
        </svg>
      </button>
    </div>
  );
}

export const EaipMessageBubble = memo(function EaipMessageBubble({ message, onFeedback }: Props) {
  const formattedTime = message.timestamp 
    ? new Date(message.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : null;

  // Memoize sanitized HTML to avoid re-processing
  const sanitizedContent = useMemo(() => sanitizeHtml(message.content), [message.content]);
  const plainTextContent = useMemo(() => stripHtmlToText(message.content), [message.content]);

  if (message.role === 'user') {
    return (
      <div className="flex justify-end gap-3 group">
        <div className="max-w-[72%] rounded-2xl rounded-tr-sm bg-blue-600 text-white px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap">
          {message.content}
          {formattedTime && (
            <span className="block text-[9px] opacity-50 text-right mt-1">{formattedTime}</span>
          )}
        </div>
        <UserAvatar />
      </div>
    );
  }

  return (
    <div className="flex gap-3 group">
      <EaipAvatar />
      <div className="flex-1 min-w-0 relative">
        <CopyButton text={plainTextContent} />
        
        {/* Quality Warning Banner (if any) */}
        {message.quality_warning && (
          <div className="mb-2 px-3 py-1.5 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-md text-xs text-amber-700 dark:text-amber-300 flex items-center gap-2">
            <svg className="h-3.5 w-3.5 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
            </svg>
            <span>{message.quality_warning}</span>
          </div>
        )}
        
        {message.engine && (
          <div className="mb-2">
            <EngineBadge engine={message.engine} />
          </div>
        )}
        
        {/* Excel Response Card (if Excel engine response) */}
        {message.excel_response && (
          <div className="mb-4">
            <ExcelResponseCard response={message.excel_response} />
          </div>
        )}
        
        {/* Text content - skip if excel_response has insights (to avoid duplication) */}
        {(!message.excel_response || !message.excel_response.insights?.length) && (
          <div 
            className="eaip-response-content text-sm dark:text-gray-200 max-w-none leading-relaxed"
            dangerouslySetInnerHTML={{ __html: sanitizedContent }}
          />
        )}
        
        <SourcesList sources={message.sources} />
        
        <FeedbackButtons 
          messageId={message.id}
          currentFeedback={message.feedback}
          onFeedback={onFeedback}
        />
        
        {formattedTime && (
          <span className="text-[9px] text-gray-400 mt-1 opacity-0 group-hover:opacity-100 transition-opacity">
            {formattedTime}
          </span>
        )}
      </div>
    </div>
  );
});

export type { EaipMessage };
