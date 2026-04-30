/**
 * Conversation storage — backed by Supabase via the backend API.
 *
 * This module keeps the SAME public interface as the old localStorage version
 * so no other file needs to change.  All state is now persisted in Supabase
 * PostgreSQL, not the browser.
 *
 * Sync helpers (getAll, getCurrent, setCurrent, clearCurrent) still use
 * sessionStorage only for the "which conversation is active" cursor — that is
 * purely UI state, not data.
 */
import axios from 'axios';
import type { Conversation, ChatMessage, ChatTraceStep } from '../types';

const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1';
const CURRENT_KEY = 'agentic_current_conversation_id';

const http = axios.create({ baseURL: API_BASE });

// ---------------------------------------------------------------------------
// Internal helpers
// ---------------------------------------------------------------------------

function _backendConvToFrontend(raw: Record<string, unknown>): Conversation {
  return {
    id: raw.id as string,
    agentId: raw.agentId as number,
    agentName: raw.agentName as string,
    messages: (raw.messages as Array<Record<string, unknown>>).map((m) => ({
      id: m.id as string,
      role: m.role as 'user' | 'assistant' | 'system',
      content: m.content as string,
      timestamp: m.timestamp as string | undefined,
      trace: Array.isArray(m.trace) ? (m.trace as ChatTraceStep[]) : undefined,
      langsmith_run_id:
        typeof m.langsmith_run_id === 'string' && m.langsmith_run_id ? m.langsmith_run_id : undefined,
    })),
    createdAt: raw.createdAt as string,
    updatedAt: raw.updatedAt as string,
  };
}

// Cache: kept in memory so synchronous reads work after the first async load.
let _cache: Conversation[] = [];
let _cacheLoaded = false;

async function _ensureLoaded(): Promise<void> {
  if (_cacheLoaded) return;
  const { data } = await http.get<Record<string, unknown>[]>('/conversations/');
  _cache = data.map(_backendConvToFrontend);
  _cacheLoaded = true;
}

// ---------------------------------------------------------------------------
// Public API (mirrors the old localStorage shape exactly)
// ---------------------------------------------------------------------------

export const conversationStorage = {
  // -----------------------------------------------------------------------
  // Sync reads — return from in-memory cache (populated by loadAll below)
  // -----------------------------------------------------------------------

  getAll(): Conversation[] {
    return [..._cache].sort(
      (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime(),
    );
  },

  getById(id: string): Conversation | undefined {
    return _cache.find((c) => c.id === id);
  },

  // -----------------------------------------------------------------------
  // Async load — call this on mount instead of getAll() when you need fresh data
  // -----------------------------------------------------------------------

  async loadAll(): Promise<Conversation[]> {
    _cacheLoaded = false;
    await _ensureLoaded();
    return conversationStorage.getAll();
  },

  // -----------------------------------------------------------------------
  // Create
  // -----------------------------------------------------------------------

  async create(agentId: number, agentName: string): Promise<Conversation> {
    const { data } = await http.post<Record<string, unknown>>('/conversations/', {
      agent_id: agentId,
      agent_name: agentName,
    });
    const conv = _backendConvToFrontend(data);
    _cache.unshift(conv);
    return conv;
  },

  // -----------------------------------------------------------------------
  // Save (upsert messages — we batch-add new messages)
  // -----------------------------------------------------------------------

  async save(conversation: Conversation): Promise<Conversation> {
    const existing = conversationStorage.getById(conversation.id);
    const existingMsgIds = new Set((existing?.messages ?? []).map((m) => m.id));

    for (const msg of conversation.messages) {
      if (!msg.id || existingMsgIds.has(msg.id)) continue;
      try {
        const body: Record<string, unknown> = { role: msg.role, content: msg.content };
        if (msg.role === 'assistant' && msg.trace?.length) {
          body.trace = msg.trace;
        }
        const { data } = await http.post(`/conversations/${conversation.id}/messages`, body);
        // Update the message id with the server-assigned UUID
        msg.id = (data as Record<string, unknown>).id as string;
      } catch (err) {
        console.error('Failed to persist message', err);
      }
    }

    // Update local cache
    const idx = _cache.findIndex((c) => c.id === conversation.id);
    const updated: Conversation = { ...conversation, updatedAt: new Date().toISOString() };
    if (idx >= 0) {
      _cache[idx] = updated;
    } else {
      _cache.unshift(updated);
    }
    return updated;
  },

  // -----------------------------------------------------------------------
  // Add message (preferred over save when adding a single message)
  // -----------------------------------------------------------------------

  async addMessage(conversationId: string, message: ChatMessage): Promise<Conversation | null> {
    const conv = conversationStorage.getById(conversationId);
    if (!conv) return null;
    try {
      const body: Record<string, unknown> = { role: message.role, content: message.content };
      if (message.role === 'assistant' && message.trace?.length) {
        body.trace = message.trace;
      }
      if (message.role === 'assistant' && message.langsmith_run_id) {
        body.langsmith_run_id = message.langsmith_run_id;
      }
      const { data } = await http.post<Record<string, unknown>>(
        `/conversations/${conversationId}/messages`,
        body,
      );
      const raw = data as Record<string, unknown>;
      const newMsg: ChatMessage = {
        id: raw.id as string,
        role: message.role,
        content: message.content,
        timestamp: raw.timestamp as string | undefined,
        trace: Array.isArray(raw.trace) ? (raw.trace as ChatTraceStep[]) : message.trace,
        langsmith_run_id:
          typeof raw.langsmith_run_id === 'string' && raw.langsmith_run_id
            ? raw.langsmith_run_id
            : message.langsmith_run_id,
      };
      const updated: Conversation = {
        ...conv,
        messages: [...conv.messages, newMsg],
        updatedAt: new Date().toISOString(),
      };
      const idx = _cache.findIndex((c) => c.id === conversationId);
      if (idx >= 0) _cache[idx] = updated;
      return updated;
    } catch (err) {
      console.error('Failed to add message', err);
      return null;
    }
  },

  // -----------------------------------------------------------------------
  // Delete message
  // -----------------------------------------------------------------------

  async deleteMessage(conversationId: string, messageId: string): Promise<Conversation | null> {
    const conv = conversationStorage.getById(conversationId);
    if (!conv) return null;
    try {
      await http.delete(`/conversations/${conversationId}/messages/${messageId}`);
    } catch (err) {
      console.error('Failed to delete message', err);
    }
    const updated: Conversation = {
      ...conv,
      messages: conv.messages.filter((m) => m.id !== messageId),
      updatedAt: new Date().toISOString(),
    };
    const idx = _cache.findIndex((c) => c.id === conversationId);
    if (idx >= 0) _cache[idx] = updated;
    return updated;
  },

  // -----------------------------------------------------------------------
  // Delete conversation
  // -----------------------------------------------------------------------

  async delete(id: string): Promise<boolean> {
    try {
      await http.delete(`/conversations/${id}`);
    } catch (err) {
      console.error('Failed to delete conversation', err);
      return false;
    }
    _cache = _cache.filter((c) => c.id !== id);
    if (conversationStorage.getCurrent() === id) {
      conversationStorage.clearCurrent();
    }
    return true;
  },

  // -----------------------------------------------------------------------
  // Current conversation cursor (session-only UI state — not persisted to DB)
  // -----------------------------------------------------------------------

  setCurrent(id: string): void {
    sessionStorage.setItem(CURRENT_KEY, id);
  },

  getCurrent(): string | null {
    return sessionStorage.getItem(CURRENT_KEY);
  },

  clearCurrent(): void {
    sessionStorage.removeItem(CURRENT_KEY);
  },
};
