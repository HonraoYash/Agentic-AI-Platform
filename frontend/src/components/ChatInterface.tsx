import React, { useState, useRef, useEffect } from 'react';
import { Send, Loader2, Brain, Paperclip, Trash2, X } from 'lucide-react';
import { chatAPI, assetsAPI, API_ORIGIN } from '../services/api';
import { conversationStorage } from '../services/conversationStorage';
import TraceModal from './TraceModal';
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
  const [lastTrace, setLastTrace] = useState<ChatTraceStep[] | null>(null);
  const [showTraceModal, setShowTraceModal] = useState(false);
  const [pendingImage, setPendingImage] = useState<{ imageId: string; url: string; name: string } | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const chatContainerRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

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
    if ((!input.trim() && !pendingImage) || isLoading || isUploading || !agent) return;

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
    if (!updatedConversation) return;

    onMessageUpdate(updatedConversation);
    setInput('');
    setPendingImage(null);
    setIsLoading(true);

    try {
      const apiMessages = updatedConversation.messages
        .filter((msg) => msg.role === 'user' || msg.role === 'assistant')
        .map((msg) => ({
          role: msg.role as 'user' | 'assistant',
          content: String(msg.content || ''),
        }));

      const result = await chatAPI.chat(agent.id, apiMessages, { include_trace: true });

      if (result.response) {
        const assistantMessage = {
          role: 'assistant' as const,
          content: sanitizeAssistantContent(result.response),
        };
        const finalConversation = await conversationStorage.addMessage(
          updatedConversation.id,
          assistantMessage,
        );
        if (finalConversation) onMessageUpdate(finalConversation);
      }
      if (result.trace && result.trace.length > 0) {
        setLastTrace(result.trace);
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
    <div className="flex-1 flex flex-col bg-gray-900 h-screen">
      {/* Chat Header */}
      <div className="border-b border-gray-800 bg-gray-900 px-6 py-4 flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-white">
            {agent ? agent.name : 'Chat'}
          </h2>
          {agent && (
            <p className="text-sm text-gray-400 mt-1">{agent.description || 'No description'}</p>
          )}
        </div>
        {lastTrace && lastTrace.length > 0 && (
          <button
            onClick={() => setShowTraceModal(true)}
            className="flex items-center gap-2 px-3 py-2 text-sm bg-gray-800 hover:bg-gray-700 text-gray-300 rounded-lg transition-colors"
            title="View agent thinking & traces"
          >
            <Brain size={18} />
            View traces
          </button>
        )}
      </div>

      {showTraceModal && lastTrace && (
        <TraceModal trace={lastTrace} onClose={() => setShowTraceModal(false)} />
      )}

      {/* Messages Container - Above input */}
      <div
        ref={chatContainerRef}
        className="flex-1 overflow-y-auto px-6 py-4 space-y-6"
      >
        {displayMessages.length === 0 ? (
          <div className="flex items-center justify-center h-full">
            <div className="text-center text-gray-500">
              <p className="text-xl mb-2">Start a conversation</p>
              <p className="text-sm">Type a message below to begin</p>
            </div>
          </div>
        ) : (
          displayMessages.map((message) => {
            const parsed = extractMessageImages(message.content);
            return (
              <div
                key={message.id || `msg-${message.timestamp}`}
                className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-3xl rounded-2xl px-4 py-3 relative group ${
                    message.role === 'user'
                      ? 'bg-primary-600 text-white'
                      : 'bg-gray-800 text-gray-100'
                  }`}
                >
                  {message.id && (
                    <button
                      type="button"
                      onClick={() => handleDeleteMessage(message.id)}
                      className={`absolute top-2 right-2 opacity-0 group-hover:opacity-100 transition-opacity p-1 rounded ${
                        message.role === 'user'
                          ? 'text-blue-100 hover:bg-blue-500/40'
                          : 'text-gray-400 hover:bg-gray-700'
                      }`}
                      title="Delete message"
                      aria-label="Delete message"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                  {parsed.text && (
                    <div className="whitespace-pre-wrap break-words pr-7">
                      {parsed.text}
                    </div>
                  )}
                  {parsed.imageUrls.length > 0 && (
                    <div className={`${parsed.text ? 'mt-3' : ''} space-y-2`}>
                      {parsed.imageUrls.map((url, idx) => (
                        <img
                          key={`${url}-${idx}`}
                          src={url}
                          alt="Generated"
                          className="max-w-full rounded-lg border border-gray-700"
                        />
                      ))}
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
      <div className="border-t border-gray-800 bg-gray-900 px-6 py-4">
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
                className="w-full bg-gray-800 text-white rounded-lg px-4 py-3 pr-12 resize-none focus:outline-none focus:ring-2 focus:ring-primary-500 min-h-[52px] max-h-32"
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
              className="px-3 py-3 bg-gray-800 hover:bg-gray-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-gray-200 rounded-lg transition-colors flex items-center justify-center"
              title="Upload image"
            >
              {isUploading ? <Loader2 size={18} className="animate-spin" /> : <Paperclip size={18} />}
            </button>
            <button
              type="submit"
              disabled={(!input.trim() && !pendingImage) || isLoading || isUploading || !agent}
              className="px-4 py-3 bg-primary-600 hover:bg-primary-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-white rounded-lg transition-colors flex items-center justify-center min-w-[52px]"
            >
              {isLoading ? (
                <Loader2 size={20} className="animate-spin" />
              ) : (
                <Send size={20} />
              )}
            </button>
          </div>
          {pendingImage && (
            <div className="mt-3 p-2 rounded-lg border border-gray-700 bg-gray-800 flex items-center gap-3 max-w-md">
              <img src={pendingImage.url} alt={pendingImage.name} className="w-12 h-12 object-cover rounded" />
              <div className="text-sm text-gray-300 flex-1 truncate">{pendingImage.name}</div>
              <button
                type="button"
                onClick={() => setPendingImage(null)}
                className="p-1 text-gray-400 hover:text-white"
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
