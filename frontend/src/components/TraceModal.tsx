import React from 'react';
import { X } from 'lucide-react';
import type { ChatTraceStep } from '../types';

interface TraceModalProps {
  trace: ChatTraceStep[];
  onClose: () => void;
}

const stepStyles: Record<string, { bg: string; border: string; label: string }> = {
  user_input: { bg: 'bg-primary-900/30', border: 'border-primary-600', label: 'User Input' },
  agent_response: { bg: 'bg-blue-900/30', border: 'border-blue-600', label: 'Agent Response' },
  tool_call: { bg: 'bg-amber-900/30', border: 'border-amber-600', label: 'Tool Call' },
  tool_result: { bg: 'bg-emerald-900/30', border: 'border-emerald-600', label: 'Tool Result' },
  system: { bg: 'bg-gray-800', border: 'border-gray-600', label: 'System' },
};

const TraceModal: React.FC<TraceModalProps> = ({ trace, onClose }) => {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70">
      <div
        className="absolute inset-0"
        onClick={onClose}
        onKeyDown={(e) => e.key === 'Escape' && onClose()}
        role="button"
        tabIndex={0}
        aria-label="Close modal"
      />
      <div
        className="relative w-full max-w-3xl max-h-[90vh] flex flex-col bg-gray-900 rounded-xl border border-gray-700 shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-gray-700 bg-gray-800/80">
          <h2 className="text-lg font-semibold text-white">Agent Thinking & Traces</h2>
          <button
            onClick={onClose}
            className="p-2 text-gray-400 hover:text-white hover:bg-gray-700 rounded-lg transition-colors"
            aria-label="Close"
          >
            <X size={20} />
          </button>
        </div>

        {/* Content - chronological trace */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {trace.length === 0 ? (
            <p className="text-gray-500 text-center py-8">No trace data available.</p>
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
                    <span className="text-xs font-medium text-gray-400">{index + 1}.</span>
                    <span
                      className={`text-xs font-semibold px-2 py-0.5 rounded ${
                        step.type === 'user_input'
                          ? 'text-primary-300'
                          : step.type === 'tool_call'
                          ? 'text-amber-300'
                          : step.type === 'tool_result'
                          ? 'text-emerald-300'
                          : step.type === 'agent_response'
                          ? 'text-blue-300'
                          : 'text-gray-400'
                      }`}
                    >
                      {label}
                    </span>
                  </div>
                  <pre className="text-sm text-gray-200 whitespace-pre-wrap break-words font-mono max-h-64 overflow-y-auto">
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
