import React, { useState, useRef, useEffect } from 'react';
import { Send, Loader2, Brain, Paperclip, Trash2, X, Hash } from 'lucide-react';
import { chatAPI, assetsAPI, API_ORIGIN } from '../services/api';
import { conversationStorage } from '../services/conversationStorage';
import TraceModal from './TraceModal';
import LangSmithTraceModal from './LangSmithTraceModal';
import type { Conversation, Agent, ChatTraceStep } from '../types';

interface ChatInterfaceProps {
  conversation: Conversation | undefined;
  agent: Agent | null;
  onMessageUpdate: (conversation: Conversation) => void;
}

const ChatInterface: React.FC<ChatInterfaceProps> = ({
  conversation,
  agent,
  onMessageUpdate,
}) => {
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [openTrace, setOpenTrace] = useState<ChatTraceStep[] | null>(null);
  const [langSmithOpen, setLangSmithOpen] = useState<{ agentId: number; messageId: string } | null>(null);
  const [pendingImage, setPendingImage] = useState<{ imageId: string; url: string; name: string } | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const chatContainerRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const sendGuardRef = useRef(false);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [conversation?.messages]);

  const sanitizeAssistantContent = (content: string): string => {
    let cleaned = String(content || '')
      .replace(/^\s*\[TOOL_CALL:[^\]]+\](?:\s*\|\s*\{[^}]*\})?\s*$/gim, '')
      .replace(/\[TOOL RESULT\]/g, '')
      .replace(/^Based on the above instructions, answer the user's questions below\.?\s*$/gim, '')
      .replace(/^.*(?:I['’]m fetching the latest context|I['’]m retrieving the latest information|One moment please|Please wait a moment).*$\n?/gim, '')
      .replace(/^\s*\*\*(?:Action|Purpose|Response)\*\*:\s*.*$\n?/gim, '')
      .replace(/^.*(?:Invoking the "Google Trends" tool|Let me fetch the current trending topics).*$\n?/gim, '')
      .replace(/^\s*\|\s*\{[^}]+\}\s*\|\s*Why is it trending\??\s*$/gim, '')
      .trim();
    if (/"tool"\s*:/.test(cleaned) && /"result"\s*:/.test(cleaned) && cleaned.trim().startsWith('[')) {
      cleaned = '';
    }
    return cleaned || 'No response generated';
  };

  const toAbsoluteImageUrl = (url: string): string => {
    if (!url) return '';
    if (/^https?:\/\//i.test(url)) return url;
    if (/^data:image\//i.test(url)) return url;
    if (/^blob:/i.test(url)) return url;
    return `${API_ORIGIN}${url.startsWith('/') ? '' : '/'}${url}`;
  };

  const extractMessageImages = (content: string): { text: string; imageUrls: string[] } => {
    const raw = String(content || '');
    const urls: string[] = [];
    const imageUrlPattern = /\[IMAGE_URL:([^\]]+)\]/g;
    const markdownImagePattern = /!\[[^\]]*\]\(([^)]+)\)/g;
    let match: RegExpExecArray | null = null;
    while ((match = imageUrlPattern.exec(raw)) !== null) {
      const value = (match[1] || '').trim();
      if (value) urls.push(toAbsoluteImageUrl(value));
    }
    while ((match = markdownImagePattern.exec(raw)) !== null) {
      const value = (match[1] || '').trim();
      if (value && !value.includes('image_data_from_tool')) {
        urls.push(toAbsoluteImageUrl(value));
      }
    }
    const uniqueUrls = Array.from(new Set(urls));
    const cleaned = raw
      .replace(/\[IMAGE_URL:[^\]]+\]/g, '')
      .replace(/\[IMAGE_ID:[^\]]+\]/g, '')
      .replace(/!\[[^\]]*\]\(([^)]+)\)/g, '')
      .replace(/data:image\/[^\s)]+/g, '')
      .trim();
    return { text: cleaned, imageUrls: uniqueUrls };
  };

  const handlePickImage = () => {
    if (!isLoading && !isUploading) {
      fileInputRef.current?.click();
    }
  };

  const handleFileSelected = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setIsUploading(true);
    try {
      const uploaded = await assetsAPI.uploadImage(file);
      setPendingImage({
        imageId: uploaded.image_id,
        url: toAbsoluteImageUrl(uploaded.url),
        name: file.name,
      });
    } catch (error) {
      console.error('Image upload failed:', error);
    } finally {
      setIsUploading(false);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (sendGuardRef.current || isLoading || isUploading || !agent) return;
    if (!input.trim() && !pendingImage) return;

    sendGuardRef.current = true;
    setIsLoading(true);

    // Ensure we have a conversation (create one if none exists)
    let currentConv = conversation;
    if (!currentConv) {
      const newConv = await conversationStorage.create(agent.id, agent.name);
      onMessageUpdate(newConv);
      currentConv = newConv;
    }

    const userMessage = {
      role: 'user' as const,
      content: [
        input.trim(),
        pendingImage ? `[IMAGE_ID:${pendingImage.imageId}]` : '',
        pendingImage ? `[IMAGE_URL:${pendingImage.url}]` : '',
      ]
        .filter(Boolean)
        .join('\n'),
    };

    // Add user message to Supabase and update local state
    const updatedConversation = await conversationStorage.addMessage(currentConv.id, userMessage);
    if (!updatedConversation) {
      sendGuardRef.current = false;
      setIsLoading(false);
      return;
    }

    onMessageUpdate(updatedConversation);
    setInput('');
    setPendingImage(null);

    try {
      const apiMessages = updatedConversation.messages
        .filter((msg) => msg.role === 'user' || msg.role === 'assistant')
        .map((msg) => ({
          role: msg.role as 'user' | 'assistant',
          content: String(msg.content || ''),
        }));

      const idempotency_key =
        typeof crypto !== 'undefined' && 'randomUUID' in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

      const result = await chatAPI.chat(agent.id, apiMessages, {
        include_trace: true,
        idempotency_key,
      });

      if (result.response) {
        const assistantMessage = {
          role: 'assistant' as const,
          content: sanitizeAssistantContent(result.response),
          trace: result.trace && result.trace.length > 0 ? result.trace : undefined,
          langsmith_run_id: result.langsmith_run_id || undefined,
        };
        const finalConversation = await conversationStorage.addMessage(
          updatedConversation.id,
          assistantMessage,
        );
        if (finalConversation) onMessageUpdate(finalConversation);
      }
    } catch (error) {
      console.error('Error sending message:', error);
      const errorMessage = {
        role: 'assistant' as const,
        content: `Error: ${error instanceof Error ? error.message : 'Unknown error'}`,
      };
      const errorConversation = await conversationStorage.addMessage(
        updatedConversation.id,
        errorMessage,
      );
      if (errorConversation) onMessageUpdate(errorConversation);
    } finally {
      sendGuardRef.current = false;
      setIsLoading(false);
    }
  };

  const handleDeleteMessage = async (messageId?: string) => {
    if (!conversation || !messageId) return;
    const updated = await conversationStorage.deleteMessage(conversation.id, messageId);
    if (updated) onMessageUpdate(updated);
  };

  const displayMessages = conversation ? conversation.messages : [];

  return (
    <div className="flex-1 flex flex-col bg-platform-canvas h-screen">
      {/* Chat Header */}
      <div className="border-b border-platform-border bg-platform-canvas px-6 py-4 flex items-center justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold text-platform-ink">
            {agent ? agent.name : 'Chat'}
          </h2>
          {agent && (
            <p className="text-sm text-platform-muted mt-1">{agent.description || 'No description'}</p>
          )}
        </div>
        <div className="flex flex-col items-end gap-1.5 flex-shrink-0 text-[10px] font-mono text-platform-muted">
          {conversation?.id && (
            <span
              className="inline-flex items-center gap-1 max-w-[min(100vw-12rem,22rem)] truncate px-2.5 py-1 rounded-lg border"
              style={{
                backgroundColor: 'var(--highlight-id-chip-bg)',
                borderColor: 'var(--highlight-id-chip-border)',
              }}
              title={`Conversation id — public.conversations.id\n${conversation.id}`}
            >
              <Hash size={10} className="flex-shrink-0 opacity-70" />
              <span className="truncate select-all">{conversation.id}</span>
            </span>
          )}
          {agent?.id != null && (
            <span
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border"
              style={{
                backgroundColor: 'var(--highlight-id-chip-bg)',
                borderColor: 'var(--highlight-id-chip-border)',
              }}
              title={`Agent id — agents.id (${agent.id})`}
            >
              <Hash size={10} className="opacity-70" />
              agent {agent.id}
            </span>
          )}
        </div>
      </div>

      {openTrace && (
        <TraceModal trace={openTrace} onClose={() => setOpenTrace(null)} />
      )}
      {langSmithOpen && (
        <LangSmithTraceModal
          agentId={langSmithOpen.agentId}
          messageId={langSmithOpen.messageId}
          onClose={() => setLangSmithOpen(null)}
        />
      )}

      {/* Messages Container - Above input */}
      <div
        ref={chatContainerRef}
        className="flex-1 overflow-y-auto px-6 py-4 space-y-6"
      >
        {displayMessages.length === 0 ? (
          <div className="flex items-center justify-center h-full">
            <div className="text-center text-platform-muted">
              <p className="text-xl mb-2 text-platform-ink">Start a conversation</p>
              <p className="text-sm">Type a message below to begin</p>
            </div>
          </div>
        ) : (
          displayMessages.map((message) => {
            const parsed = extractMessageImages(message.content);
            const assistantMetaPadding = Boolean(
              message.role === 'assistant' && (message.trace?.length || message.langsmith_run_id),
            );
            return (
              <div
                key={message.id || `msg-${message.timestamp}`}
                className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-3xl rounded-2xl px-4 py-3 relative group border ${
                    message.role === 'user'
                      ? 'bg-platform-accent text-platform-accent-text border-transparent'
                      : 'bg-platform-sidebar text-platform-ink border-platform-border'
                  }`}
                >
                  {message.role === 'assistant' && message.trace && message.trace.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setOpenTrace(message.trace!)}
                      className="absolute top-2 left-2 p-1 rounded text-platform-accent hover:bg-platform-hover transition-colors"
                      title="View inline trace (legacy)"
                      aria-label="View inline trace"
                    >
                      <Brain size={16} />
                    </button>
                  )}
                  {message.id && (
                    <button
                      type="button"
                      onClick={() => handleDeleteMessage(message.id)}
                      className={`absolute top-2 right-2 opacity-0 group-hover:opacity-100 transition-opacity p-1 rounded ${
                        message.role === 'user'
                          ? 'text-platform-accent-text/80 hover:bg-white/15'
                          : 'text-platform-muted hover:bg-platform-hover'
                      }`}
                      title="Delete message"
                      aria-label="Delete message"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                  {parsed.text && (
                    <div
                      className={`whitespace-pre-wrap break-words pr-7 ${
                        assistantMetaPadding ? 'pl-8' : ''
                      }`}
                    >
                      {parsed.text}
                    </div>
                  )}
                  {parsed.imageUrls.length > 0 && (
                    <div
                      className={`${parsed.text ? 'mt-3' : ''} space-y-2 ${
                        assistantMetaPadding && !parsed.text ? 'pl-8' : ''
                      }`}
                    >
                      {parsed.imageUrls.map((url, idx) => (
                        <img
                          key={`${url}-${idx}`}
                          src={url}
                          alt="Generated"
                          className="max-w-full rounded-lg border border-platform-border"
                        />
                      ))}
                    </div>
                  )}
                  {message.role === 'assistant' &&
                    message.langsmith_run_id &&
                    message.id &&
                    agent && (
                      <div className="mt-3 pl-8 pr-7">
                        <button
                          type="button"
                          onClick={() =>
                            setLangSmithOpen({ agentId: agent.id, messageId: message.id! })
                          }
                          className="text-xs font-medium text-platform-accent hover:underline"
                        >
                          View trace (LangSmith)
                        </button>
                      </div>
                    )}
                  {message.id && (
                    <div
                      className={`mt-2 text-[9px] font-mono text-platform-muted text-right select-all break-all ${
                        message.role === 'user' ? 'text-platform-accent-text/70' : ''
                      }`}
                      title="public.messages.id"
                    >
                      {message.id}
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Input Area - Fixed at bottom */}
      <div className="border-t border-platform-border bg-platform-canvas px-6 py-4">
        <form onSubmit={handleSend} className="max-w-4xl mx-auto">
          <div className="flex gap-3">
            <div className="flex-1 relative">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    handleSend(e);
                  }
                }}
                placeholder={
                  !agent 
                    ? "Please select an agent to start chatting"
                    : "Type your message... (Press Enter to send, Shift+Enter for new line)"
                }
                className="w-full bg-platform-canvas text-platform-ink border border-platform-border-input rounded-lg px-4 py-3 pr-12 resize-none focus:outline-none focus:ring-2 focus:ring-platform-accent placeholder:text-platform-placeholder min-h-[52px] max-h-32"
                rows={1}
                disabled={isLoading || !agent}
              />
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              onChange={handleFileSelected}
              className="hidden"
            />
            <button
              type="button"
              onClick={handlePickImage}
              disabled={isLoading || isUploading || !agent}
              className="px-3 py-3 bg-platform-sidebar border border-platform-border hover:bg-platform-hover disabled:bg-platform-sidebar disabled:cursor-not-allowed text-platform-ink rounded-lg transition-colors flex items-center justify-center"
              title="Upload image"
            >
              {isUploading ? <Loader2 size={18} className="animate-spin" /> : <Paperclip size={18} />}
            </button>
            <button
              type="submit"
              disabled={(!input.trim() && !pendingImage) || isLoading || isUploading || !agent}
              className="px-4 py-3 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors flex items-center justify-center min-w-[52px]"
            >
              {isLoading ? (
                <Loader2 size={20} className="animate-spin" />
              ) : (
                <Send size={20} />
              )}
            </button>
          </div>
          {pendingImage && (
            <div className="mt-3 p-2 rounded-lg border border-platform-border bg-platform-sidebar flex items-center gap-3 max-w-md">
              <img src={pendingImage.url} alt={pendingImage.name} className="w-12 h-12 object-cover rounded" />
              <div className="text-sm text-platform-ink flex-1 truncate">{pendingImage.name}</div>
              <button
                type="button"
                onClick={() => setPendingImage(null)}
                className="p-1 text-platform-muted hover:text-platform-ink"
                aria-label="Remove image"
              >
                <X size={16} />
              </button>
            </div>
          )}
        </form>
      </div>
    </div>
  );
};

export default ChatInterface;
