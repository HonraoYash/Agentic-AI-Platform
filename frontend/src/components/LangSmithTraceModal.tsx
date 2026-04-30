import React, { useEffect, useState } from 'react';
import { X, ExternalLink, Loader2 } from 'lucide-react';
import { agentsAPI } from '../services/api';
import type { LangSmithTracePayload } from '../types';

interface LangSmithTraceModalProps {
  agentId: number;
  messageId: string;
  onClose: () => void;
}

const LangSmithTraceModal: React.FC<LangSmithTraceModalProps> = ({ agentId, messageId, onClose }) => {
  const [payload, setPayload] = useState<LangSmithTracePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError(null);
      try {
        const res = await agentsAPI.getMessageLangSmithTrace(agentId, messageId);
        if (!cancelled) setPayload(res.data);
      } catch (e) {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : 'Failed to load trace');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [agentId, messageId]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/35">
      <button
        type="button"
        className="absolute inset-0 cursor-default"
        onClick={onClose}
        aria-label="Close"
      />
      <div
        className="relative w-full max-w-3xl max-h-[90vh] flex flex-col bg-platform-canvas rounded-xl border border-platform-border shadow-xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-6 py-4 border-b border-platform-border bg-platform-sidebar gap-4">
          <div>
            <h2 className="text-lg font-semibold text-platform-ink">LangSmith trace</h2>
            {payload && (
              <p className="text-xs text-platform-muted mt-1 font-mono truncate max-w-[18rem] sm:max-w-md" title={payload.run_id}>
                run {payload.run_id}
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            {payload?.langsmith_url && (
              <a
                href={payload.langsmith_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-sm text-platform-accent hover:underline"
              >
                Open in LangSmith
                <ExternalLink size={14} />
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-2 text-platform-muted hover:text-platform-ink hover:bg-platform-hover rounded-lg transition-colors"
              aria-label="Close"
            >
              <X size={20} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {loading && (
            <div className="flex items-center justify-center gap-2 text-platform-muted py-12">
              <Loader2 className="animate-spin" size={22} />
              Loading trace…
            </div>
          )}
          {!loading && error && (
            <p className="text-red-600 text-sm text-center py-8">{error}</p>
          )}
          {!loading && payload && !error && (
            <>
              <div className="rounded-lg border border-platform-border bg-platform-sidebar px-4 py-3 text-sm space-y-1">
                <div className="flex flex-wrap gap-x-6 gap-y-1 text-platform-ink">
                  {payload.status != null && (
                    <span>
                      <span className="text-platform-muted">Status:</span> {String(payload.status)}
                    </span>
                  )}
                  {payload.total_tokens != null && (
                    <span>
                      <span className="text-platform-muted">Tokens:</span> {String(payload.total_tokens)}
                    </span>
                  )}
                  {payload.latency_ms != null && (
                    <span>
                      <span className="text-platform-muted">Latency:</span> {payload.latency_ms} ms
                    </span>
                  )}
                </div>
              </div>
              {payload.steps.length === 0 ? (
                <p className="text-platform-muted text-center py-6 text-sm">
                  No child runs returned. Open the run in LangSmith for the full graph.
                </p>
              ) : (
                payload.steps.map((step, idx) => (
                  <details
                    key={`${step.node}-${idx}`}
                    className="rounded-lg border border-platform-border bg-platform-sidebar group"
                  >
                    <summary className="cursor-pointer list-none px-4 py-3 flex flex-wrap items-center gap-3">
                      <span className="text-xs font-medium text-platform-muted w-6">{idx + 1}.</span>
                      <span className="font-semibold text-platform-ink text-sm">{step.node}</span>
                      {step.latency_ms != null && (
                        <span className="text-xs text-platform-muted">{step.latency_ms} ms</span>
                      )}
                      {step.start_time && (
                        <span className="text-[10px] font-mono text-platform-muted ml-auto truncate max-w-[200px]">
                          {step.start_time}
                        </span>
                      )}
                    </summary>
                    <div className="px-4 pb-4 space-y-3 border-t border-platform-border pt-3">
                      {step.error && (
                        <pre className="text-xs text-red-700 whitespace-pre-wrap break-words">{step.error}</pre>
                      )}
                      {step.input != null && (
                        <div>
                          <div className="text-[10px] uppercase tracking-wide text-platform-muted mb-1">Input</div>
                          <pre className="text-xs bg-platform-canvas border border-platform-border rounded p-2 overflow-x-auto max-h-48">
                            {typeof step.input === 'string'
                              ? step.input
                              : JSON.stringify(step.input, null, 2)}
                          </pre>
                        </div>
                      )}
                      {step.output != null && (
                        <div>
                          <div className="text-[10px] uppercase tracking-wide text-platform-muted mb-1">Output</div>
                          <pre className="text-xs bg-platform-canvas border border-platform-border rounded p-2 overflow-x-auto max-h-48">
                            {typeof step.output === 'string'
                              ? step.output
                              : JSON.stringify(step.output, null, 2)}
                          </pre>
                        </div>
                      )}
                    </div>
                  </details>
                ))
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

export default LangSmithTraceModal;
