import React, { useState } from 'react';
import { MoreVertical, Plus, Trash2 } from 'lucide-react';
import clsx from 'clsx';
import type { Agent, Conversation } from '../types';

interface ConversationsPanelProps {
  conversations: Conversation[];
  currentConversationId: string | null;
  onConversationSelect: (id: string) => void;
  onNewConversation: (agentId: number) => void;
  onDeleteConversation: (id: string) => void;
  agents: Agent[];
  loading?: boolean;
}

const ConversationsPanel: React.FC<ConversationsPanelProps> = ({
  conversations,
  currentConversationId,
  onConversationSelect,
  onNewConversation,
  onDeleteConversation,
  agents,
  loading = false,
}) => {
  const [selectedAgentId, setSelectedAgentId] = useState<string>('');
  const [menuConversationId, setMenuConversationId] = useState<string | null>(null);

  const handleAgentSelect = (agentId: string) => {
    setSelectedAgentId(agentId);
  };

  const handleNewConversationClick = () => {
    if (selectedAgentId) {
      onNewConversation(parseInt(selectedAgentId, 10));
    }
  };

  const filteredConversations = conversations.filter(
    conv => !selectedAgentId || conv.agentId === parseInt(selectedAgentId, 10)
  );

  return (
    <div className="w-80 h-screen bg-platform-sidebar border-r border-platform-border flex flex-col">
      {/* Agent Selection */}
      <div className="p-4 border-b border-platform-border">
        <label className="block text-xs font-semibold text-platform-muted uppercase mb-2">
          Select Agent
        </label>
        <select
          value={selectedAgentId}
          onChange={(e) => handleAgentSelect(e.target.value)}
          disabled={loading}
          className="w-full bg-platform-canvas text-platform-ink px-3 py-2 rounded-lg border border-platform-border-input focus:outline-none focus:ring-2 focus:ring-platform-accent text-sm disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <option value="">-- Select an agent --</option>
          {agents.map((agent) => (
            <option key={agent.id} value={agent.id.toString()}>
              {agent.name}
            </option>
          ))}
        </select>
      </div>

      {/* New Conversation Button */}
      <div className="p-4 border-b border-platform-border">
        <button
          onClick={handleNewConversationClick}
          disabled={!selectedAgentId}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors text-sm font-medium"
        >
          <Plus size={18} />
          <span>New Conversation</span>
        </button>
      </div>

      {/* Conversations List */}
      <div className="flex-1 overflow-y-auto">
        <div className="p-4">
          <div className="text-xs font-semibold text-platform-muted uppercase mb-3">
            Conversations
          </div>
          <div className="space-y-1">
            {filteredConversations.length === 0 ? (
              <div className="text-center text-platform-muted text-sm py-8">
                {selectedAgentId ? 'No conversations for this agent' : 'No conversations yet'}
              </div>
            ) : (
              filteredConversations.map((conversation) => {
                const preview = conversation.messages[0]?.content?.substring(0, 50) || 'New Conversation';
                return (
                  <div
                    key={conversation.id}
                    className={clsx(
                      'w-full text-left px-3 py-2 rounded-lg transition-colors text-sm relative',
                      currentConversationId === conversation.id
                        ? 'bg-platform-hover text-platform-ink border border-platform-border'
                        : 'text-platform-muted hover:bg-platform-hover hover:text-platform-ink'
                    )}
                  >
                    <button
                      onClick={() => onConversationSelect(conversation.id)}
                      className="w-full text-left pr-8"
                      title={conversation.agentName}
                    >
                      <div className="font-medium truncate mb-1 text-platform-ink">
                        {preview}
                      </div>
                      <div className="text-xs text-platform-muted">
                        {new Date(conversation.updatedAt).toLocaleDateString()}
                      </div>
                      <div
                        className="text-[9px] font-mono text-platform-muted mt-1.5 truncate select-all inline-flex max-w-full items-center px-2 py-0.5 rounded-md border"
                        style={{
                          backgroundColor: 'var(--highlight-id-chip-bg)',
                          borderColor: 'var(--highlight-id-chip-border)',
                        }}
                        title={`conversations.id · agent ${conversation.agentId}`}
                      >
                        {conversation.id}
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setMenuConversationId((prev) => (prev === conversation.id ? null : conversation.id));
                      }}
                      className="absolute top-2 right-2 p-1 text-platform-muted hover:text-platform-ink hover:bg-platform-canvas rounded"
                      aria-label="Conversation options"
                    >
                      <MoreVertical size={16} />
                    </button>
                    {menuConversationId === conversation.id && (
                      <div className="absolute right-2 top-9 z-10 bg-platform-canvas border border-platform-border rounded-lg shadow-lg overflow-hidden min-w-36">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setMenuConversationId(null);
                            onDeleteConversation(conversation.id);
                          }}
                          className="w-full text-left px-3 py-2 text-sm text-platform-error hover:bg-platform-hover flex items-center gap-2"
                        >
                          <Trash2 size={14} />
                          <span>Delete chat</span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default ConversationsPanel;
