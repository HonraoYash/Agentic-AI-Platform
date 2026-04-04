import React from 'react';
import { Plus } from 'lucide-react';
import clsx from 'clsx';
import type { Agent } from '../types';

interface AgentsPanelProps {
  agents: Agent[];
  currentAgentId: number | null;
  onAgentSelect: (agent: Agent | null) => void;
  onNewAgent: () => void;
  loading?: boolean;
}

const AgentsPanel: React.FC<AgentsPanelProps> = ({
  agents,
  currentAgentId,
  onAgentSelect,
  onNewAgent,
  loading = false,
}) => {
  return (
    <div className="w-80 h-screen bg-platform-sidebar border-r border-platform-border flex flex-col">
      {/* New Agent Button */}
      <div className="p-4 border-b border-platform-border">
        <button
          onClick={onNewAgent}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-platform-accent hover:bg-platform-accent-hover text-platform-accent-text rounded-lg transition-colors text-sm font-medium"
        >
          <Plus size={18} />
          <span>New Agent</span>
        </button>
      </div>

      {/* Agents List */}
      <div className="flex-1 overflow-y-auto">
        <div className="p-4">
          <div className="text-xs font-semibold text-platform-muted uppercase mb-3">
            Agents
          </div>
          <div className="space-y-1">
            {agents.length === 0 ? (
              <div className="text-center text-platform-muted text-sm py-8">
                {loading ? 'Loading agents...' : 'No agents created yet'}
              </div>
            ) : (
              agents.map((agent) => (
                <button
                  key={agent.id}
                  onClick={() => onAgentSelect(agent)}
                  className={clsx(
                    'w-full text-left px-3 py-2 rounded-lg transition-colors text-sm',
                    currentAgentId === agent.id
                      ? 'bg-platform-hover text-platform-ink border border-platform-border'
                      : 'text-platform-muted hover:bg-platform-hover hover:text-platform-ink'
                  )}
                >
                  <div className="font-medium truncate mb-1 text-platform-ink">
                    {agent.name}
                  </div>
                  <div className="text-xs text-platform-muted truncate">
                    {agent.model}
                  </div>
                  <div className="text-[10px] font-mono text-platform-muted mt-0.5 select-all" title="agents.id">
                    {agent.id}
                  </div>
                </button>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default AgentsPanel;
