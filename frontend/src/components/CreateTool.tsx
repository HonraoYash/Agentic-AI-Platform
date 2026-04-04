import React, { useState, useEffect } from 'react';
import { Plus, Loader2, Trash2, Play } from 'lucide-react';
import { toolsAPI, recipesAPI, type AvailableBuiltinTool, type KnowledgeBaseIndexOption } from '../services/api';
import type { Tool } from '../types';

const KNOWLEDGE_BASE_BUILTIN = 'Knowledge Base';

const CreateTool: React.FC = () => {
  const [availableBuiltins, setAvailableBuiltins] = useState<AvailableBuiltinTool[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [selectedBuiltin, setSelectedBuiltin] = useState<string>('');
  const [kbIndexes, setKbIndexes] = useState<KnowledgeBaseIndexOption[]>([]);
  const [kbIndexesLoading, setKbIndexesLoading] = useState(false);
  const [selectedKbIndex, setSelectedKbIndex] = useState<string>('');
  const [customName, setCustomName] = useState('');
  const [toolDescription, setToolDescription] = useState('');
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testingToolId, setTestingToolId] = useState<number | null>(null);
  const [testResults, setTestResults] = useState<Record<number, string>>({});

  useEffect(() => {
    loadAvailableBuiltins();
    loadTools();
  }, []);

  useEffect(() => {
    if (selectedBuiltin !== KNOWLEDGE_BASE_BUILTIN) {
      setSelectedKbIndex('');
      return;
    }
    setKbIndexesLoading(true);
    void (async () => {
      try {
        const res = await recipesAPI.getKnowledgeBaseIndexes();
        setKbIndexes(res.data ?? []);
        setSelectedKbIndex((prev) => {
          if (prev && (res.data ?? []).some((x) => x.index_name === prev)) return prev;
          return res.data?.[0]?.index_name ?? '';
        });
      } catch {
        setKbIndexes([]);
        setSelectedKbIndex('');
      } finally {
        setKbIndexesLoading(false);
      }
    })();
  }, [selectedBuiltin]);

  useEffect(() => {
    const t = availableBuiltins.find((x) => x.name === selectedBuiltin);
    setToolDescription(t?.description ?? '');
  }, [selectedBuiltin, availableBuiltins]);

  const loadAvailableBuiltins = async () => {
    try {
      const response = await toolsAPI.getAvailableBuiltin();
      setAvailableBuiltins(response.data);
      if (response.data.length > 0 && !selectedBuiltin) {
        setSelectedBuiltin(response.data[0].name);
      }
    } catch (err: unknown) {
      console.error('Error loading available built-in tools:', err);
      setError('Failed to load available tools');
      setAvailableBuiltins([]);
    } finally {
      setLoading(false);
    }
  };

  const loadTools = async () => {
    try {
      const response = await toolsAPI.getAll();
      setTools(response.data);
    } catch (err: unknown) {
      console.error('Error loading tools:', err);
      setTools([]);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBuiltin) {
      setError('Please select a tool type');
      return;
    }
    if (selectedBuiltin === KNOWLEDGE_BASE_BUILTIN) {
      if (!selectedKbIndex.trim()) {
        setError('Select a knowledge base index from a completed recipe, or run your Knowledge Base recipe to completion first.');
        return;
      }
    }
    if (!toolDescription.trim()) {
      setError('Enter a short description so the agent knows what this tool does and when to use it.');
      return;
    }

    setCreating(true);
    setError(null);
    try {
      const kbMeta = kbIndexes.find((x) => x.index_name === selectedKbIndex);
      await toolsAPI.createBuiltin({
        builtin_name: selectedBuiltin,
        name: customName.trim() || undefined,
        description: toolDescription.trim(),
        ...(selectedBuiltin === KNOWLEDGE_BASE_BUILTIN
          ? {
              knowledge_base_index: selectedKbIndex.trim(),
              embedding_model: kbMeta?.embedding_model,
              embedding_provider: kbMeta?.embedding_provider,
            }
          : {}),
      });
      setCustomName('');
      const t = availableBuiltins.find((x) => x.name === selectedBuiltin);
      setToolDescription(t?.description ?? '');
      await loadTools();
    } catch (err: unknown) {
      const axiosError = err as { response?: { data?: { detail?: string } } };
      const message = axiosError?.response?.data?.detail ?? 'Failed to create tool';
      setError(typeof message === 'string' ? message : JSON.stringify(message));
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (toolId: number) => {
    if (!confirm('Are you sure you want to delete this tool?')) return;
    try {
      await toolsAPI.delete(toolId);
      await loadTools();
      if (toolId in testResults) {
        const { [toolId]: _, ...rest } = testResults;
        setTestResults(rest);
      }
    } catch (err: unknown) {
      console.error('Error deleting tool:', err);
      alert('Failed to delete tool');
    }
  };

  const handleTestTool = async (toolId: number) => {
    setTestingToolId(toolId);
    try {
      const response = await toolsAPI.invoke(toolId);
      setTestResults((prev) => ({ ...prev, [toolId]: JSON.stringify(response.data, null, 2) }));
    } catch (err: unknown) {
      const axiosError = err as { response?: { data?: unknown }; message?: string };
      const errStr = axiosError?.response?.data
        ? JSON.stringify(axiosError.response.data, null, 2)
        : axiosError?.message ?? 'Failed to invoke tool';
      setTestResults((prev) => ({ ...prev, [toolId]: `Error: ${errStr}` }));
    } finally {
      setTestingToolId(null);
    }
  };

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center bg-platform-canvas">
        <Loader2 className="w-8 h-8 animate-spin text-platform-accent" />
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col bg-platform-canvas overflow-y-auto">
      <div className="max-w-2xl mx-auto w-full p-6 space-y-8">
        {/* Create Tool Section */}
        <section>
          <h2 className="text-xl font-semibold text-platform-ink mb-4">Create Tool</h2>
          <p className="text-platform-muted text-sm mb-4">
            Choose a built-in tool type, set how the <span className="text-platform-muted">agent</span> should understand it (description),
            and optionally rename it. Attach the tool to an agent in the Create Agent tab. Descriptions are injected into the agent
            system prompt like LangChain tool docs.
          </p>

          <form onSubmit={handleCreate} className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-platform-muted mb-2">
                Tool Type
              </label>
              <select
                value={selectedBuiltin}
                onChange={(e) => setSelectedBuiltin(e.target.value)}
                className="w-full bg-platform-sidebar text-platform-ink px-4 py-2 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent"
              >
                <option value="">-- Select a tool type --</option>
                {availableBuiltins.map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}
                  </option>
                ))}
              </select>
              {selectedBuiltin && (
                <p className="text-xs text-platform-muted mt-1">
                  A default description is loaded below; edit it so your agent knows when to call this tool.
                </p>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-platform-muted mb-2">
                Description <span className="text-red-400">*</span>{' '}
                <span className="text-platform-muted font-normal">(shown to the agent)</span>
              </label>
              <textarea
                value={toolDescription}
                onChange={(e) => setToolDescription(e.target.value)}
                rows={4}
                placeholder="Explain what the tool returns and when the agent should use it…"
                className="w-full bg-platform-sidebar text-platform-ink px-4 py-2 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent placeholder:text-platform-placeholder text-sm leading-relaxed resize-y min-h-[96px]"
              />
            </div>

            {selectedBuiltin === KNOWLEDGE_BASE_BUILTIN && (
              <div>
                <label className="block text-sm font-medium text-platform-muted mb-2">
                  Index / Qdrant collection
                </label>
                <select
                  value={selectedKbIndex}
                  onChange={(e) => setSelectedKbIndex(e.target.value)}
                  disabled={kbIndexesLoading || kbIndexes.length === 0}
                  className="w-full bg-platform-sidebar text-platform-ink px-4 py-2 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent disabled:opacity-50"
                >
                  {!kbIndexesLoading && kbIndexes.length === 0 && (
                    <option value="">No indexes yet — complete a Knowledge Base recipe first</option>
                  )}
                  {kbIndexes.map((row) => (
                    <option key={row.index_name} value={row.index_name}>
                      {row.index_name}
                      {row.recipe_name ? ` — from recipe "${row.recipe_name}"` : ''} ({row.embedding_model},{' '}
                      {row.embedding_provider})
                    </option>
                  ))}
                </select>
                <p className="text-xs text-platform-muted mt-1">
                  Lists index names from completed recipe runs (same Qdrant collection the pipeline wrote to). Search
                  uses the same embedding provider/model as that run.
                </p>
              </div>
            )}

            <div>
              <label className="block text-sm font-medium text-platform-muted mb-2">
                Custom Name <span className="text-platform-muted">(optional)</span>
              </label>
              <input
                type="text"
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder={`e.g. My US Trends (leave empty to use "${selectedBuiltin || 'tool type'}" as name)`}
                className="w-full bg-platform-sidebar text-platform-ink px-4 py-2 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent placeholder:text-platform-placeholder"
              />
            </div>

            {error && (
              <div className="text-red-400 text-sm bg-red-900/20 px-4 py-2 rounded-lg">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={!selectedBuiltin || creating}
              className="px-4 py-2 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors flex items-center gap-2 font-medium"
            >
              {creating ? (
                <>
                  <Loader2 size={18} className="animate-spin" />
                  Creating...
                </>
              ) : (
                <>
                  <Plus size={18} />
                  Create Tool
                </>
              )}
            </button>
          </form>
        </section>

        {/* Created Tools Section */}
        <section>
          <h2 className="text-xl font-semibold text-platform-ink mb-4">Your Tools</h2>
          {tools.length === 0 ? (
            <div className="text-center text-platform-muted py-8 bg-platform-sidebar rounded-lg border border-platform-border">
              <p>No tools yet.</p>
              <p className="text-sm mt-1">Create a tool above, then attach it to an agent in the Create Agent tab.</p>
            </div>
          ) : (
            <div className="space-y-3">
              {tools.map((tool) => (
                <div
                  key={tool.id}
                  className="p-4 rounded-lg border bg-platform-sidebar border-platform-border"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex-1 min-w-0">
                      <h4 className="font-semibold text-platform-ink truncate">{tool.name}</h4>
                      <p className="text-sm text-platform-muted mt-0.5">{tool.description}</p>
                      <span className="inline-block mt-2 text-xs text-platform-muted bg-platform-hover px-2 py-0.5 rounded">
                        {tool.tool_type}
                      </span>
                    </div>
                    <div className="ml-4 flex items-center gap-2">
                      <button
                        onClick={() => handleTestTool(tool.id)}
                        disabled={testingToolId === tool.id}
                        className="px-3 py-2 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors flex items-center gap-2 text-sm"
                        title="Test tool"
                      >
                        {testingToolId === tool.id ? (
                          <Loader2 size={16} className="animate-spin" />
                        ) : (
                          <Play size={16} />
                        )}
                        Test
                      </button>
                      <button
                        onClick={() => handleDelete(tool.id)}
                        className="p-2 text-red-400 hover:bg-red-900/30 rounded-lg transition-colors"
                        title="Delete tool"
                      >
                        <Trash2 size={18} />
                      </button>
                    </div>
                  </div>
                  {tool.id in testResults && (
                    <div className="mt-4 p-3 bg-platform-canvas rounded-lg border border-platform-border">
                      <p className="text-xs font-medium text-platform-muted mb-2">Test result:</p>
                      <pre className="text-sm text-platform-muted overflow-x-auto whitespace-pre-wrap break-words max-h-64 overflow-y-auto">
                        {testResults[tool.id]}
                      </pre>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Instructions */}
        <section className="text-sm text-platform-muted border-t border-platform-border pt-6">
          <h3 className="font-medium text-platform-muted mb-2">Next steps</h3>
          <ol className="list-decimal list-inside space-y-1">
            <li>Create a tool above (e.g. Google Trends)</li>
            <li>Go to the <strong className="text-platform-muted">Create Agent</strong> tab</li>
            <li>Select or create an agent</li>
            <li>Open the <strong className="text-platform-muted">Tool</strong> sub-tab</li>
            <li>Click <strong className="text-platform-accent">Connect Tool</strong> to attach your tool to the agent</li>
            <li>Save the agent</li>
          </ol>
        </section>
      </div>
    </div>
  );
};

export default CreateTool;
