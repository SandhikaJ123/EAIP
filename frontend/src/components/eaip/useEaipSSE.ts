/**
 * EAIP SSE Hook
 * 
 * Server-Sent Events hook for streaming chat responses.
 * Features:
 * - Auto-reconnect with exponential backoff
 * - Event deduplication
 * - Last-Event-ID resume support
 */

import { useCallback, useRef } from 'react';

export type EaipSSEStatus = 'disconnected' | 'connected' | 'reconnecting' | 'streaming';

type EventHandler = (data: Record<string, unknown>) => void;
type Handlers = Record<string, EventHandler>;

interface SSEConfig {
  initialRetryMs?: number;
  maxRetryMs?: number;
  backoffFactor?: number;
  dedupeCapacity?: number;
}

const DEFAULTS: Required<SSEConfig> = {
  initialRetryMs: 1000,
  maxRetryMs: 30000,
  backoffFactor: 2,
  dedupeCapacity: 500,
};

export function useEaipSSE(config?: SSEConfig) {
  const opts = { ...DEFAULTS, ...config };
  const sourceRef = useRef<EventSource | null>(null);
  const handlersRef = useRef<Handlers>({});
  const urlRef = useRef<string>('');
  const closedRef = useRef(true);
  const retryCountRef = useRef(0);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastEventIdRef = useRef<string | null>(null);
  const statusRef = useRef<EaipSSEStatus>('disconnected');
  const onStatusChangeRef = useRef<((s: EaipSSEStatus) => void) | null>(null);

  // LRU dedup set
  const seenIdsRef = useRef<Set<string>>(new Set());
  const seenOrderRef = useRef<string[]>([]);

  const trackEventId = useCallback(
    (eventId: string): boolean => {
      if (!eventId) return false;
      const seen = seenIdsRef.current;
      const order = seenOrderRef.current;
      if (seen.has(eventId)) return true; // duplicate
      seen.add(eventId);
      order.push(eventId);
      if (order.length > opts.dedupeCapacity) {
        const oldest = order.shift()!;
        seen.delete(oldest);
      }
      return false;
    },
    [opts.dedupeCapacity]
  );

  const setStatus = useCallback((s: EaipSSEStatus) => {
    statusRef.current = s;
    onStatusChangeRef.current?.(s);
  }, []);

  const buildUrl = useCallback((baseUrl: string) => {
    const sep = baseUrl.includes('?') ? '&' : '?';
    if (lastEventIdRef.current) {
      return `${baseUrl}${sep}Last-Event-ID=${encodeURIComponent(lastEventIdRef.current)}`;
    }
    return baseUrl;
  }, []);

  const doConnect = useCallback(() => {
    if (closedRef.current) return;

    const url = buildUrl(urlRef.current);
    const source = new EventSource(url);
    sourceRef.current = source;

    source.onopen = () => {
      retryCountRef.current = 0;
      setStatus('connected');
    };

    // EAIP-specific event types
    const knownTypes = [
      'text_delta',      // Streaming text chunk
      'intent',          // Classified intent
      'engine',          // Selected engine
      'sources',         // Retrieved sources
      'chart_data',      // Chart/visualization data
      'file_ready',      // Generated file ready for download
      'error',           // Error message
      'done',            // Stream complete
      'heartbeat',       // Keep-alive
    ];

    const handleRaw = (eventType: string, raw: MessageEvent) => {
      if (raw.lastEventId) {
        lastEventIdRef.current = raw.lastEventId;
      }
      if (raw.lastEventId && trackEventId(raw.lastEventId)) return;

      let parsed: Record<string, unknown>;
      try {
        parsed = JSON.parse(raw.data);
      } catch {
        parsed = { raw: raw.data };
      }

      // Update status for streaming
      if (eventType === 'text_delta') {
        setStatus('streaming');
      } else if (eventType === 'done') {
        setStatus('connected');
      }

      const handler = handlersRef.current[eventType] ?? handlersRef.current['message'];
      handler?.(parsed);
    };

    for (const eventType of knownTypes) {
      source.addEventListener(eventType, (e) => handleRaw(eventType, e as MessageEvent));
    }

    source.onerror = () => {
      if (closedRef.current) return;
      source.close();
      sourceRef.current = null;
      scheduleReconnect();
    };
  }, [buildUrl, trackEventId, setStatus]);

  const scheduleReconnect = useCallback(() => {
    if (closedRef.current) return;
    retryCountRef.current += 1;
    const delay = Math.min(
      opts.initialRetryMs * Math.pow(opts.backoffFactor, retryCountRef.current - 1),
      opts.maxRetryMs
    );
    setStatus('reconnecting');
    handlersRef.current['reconnect']?.({ attempt: retryCountRef.current, delayMs: delay });

    retryTimerRef.current = setTimeout(() => {
      retryTimerRef.current = null;
      doConnect();
    }, delay);
  }, [opts.initialRetryMs, opts.backoffFactor, opts.maxRetryMs, setStatus, doConnect]);

  const connect = useCallback(
    (url: string, handlers: Handlers, onStatusChange?: (s: EaipSSEStatus) => void) => {
      // Close existing connection
      closedRef.current = true;
      sourceRef.current?.close();
      if (retryTimerRef.current) {
        clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }

      // Reset state
      urlRef.current = url;
      handlersRef.current = handlers;
      onStatusChangeRef.current = onStatusChange || null;
      closedRef.current = false;
      retryCountRef.current = 0;
      lastEventIdRef.current = null;
      seenIdsRef.current.clear();
      seenOrderRef.current.length = 0;

      doConnect();
    },
    [doConnect]
  );

  const disconnect = useCallback(() => {
    closedRef.current = true;
    sourceRef.current?.close();
    sourceRef.current = null;
    if (retryTimerRef.current) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
    setStatus('disconnected');
  }, [setStatus]);

  const getStatus = useCallback(() => statusRef.current, []);

  return {
    connect,
    disconnect,
    getStatus,
  };
}

// Helper to create an SSE URL for a conversation
export function createEaipStreamUrl(conversationId: string, messageId: string): string {
  return `/api/eaip/conversations/${conversationId}/messages/${messageId}/stream`;
}
