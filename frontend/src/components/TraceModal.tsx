import React from 'react';
import { X } from 'lucide-react';
import type { ChatTraceStep } from '../types';

interface TraceModalProps {
  trace: ChatTraceStep[];
  onClose: () => void;
}

/** Light-theme trace cards; tints align loosely with platform accent / semantic colors */
const stepStyles: Record<string, { bg: string; border: string; label: string }> = {
  user_input: { bg: 'bg-violet-50', border: 'border-violet-200', label: 'User Input' },
  agent_response: { bg: 'bg-sky-50', border: 'border-sky-200', label: 'Agent Response' },
  tool_call: { bg: 'bg-amber-50', border: 'border-amber-200', label: 'Tool Call' },
  tool_result: { bg: 'bg-emerald-50', border: 'border-emerald-200', label: 'Tool Result' },
  system: { bg: 'bg-platform-sidebar', border: 'border-platform-border', label: 'System' },
  system_prompt: { bg: 'bg-platform-sidebar', border: 'border-platform-border', label: 'System prompt' },
  conversation_history: { bg: 'bg-cyan-50', border: 'border-cyan-200', label: 'Conversation history' },
  user_question: { bg: 'bg-violet-50', border: 'border-violet-200', label: 'User question' },
  agent_thinking: { bg: 'bg-purple-50', border: 'border-purple-200', label: 'Agent thinking' },
  final_response: { bg: 'bg-sky-50', border: 'border-sky-200', label: 'Final response' },
};

const TraceModal: React.FC<TraceModalProps> = ({ trace, onClose }) => {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/35">
      <div
        className="absolute inset-0"
        onClick={onClose}
        onKeyDown={(e) => e.key === 'Escape' && onClose()}
        role="button"
        tabIndex={0}
        aria-label="Close modal"
      />
      <div
        className="relative w-full max-w-3xl max-h-[90vh] flex flex-col bg-platform-canvas rounded-xl border border-platform-border shadow-xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-platform-border bg-platform-sidebar">
          <h2 className="text-lg font-semibold text-platform-ink">Agent Thinking & Traces</h2>
          <button
            onClick={onClose}
            className="p-2 text-platform-muted hover:text-platform-ink hover:bg-platform-hover rounded-lg transition-colors"
            aria-label="Close"
          >
            <X size={20} />
          </button>
        </div>

        {/* Content - chronological trace */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {trace.length === 0 ? (
            <p className="text-platform-muted text-center py-8">No trace data available.</p>
          ) : (
            trace.map((step, index) => {
              const style = stepStyles[step.type] ?? stepStyles.system;
              const label = step.label ?? style.label;
              return (
                <div
                  key={index}
                  className={`rounded-lg border p-4 ${style.bg} ${style.border}`}
                >
                  <div className="flex items-center gap-2 mb-2">
                    <span className="text-xs font-medium text-platform-muted">{index + 1}.</span>
                    <span
                      className={`text-xs font-semibold px-2 py-0.5 rounded text-platform-ink ${
                        step.type === 'tool_call'
                          ? 'bg-amber-100 text-amber-900'
                          : step.type === 'tool_result'
                          ? 'bg-emerald-100 text-emerald-900'
                          : step.type === 'agent_response' || step.type === 'final_response'
                          ? 'bg-sky-100 text-sky-900'
                          : 'bg-platform-hover text-platform-muted'
                      }`}
                    >
                      {label}
                    </span>
                  </div>
                  {step.metadata && Object.keys(step.metadata).length > 0 && (
                    <pre className="text-xs text-platform-muted whitespace-pre-wrap break-words font-mono mb-2 max-h-32 overflow-y-auto border border-platform-border rounded p-2 bg-platform-canvas">
                      {JSON.stringify(step.metadata, null, 2)}
                    </pre>
                  )}
                  <pre
                    className={`text-sm text-platform-ink whitespace-pre-wrap break-words font-mono overflow-y-auto ${
                      step.type === 'system_prompt' ? 'max-h-[50vh]' : 'max-h-64'
                    }`}
                  >
                    {step.content}
                  </pre>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
};

export default TraceModal;
