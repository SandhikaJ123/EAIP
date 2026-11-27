/**
 * Demi - EAIP's action agent.
 *
 * Chat with Demi to act in Microsoft 365 (Teams first). Every send is shown
 * as a preview card; nothing is delivered until the user clicks Send.
 */

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import { toast } from 'sonner';
import clsx from 'clsx';
import {
  ChevronLeft,
  Sparkles,
  Send,
  Loader2,
  Plus,
  Trash2,
  Link2,
  Unlink,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  MessageSquare,
  Hash,
  User as UserIcon,
} from 'lucide-react';
import {
  demiApi,
  m365Api,
  type DemiAction,
  type DemiDisplayEntry,
  type DemiSessionSummary,
  type DemiSessionView,
  type M365Status,
} from '@/lib/eaipApi';

const SUGGESTIONS = [
  'Send a Teams message to … saying …',
  'Post in the … channel of the … team: …',
  'Which Teams teams am I in?',
];

const M365_ERRORS: Record<string, string> = {
  access_denied: 'Microsoft 365 connection was cancelled.',
  invalid_state: 'The connection link expired. Please try again.',
  token_exchange_failed: 'Microsoft 365 sign-in failed. Check the app registration and try again.',
};

function ActionCard({
  entry,
  busy,
  onAnswer,
}: {
  entry: Extract<DemiDisplayEntry, { role: 'action' }>;
  busy: boolean;
  onAnswer?: (approve: boolean) => void;
}) {
  const a: DemiAction = entry.action;
  const pending = entry.status === 'pending';
  return (
    <div
      className={clsx(
        'rounded-xl border p-4 max-w-xl',
        pending ? 'border-primary/50 bg-primary/5' : 'border-border bg-card/50',
      )}
    >
      <div className="flex items-center gap-2 text-sm font-medium mb-2">
        {a.type === 'teams_chat' ? (
          <>
            <UserIcon className="w-4 h-4 text-primary" />
            <span>
              Teams message to {a.recipient.name}
              {a.recipient.email && (
                <span className="text-muted-foreground font-normal"> · {a.recipient.email}</span>
              )}
            </span>
          </>
        ) : (
          <>
            <Hash className="w-4 h-4 text-primary" />
            <span>
              Post in {a.team.name} › {a.channel.name}
            </span>
          </>
        )}
      </div>
      {a.type === 'teams_chat' && a.recipient.job_title && (
        <div className="text-xs text-muted-foreground mb-2">
          {a.recipient.job_title}
          {a.recipient.department ? ` · ${a.recipient.department}` : ''}
        </div>
      )}
      <div className="whitespace-pre-wrap text-sm rounded-lg bg-background border border-border p-3">
        {a.message}
      </div>

      {pending && onAnswer ? (
        <div className="flex items-center gap-2 mt-3">
          <button
            disabled={busy}
            onClick={() => onAnswer(true)}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-primary text-primary-foreground text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            Send
          </button>
          <button
            disabled={busy}
            onClick={() => onAnswer(false)}
            className="px-4 py-2 rounded-lg border border-border text-sm hover:bg-muted disabled:opacity-50"
          >
            Cancel
          </button>
          <span className="text-xs text-muted-foreground ml-1">Sent as you, from your Teams account</span>
        </div>
      ) : (
        <div
          className={clsx(
            'flex items-center gap-1.5 mt-3 text-xs',
            entry.status === 'sent' && 'text-green-500',
            entry.status === 'cancelled' && 'text-muted-foreground',
            entry.status === 'failed' && 'text-red-400',
          )}
        >
          {entry.status === 'sent' && <CheckCircle2 className="w-4 h-4" />}
          {entry.status === 'cancelled' && <XCircle className="w-4 h-4" />}
          {entry.status === 'failed' && <AlertTriangle className="w-4 h-4" />}
          <span>{entry.detail || entry.status}</span>
        </div>
      )}
    </div>
  );
}

export function Demi() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [m365, setM365] = useState<M365Status | null>(null);
  const [sessions, setSessions] = useState<DemiSessionSummary[]>([]);
  const [session, setSession] = useState<DemiSessionView | null>(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  const loadStatus = useCallback(async () => {
    try {
      setM365(await m365Api.status());
    } catch {
      setM365({ connected: false });
    }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      setSessions(await demiApi.listSessions());
    } catch {
      /* sidebar is optional */
    }
  }, []);

  useEffect(() => {
    loadStatus();
    loadSessions();
  }, [loadStatus, loadSessions]);

  // Result of the Microsoft 365 connect redirect
  useEffect(() => {
    const ok = params.get('m365');
    const err = params.get('m365_error');
    if (ok === 'connected') toast.success('Microsoft 365 connected');
    if (err) toast.error(M365_ERRORS[err] || `Microsoft 365 connection failed (${err})`);
    if (ok || err) {
      params.delete('m365');
      params.delete('m365_error');
      setParams(params, { replace: true });
      loadStatus();
    }
  }, [params, setParams, loadStatus]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [session?.display.length, busy]);

  const connect = async () => {
    try {
      const { auth_url } = await m365Api.connect();
      window.location.href = auth_url;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not start Microsoft 365 connection');
    }
  };

  const disconnect = async () => {
    if (!window.confirm('Disconnect Microsoft 365? Demi will no longer be able to act in Teams for you.')) return;
    try {
      await m365Api.disconnect();
      toast.success('Microsoft 365 disconnected');
      loadStatus();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Disconnect failed');
    }
  };

  const openSession = async (id: string) => {
    try {
      setSession(await demiApi.getSession(id));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not open chat');
    }
  };

  const deleteSession = async (id: string) => {
    try {
      await demiApi.deleteSession(id);
      if (session?.id === id) setSession(null);
      loadSessions();
    } catch {
      toast.error('Could not delete chat');
    }
  };

  const send = async (e?: FormEvent) => {
    e?.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setBusy(true);
    setInput('');
    try {
      const s = session ?? (await demiApi.createSession());
      // Show the user's message immediately
      setSession({ ...s, display: [...s.display, { role: 'user', text }] });
      const updated = await demiApi.sendMessage(s.id, text);
      setSession(updated);
      loadSessions();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Demi could not answer');
      setInput(text);
      if (session) openSession(session.id);
    } finally {
      setBusy(false);
    }
  };

  const answer = async (approve: boolean) => {
    if (!session || busy) return;
    setBusy(true);
    try {
      setSession(await demiApi.confirm(session.id, approve));
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not complete the action');
      openSession(session.id);
    } finally {
      setBusy(false);
    }
  };

  const display = session?.display ?? [];

  return (
    <div className="h-screen flex flex-col bg-background text-foreground">
      {/* Header */}
      <header className="h-16 shrink-0 border-b border-border flex items-center px-4 sm:px-6 gap-3">
        <button onClick={() => navigate('/chat')} className="p-2 rounded-lg hover:bg-muted" title="Back to chat">
          <ChevronLeft className="w-5 h-5" />
        </button>
        <Sparkles className="w-6 h-6 text-primary" />
        <h1 className="text-xl font-semibold">Demi</h1>
        <span className="hidden sm:inline text-sm text-muted-foreground">Your assistant for Microsoft 365</span>

        <div className="ml-auto flex items-center gap-2">
          {m365 === null ? null : m365.connected ? (
            <>
              <span className="hidden md:flex items-center gap-1.5 text-xs text-muted-foreground">
                <span className="w-2 h-2 rounded-full bg-green-500" />
                Microsoft 365: {m365.email}
              </span>
              <button
                onClick={disconnect}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border text-xs hover:bg-muted"
              >
                <Unlink className="w-3.5 h-3.5" />
                Disconnect
              </button>
            </>
          ) : (
            <button
              onClick={connect}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary text-primary-foreground text-sm font-medium hover:opacity-90"
            >
              <Link2 className="w-4 h-4" />
              Connect Microsoft 365
            </button>
          )}
        </div>
      </header>

      <div className="flex-1 flex min-h-0">
        {/* Sessions */}
        <aside className="hidden md:flex w-64 shrink-0 border-r border-border flex-col">
          <div className="p-3">
            <button
              onClick={() => setSession(null)}
              className="w-full flex items-center gap-2 px-3 py-2 rounded-lg border border-border text-sm hover:bg-muted"
            >
              <Plus className="w-4 h-4" />
              New chat
            </button>
          </div>
          <div className="flex-1 overflow-auto px-2 pb-3 space-y-0.5">
            {sessions.length === 0 && <p className="px-3 py-2 text-xs text-muted-foreground">No chats yet</p>}
            {sessions.map((s) => (
              <div
                key={s.id}
                className={clsx(
                  'group flex items-center gap-2 px-3 py-2 rounded-lg text-sm cursor-pointer',
                  session?.id === s.id ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/50',
                )}
                onClick={() => openSession(s.id)}
              >
                <MessageSquare className="w-4 h-4 shrink-0" />
                <span className="truncate flex-1">{s.title}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    deleteSession(s.id);
                  }}
                  className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-background text-red-400"
                  title="Delete chat"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        </aside>

        {/* Conversation */}
        <main className="flex-1 flex flex-col min-w-0">
          <div className="flex-1 overflow-auto">
            <div className="max-w-3xl mx-auto px-4 py-6 space-y-4">
              {m365 && !m365.connected && (
                <div className="rounded-xl border border-amber-500/40 bg-amber-500/5 p-4 text-sm">
                  <p className="font-medium mb-1">Connect Microsoft 365 to let Demi act in Teams</p>
                  <p className="text-muted-foreground">
                    Demi sends messages as you, using your own Teams account. You approve every message before it
                    goes out.
                  </p>
                </div>
              )}

              {display.length === 0 && (
                <div className="text-center pt-10">
                  <Sparkles className="w-10 h-10 text-primary mx-auto mb-3" />
                  <h2 className="text-lg font-semibold mb-1">Hi, I'm Demi</h2>
                  <p className="text-sm text-muted-foreground mb-6">
                    Tell me who to message on Teams and what to say. I'll show you the message before sending.
                  </p>
                  <div className="flex flex-wrap justify-center gap-2">
                    {SUGGESTIONS.map((s) => (
                      <button
                        key={s}
                        onClick={() => setInput(s.replace(/…/g, '').replace(/\s+/g, ' ').trim() + ' ')}
                        className="px-3 py-1.5 rounded-full border border-border text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {display.map((entry, i) =>
                entry.role === 'action' ? (
                  <div key={i} className="flex">
                    <ActionCard
                      entry={entry}
                      busy={busy}
                      onAnswer={entry.status === 'pending' && session?.pending_action ? answer : undefined}
                    />
                  </div>
                ) : entry.role === 'user' ? (
                  <div key={i} className="flex justify-end">
                    <div className="max-w-[80%] rounded-2xl rounded-br-md bg-primary text-primary-foreground px-4 py-2 text-sm whitespace-pre-wrap">
                      {entry.text}
                    </div>
                  </div>
                ) : (
                  <div key={i} className="flex gap-2">
                    <Sparkles className="w-5 h-5 text-primary shrink-0 mt-1" />
                    <div className="max-w-[85%] text-sm prose prose-sm dark:prose-invert">
                      <ReactMarkdown>{entry.text}</ReactMarkdown>
                    </div>
                  </div>
                ),
              )}

              {busy && (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Demi is working…
                </div>
              )}
              <div ref={bottomRef} />
            </div>
          </div>

          <form onSubmit={send} className="shrink-0 border-t border-border p-3 sm:p-4">
            <div className="max-w-3xl mx-auto flex items-end gap-2">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    send();
                  }
                }}
                rows={1}
                placeholder={
                  session?.pending_action
                    ? 'Click Send or Cancel above, or type to change the request…'
                    : 'Ask Demi to message someone on Teams…'
                }
                className="flex-1 resize-none rounded-xl border border-border bg-card px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 max-h-40"
              />
              <button
                type="submit"
                disabled={busy || !input.trim()}
                className="p-3 rounded-xl bg-primary text-primary-foreground disabled:opacity-50"
                title="Send to Demi"
              >
                {busy ? <Loader2 className="w-5 h-5 animate-spin" /> : <Send className="w-5 h-5" />}
              </button>
            </div>
          </form>
        </main>
      </div>
    </div>
  );
}
