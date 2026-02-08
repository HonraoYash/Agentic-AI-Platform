import React, { useState, useEffect } from 'react';
import { Plus, Loader2, Trash2, Play } from 'lucide-react';
import { toolsAPI, type AvailableBuiltinTool } from '../services/api';
import type { Tool } from '../types';

const CreateTool: React.FC = () => {
  const [availableBuiltins, setAvailableBuiltins] = useState<AvailableBuiltinTool[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [selectedBuiltin, setSelectedBuiltin] = useState<string>('');
  const [customName, setCustomName] = useState('');
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testingToolId, setTestingToolId] = useState<number | null>(null);
  const [testResults, setTestResults] = useState<Record<number, string>>({});

  useEffect(() => {
    loadAvailableBuiltins();
    loadTools();
  }, []);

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

    setCreating(true);
    setError(null);
    try {
      await toolsAPI.createBuiltin({
        builtin_name: selectedBuiltin,
        name: customName.trim() || undefined,
      });
      setCustomName('');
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
      <div className="flex-1 flex items-center justify-center bg-gray-900">
        <Loader2 className="w-8 h-8 animate-spin text-primary-500" />
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col bg-gray-900 overflow-y-auto">
      <div className="max-w-2xl mx-auto w-full p-6 space-y-8">
        {/* Create Tool Section */}
        <section>
          <h2 className="text-xl font-semibold text-white mb-4">Create Tool</h2>
          <p className="text-gray-400 text-sm mb-4">
            Choose a built-in tool type and optionally give it a custom name. Then attach it to an agent in the Create Agent tab.
          </p>

          <form onSubmit={handleCreate} className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-300 mb-2">
                Tool Type
              </label>
              <select
                value={selectedBuiltin}
                onChange={(e) => setSelectedBuiltin(e.target.value)}
                className="w-full bg-gray-800 text-white px-4 py-2 rounded-lg border border-gray-700 focus:outline-none focus:ring-2 focus:ring-primary-500"
              >
                <option value="">-- Select a tool type --</option>
                {availableBuiltins.map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}
                  </option>
                ))}
              </select>
              {selectedBuiltin && availableBuiltins.find((t) => t.name === selectedBuiltin) && (
                <p className="text-xs text-gray-500 mt-1">
                  {availableBuiltins.find((t) => t.name === selectedBuiltin)?.description}
                </p>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-300 mb-2">
                Custom Name <span className="text-gray-500">(optional)</span>
              </label>
              <input
                type="text"
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder={`e.g. My US Trends (leave empty to use "${selectedBuiltin || 'tool type'}" as name)`}
                className="w-full bg-gray-800 text-white px-4 py-2 rounded-lg border border-gray-700 focus:outline-none focus:ring-2 focus:ring-primary-500 placeholder-gray-500"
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
              className="px-4 py-2 bg-primary-600 hover:bg-primary-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-white rounded-lg transition-colors flex items-center gap-2 font-medium"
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
          <h2 className="text-xl font-semibold text-white mb-4">Your Tools</h2>
          {tools.length === 0 ? (
            <div className="text-center text-gray-500 py-8 bg-gray-800/50 rounded-lg border border-gray-700">
              <p>No tools yet.</p>
              <p className="text-sm mt-1">Create a tool above, then attach it to an agent in the Create Agent tab.</p>
            </div>
          ) : (
            <div className="space-y-3">
              {tools.map((tool) => (
                <div
                  key={tool.id}
                  className="p-4 rounded-lg border bg-gray-800 border-gray-700"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex-1 min-w-0">
                      <h4 className="font-semibold text-white truncate">{tool.name}</h4>
                      <p className="text-sm text-gray-400 mt-0.5">{tool.description}</p>
                      <span className="inline-block mt-2 text-xs text-gray-500 bg-gray-700/50 px-2 py-0.5 rounded">
                        {tool.tool_type}
                      </span>
                    </div>
                    <div className="ml-4 flex items-center gap-2">
                      <button
                        onClick={() => handleTestTool(tool.id)}
                        disabled={testingToolId === tool.id}
                        className="px-3 py-2 bg-primary-600 hover:bg-primary-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-white rounded-lg transition-colors flex items-center gap-2 text-sm"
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
                    <div className="mt-4 p-3 bg-gray-900 rounded-lg border border-gray-700">
                      <p className="text-xs font-medium text-gray-400 mb-2">Test result:</p>
                      <pre className="text-sm text-gray-300 overflow-x-auto whitespace-pre-wrap break-words max-h-64 overflow-y-auto">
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
        <section className="text-sm text-gray-500 border-t border-gray-800 pt-6">
          <h3 className="font-medium text-gray-400 mb-2">Next steps</h3>
          <ol className="list-decimal list-inside space-y-1">
            <li>Create a tool above (e.g. Google Trends)</li>
            <li>Go to the <strong className="text-gray-300">Create Agent</strong> tab</li>
            <li>Select or create an agent</li>
            <li>Open the <strong className="text-gray-300">Tool</strong> sub-tab</li>
            <li>Click <strong className="text-primary-400">Connect Tool</strong> to attach your tool to the agent</li>
            <li>Save the agent</li>
          </ol>
        </section>
      </div>
    </div>
  );
};

export default CreateTool;
