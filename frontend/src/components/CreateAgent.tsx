import React, { useState, useEffect } from 'react';
import { Save, Loader2, Brain, Hash } from 'lucide-react';
import { agentsAPI, toolsAPI, chatAPI, modelsAPI } from '../services/api';
import AgentsPanel from './AgentsPanel';
import TraceModal from './TraceModal';
import type { Agent, Tool, ChatTraceStep } from '../types';

interface CreateAgentProps {
  onAgentCreated?: (agent: Agent) => void;
}

type TabType = 'prompt' | 'tool' | 'test';

const KNOWLEDGE_BASE_IMPL = 'Knowledge Base';

function clampTopK(value: unknown): number {
  const n = typeof value === 'number' ? value : parseInt(String(value ?? ''), 10);
  if (!Number.isFinite(n)) return 5;
  return Math.max(1, Math.min(20, Math.round(n)));
}

interface Model {
  id: string;
  name: string;
  provider: string;
}

const CreateAgent: React.FC<CreateAgentProps> = ({ onAgentCreated }) => {
  const [activeTab, setActiveTab] = useState<TabType>('prompt');
  const [agentName, setAgentName] = useState('');
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [systemPrompt, setSystemPrompt] = useState('');
  const [selectedTools, setSelectedTools] = useState<number[]>([]);
  /** Per Knowledge Base tool id: max vector hits (1–20). Persisted in Tool.parameters.top_k */
  const [toolTopK, setToolTopK] = useState<Record<number, number>>({});
  /** Per Knowledge Base tool id: dense + full-text RRF in Qdrant. Persisted in Tool.parameters.use_hybrid */
  const [toolKbHybrid, setToolKbHybrid] = useState<Record<number, boolean>>({});
  const [testQuestion, setTestQuestion] = useState('');
  const [testResponse, setTestResponse] = useState('');
  const [testLoading, setTestLoading] = useState(false);
  const [testTrace, setTestTrace] = useState<ChatTraceStep[] | null>(null);
  const [showTraceModal, setShowTraceModal] = useState(false);
  
  const [models, setModels] = useState<Model[]>([]);
  const [tools, setTools] = useState<Tool[]>([]);
  const [currentAgent, setCurrentAgent] = useState<Agent | null>(null);
  const [allAgents, setAllAgents] = useState<Agent[]>([]);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [agentsLoading, setAgentsLoading] = useState(true);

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

  useEffect(() => {
    loadModels();
    loadTools();
    loadAgents();
  }, []);

  // Ensure selectedModel is set when models are loaded
  useEffect(() => {
    if (models.length > 0 && !selectedModel && !loading && !currentAgent) {
      console.log('Auto-selecting first model:', models[0].id);
      setSelectedModel(models[0].id);
    }
  }, [models, loading]);

  const loadModels = async () => {
    try {
      const response = await modelsAPI.getAvailable();
      const data = response.data;
      const modelsList = data.models || [];
      console.log('Models loaded:', modelsList);
      setModels(modelsList);
      // Always set selectedModel if not set and models exist (and no current agent)
      if (modelsList.length > 0 && !currentAgent) {
        // Use functional update to ensure we're checking the latest state
        setSelectedModel(prev => {
          if (!prev && modelsList.length > 0) {
            console.log('Setting default model:', modelsList[0].id);
            return modelsList[0].id;
          }
          return prev;
        });
      }
    } catch (error) {
      console.error('Error loading models:', error);
      // Fallback models
      const fallbackModels = [
        { id: 'llama3.2', name: 'Llama 3.2', provider: 'Ollama' },
        { id: 'gemini-2.5-pro', name: 'Gemini 2.5 Pro', provider: 'Google AI' },
        { id: 'gemini-2.5-flash', name: 'Gemini 2.5 Flash', provider: 'Google AI' },
        { id: 'gemini-1.5-flash', name: 'Gemini 1.5 Flash', provider: 'Google AI' },
        { id: 'bedrock:us.amazon.nova-2-lite-v1:0', name: 'Amazon Nova 2 Lite (Bedrock)', provider: 'AWS Bedrock' },
        { id: 'bedrock:us.amazon.nova-pro-v1:0', name: 'Amazon Nova Pro (Bedrock)', provider: 'AWS Bedrock' },
        { id: 'claude-sonnet-3.5', name: 'Claude Sonnet 3.5', provider: 'Anthropic' },
        { id: 'gpt-4', name: 'GPT-4', provider: 'OpenAI' },
      ];
      console.log('Using fallback models:', fallbackModels);
      setModels(fallbackModels);
      if (!currentAgent) {
        setSelectedModel(prev => {
          if (!prev) {
            console.log('Setting fallback model: llama3.2');
            return 'llama3.2';
          }
          return prev;
        });
      }
    } finally {
      setLoading(false);
    }
  };

  const loadTools = async () => {
    try {
      const response = await toolsAPI.getAll();
      setTools(response.data);
    } catch (error) {
      console.error('Error loading tools:', error);
    }
  };

  const loadAgents = async () => {
    try {
      setAgentsLoading(true);
      const response = await agentsAPI.getAll();
      setAllAgents(response.data);
    } catch (error) {
      console.error('Error loading agents:', error);
    } finally {
      setAgentsLoading(false);
    }
  };

  const handleAgentSelect = (agent: Agent | null) => {
    if (agent) {
      setCurrentAgent(agent);
      setAgentName(agent.name);
      setSelectedModel(agent.model);
      setSystemPrompt(agent.system_prompt || '');
      
      // Load connected tools for this agent
      loadAgentTools(agent.id);
    } else {
      // New agent
      setCurrentAgent(null);
      setAgentName('');
      setSelectedModel(models.length > 0 ? models[0].id : '');
      setSystemPrompt('');
      setSelectedTools([]);
      setToolTopK({});
      setToolKbHybrid({});
    }
  };

  const loadAgentTools = async (agentId: number) => {
    try {
      const response = await toolsAPI.getByAgent(agentId);
      setSelectedTools(response.data.map((tool) => tool.id));
      const nextTopK: Record<number, number> = {};
      const nextHybrid: Record<number, boolean> = {};
      for (const t of response.data) {
        if (t.implementation === KNOWLEDGE_BASE_IMPL) {
          nextTopK[t.id] = clampTopK(t.parameters?.top_k);
          const uh = t.parameters?.use_hybrid;
          nextHybrid[t.id] =
            uh === true ||
            (typeof uh === 'string' && ['true', '1', 'yes', 'on'].includes(uh.toLowerCase()));
        }
      }
      setToolTopK(nextTopK);
      setToolKbHybrid(nextHybrid);
    } catch (error) {
      console.error('Error loading agent tools:', error);
      setSelectedTools([]);
      setToolTopK({});
      setToolKbHybrid({});
    }
  };

  const handleSaveAgent = async () => {
    console.log('handleSaveAgent called', { agentName, selectedModel, saving, loading });
    
    if (!agentName.trim()) {
      alert('Please provide an agent name');
      return;
    }
    
    if (!selectedModel) {
      alert('Please select a model. Current value: ' + selectedModel);
      return;
    }

    if (saving) {
      console.log('Already saving, ignoring');
      return;
    }

      console.log('Starting save...', { agentName, selectedModel, systemPrompt });
    setSaving(true);
    try {
      const agentData = {
        name: agentName.trim(),
        description: '',
        system_prompt: systemPrompt || 'You are a helpful assistant.',
        model: selectedModel,
        temperature: '0.7',
        is_active: true,
      };

      console.log('Sending agent data:', agentData);
      
      let savedAgent: Agent;
      if (currentAgent) {
        console.log('Updating existing agent:', currentAgent.id);
        const response = await agentsAPI.update(currentAgent.id, agentData);
        savedAgent = response.data;
        console.log('Agent updated:', savedAgent);
      } else {
        console.log('Creating new agent');
        const response = await agentsAPI.create(agentData);
        savedAgent = response.data;
        console.log('Agent created:', savedAgent);
      }

      // Attach tools to agent; Knowledge Base tools also persist top_k in parameters (merged)
      if (savedAgent) {
        for (const toolId of selectedTools) {
          try {
            const t = tools.find((x) => x.id === toolId);
            if (t?.implementation === KNOWLEDGE_BASE_IMPL) {
              const k = clampTopK(toolTopK[toolId] ?? t.parameters?.top_k);
              const hybrid =
                toolKbHybrid[toolId] ??
                (() => {
                  const uh = t.parameters?.use_hybrid;
                  return (
                    uh === true ||
                    (typeof uh === 'string' && ['true', '1', 'yes', 'on'].includes(uh.toLowerCase()))
                  );
                })();
              const mergedParams = { ...(t.parameters || {}), top_k: k, use_hybrid: Boolean(hybrid) };
              await toolsAPI.update(toolId, { agent_id: savedAgent.id, parameters: mergedParams });
            } else {
              await toolsAPI.update(toolId, { agent_id: savedAgent.id });
            }
          } catch (error) {
            console.error(`Error connecting tool ${toolId}:`, error);
          }
        }
        await loadTools();
        await loadAgentTools(savedAgent.id);
      }

      setCurrentAgent(savedAgent);
      // Reload agents list
      await loadAgents();
      if (onAgentCreated) {
        onAgentCreated(savedAgent);
      }
      alert('Agent saved successfully!');
    } catch (error: any) {
      console.error('Error saving agent:', error);
      alert(`Error: ${error.response?.data?.detail || error.message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleSavePrompt = async () => {
    if (!agentName.trim()) {
      alert('Please provide an agent name');
      return;
    }
    
    if (!selectedModel) {
      alert('Please select a model');
      return;
    }

    console.log('Saving prompt:', { agentName, selectedModel, systemPrompt });
    
    if (saving) {
      console.log('Already saving, ignoring');
      return;
    }
    
    setSaving(true);
    try {
      const agentData = {
        name: agentName.trim(),
        description: '',
        system_prompt: systemPrompt || 'You are a helpful assistant.',
        model: selectedModel,
        temperature: '0.7',
        is_active: true,
      };

      console.log('Sending prompt data:', agentData);
      
      let savedAgent: Agent;
      if (currentAgent) {
        console.log('Updating existing agent:', currentAgent.id);
        const response = await agentsAPI.update(currentAgent.id, agentData);
        savedAgent = response.data;
        console.log('Prompt updated:', savedAgent);
      } else {
        console.log('Creating new agent');
        const response = await agentsAPI.create(agentData);
        savedAgent = response.data;
        console.log('Agent created:', savedAgent);
      }

      setCurrentAgent(savedAgent);
      // Reload agents list
      await loadAgents();
      alert('Prompt saved successfully!');
    } catch (error: any) {
      console.error('Error saving prompt:', error);
      alert(`Error: ${error.response?.data?.detail || error.message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleConnectTool = (toolId: number) => {
    if (!selectedTools.includes(toolId)) {
      setSelectedTools([...selectedTools, toolId]);
      const t = tools.find((x) => x.id === toolId);
      if (t?.implementation === KNOWLEDGE_BASE_IMPL) {
        setToolTopK((prev) => ({
          ...prev,
          [toolId]: prev[toolId] ?? clampTopK(t.parameters?.top_k),
        }));
        const uh = t.parameters?.use_hybrid;
        const initialHybrid =
          uh === true ||
          (typeof uh === 'string' && ['true', '1', 'yes', 'on'].includes(uh.toLowerCase()));
        setToolKbHybrid((prev) => ({
          ...prev,
          [toolId]: prev[toolId] ?? initialHybrid,
        }));
      }
    }
  };

  const handleDisconnectTool = (toolId: number) => {
    setSelectedTools(selectedTools.filter((id) => id !== toolId));
    setToolTopK((prev) => {
      const { [toolId]: _, ...rest } = prev;
      return rest;
    });
    setToolKbHybrid((prev) => {
      const { [toolId]: __, ...rest } = prev;
      return rest;
    });
  };

  const handleTest = async () => {
    // If no agent saved yet, create a temporary one for testing
    let agentToTest = currentAgent;
    
    if (!agentToTest) {
      if (!agentName.trim() || !selectedModel) {
        alert('Please provide an agent name, select a model, and save the agent first');
        return;
      }
      // Create a temporary agent for testing
      try {
        const agentData = {
          name: `${agentName}_test_${Date.now()}`,
          description: 'Temporary test agent',
          system_prompt: systemPrompt || 'You are a helpful assistant.',
          model: selectedModel,
          temperature: '0.7',
          is_active: true,
        };
        const response = await agentsAPI.create(agentData);
        agentToTest = response.data;
      } catch (error: any) {
        alert(`Error creating test agent: ${error.response?.data?.detail || error.message}`);
        return;
      }
    }

    if (!testQuestion.trim()) {
      alert('Please enter a test question');
      return;
    }

    setTestLoading(true);
    setTestResponse('');

    const messages = [{ role: 'user' as const, content: String(testQuestion || '') }];

    try {
      const result = await chatAPI.chat(agentToTest.id, messages, { include_trace: true });
      setTestResponse(sanitizeAssistantContent(result.response));
      if (result.trace && result.trace.length > 0) {
        setTestTrace(result.trace);
      }
    } catch (error: any) {
      console.error('Error testing agent:', error);
      setTestResponse(`Error: ${error.response?.data?.detail || error.message || 'Unknown error'}`);
      setTestTrace(null);
    } finally {
      setTestLoading(false);
    }
  };

  const tabs: { id: TabType; label: string }[] = [
    { id: 'prompt', label: 'Prompt' },
    { id: 'tool', label: 'Tool' },
    { id: 'test', label: 'Test' },
  ];

  return (
    <div className="flex-1 flex bg-platform-canvas h-screen">
      {/* Agents Panel */}
      <AgentsPanel
        agents={allAgents}
        currentAgentId={currentAgent?.id || null}
        onAgentSelect={handleAgentSelect}
        onNewAgent={() => handleAgentSelect(null)}
        loading={agentsLoading}
      />
      
      {/* Main Content */}
      <div className="flex-1 flex flex-col bg-platform-canvas h-screen">
      {/* Header with Name and Save Button */}
      <div className="border-b border-platform-border bg-platform-canvas px-6 py-4 flex items-center gap-4 justify-between">
        <div className="flex-1 min-w-0">
          <input
            type="text"
            value={agentName}
            onChange={(e) => {
              console.log('Agent name changed:', e.target.value);
              setAgentName(e.target.value);
            }}
            placeholder="Enter agent name..."
            className="w-full bg-platform-sidebar text-platform-ink px-4 py-2 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent"
          />
        </div>
        <div className="flex items-center gap-2 flex-shrink-0">
          {currentAgent?.id != null && (
            <span
              className="flex items-center gap-1 px-2 py-0.5 rounded-md bg-platform-sidebar border border-platform-border/80 text-[10px] text-platform-muted font-mono select-all"
              title={`agents.id — use this id in Supabase / API (${currentAgent.id})`}
            >
              <Hash size={10} />
              {currentAgent.id}
            </span>
          )}
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            console.log('Save Agent button clicked', { agentName, selectedModel, saving, loading });
            if (!saving && !loading) {
              handleSaveAgent();
            }
          }}
          disabled={!agentName.trim() || !selectedModel || saving || loading}
          className="px-4 py-2 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors flex items-center gap-2 font-medium"
          title={loading ? 'Loading models...' : !agentName.trim() ? 'Enter agent name' : !selectedModel ? 'Select a model' : ''}
        >
          {saving ? (
            <>
              <Loader2 size={18} className="animate-spin" />
              <span>Saving...</span>
            </>
          ) : (
            <>
              <Save size={18} />
              <span>Save Agent</span>
            </>
          )}
        </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-platform-border flex px-6">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`px-4 py-3 border-b-2 transition-colors font-medium ${
              activeTab === tab.id
                ? 'border-platform-accent text-platform-ink'
                : 'border-transparent text-platform-muted hover:text-platform-ink'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      <div className="flex-1 overflow-y-auto p-6">
        {activeTab === 'prompt' && (
          <div className="max-w-4xl mx-auto space-y-6">
            {/* Save Changes Button at top right */}
            <div className="flex justify-end">
              <button
                type="button"
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  console.log('Save Changes button clicked', { agentName, selectedModel, saving, loading });
                  if (!saving && !loading) {
                    handleSavePrompt();
                  }
                }}
                disabled={!agentName.trim() || !selectedModel || saving || loading}
                className="px-4 py-2 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors flex items-center gap-2 font-medium"
                title={loading ? 'Loading models...' : !agentName.trim() ? 'Enter agent name' : !selectedModel ? 'Select a model' : ''}
              >
                {saving ? (
                  <>
                    <Loader2 size={18} className="animate-spin" />
                    <span>Saving...</span>
                  </>
                ) : (
                  <>
                    <Save size={18} />
                    <span>Save Changes</span>
                  </>
                )}
              </button>
            </div>

            {/* Model Dropdown */}
            <div>
              <label className="block text-sm font-medium text-platform-muted mb-2">
                Select Model
              </label>
              <select
                value={selectedModel}
                onChange={(e) => {
                  console.log('Model selected:', e.target.value);
                  setSelectedModel(e.target.value);
                }}
                disabled={loading}
                className="w-full bg-platform-sidebar text-platform-ink px-4 py-2 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent disabled:opacity-50"
              >
                <option value="">-- Select a model --</option>
                {models.map((model) => (
                  <option key={model.id} value={model.id}>
                    {model.name} ({model.provider})
                  </option>
                ))}
              </select>
              {selectedModel && (
                <p className="text-xs text-platform-muted mt-1">Selected: {selectedModel}</p>
              )}
            </div>

            {/* System Prompt Textarea */}
            <div>
              <label className="block text-sm font-medium text-platform-muted mb-2">
                System Prompt
              </label>
              <textarea
                value={systemPrompt}
                onChange={(e) => setSystemPrompt(e.target.value)}
                placeholder="Enter the system prompt for your agent..."
                className="w-full bg-platform-sidebar text-platform-ink px-4 py-3 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent resize-none"
                rows={15}
              />
            </div>
          </div>
        )}

        {activeTab === 'tool' && (
          <div className="max-w-4xl mx-auto space-y-6">
            <div>
              <h3 className="text-lg font-semibold text-platform-ink mb-4">Available Tools</h3>
              
              {tools.length === 0 ? (
                <div className="text-center text-platform-muted py-8">
                  <p>No tools available. Create tools in the "Create Tool" tab first.</p>
                </div>
              ) : (
                <div className="space-y-3">
                  {tools.map((tool) => {
                    const isConnected = selectedTools.includes(tool.id);
                    const isKb = tool.implementation === KNOWLEDGE_BASE_IMPL;
                    const topKValue =
                      toolTopK[tool.id] ??
                      clampTopK(tool.parameters?.top_k);
                    const hybridValue =
                      toolKbHybrid[tool.id] ??
                      (tool.parameters?.use_hybrid === true ||
                        (typeof tool.parameters?.use_hybrid === 'string' &&
                          ['true', '1', 'yes', 'on'].includes(
                            String(tool.parameters.use_hybrid).toLowerCase(),
                          )));
                    return (
                      <div
                        key={tool.id}
                        className={`p-4 rounded-lg border ${
                          isConnected
                            ? 'bg-violet-50 border-platform-accent'
                            : 'bg-platform-sidebar border-platform-border'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-4">
                          <div className="flex-1 min-w-0">
                            <h4 className="font-semibold text-platform-ink">{tool.name}</h4>
                            <p className="text-sm text-platform-muted mt-1">{tool.description}</p>
                          </div>
                          {isConnected ? (
                            <button
                              onClick={() => handleDisconnectTool(tool.id)}
                              className="px-4 py-2 flex-shrink-0 bg-platform-error hover:opacity-90 text-platform-accent-text rounded-lg transition-colors text-sm"
                            >
                              Disconnect
                            </button>
                          ) : (
                            <button
                              onClick={() => handleConnectTool(tool.id)}
                              className="px-4 py-2 flex-shrink-0 bg-platform-accent hover:bg-platform-accent-hover text-platform-accent-text rounded-lg transition-colors text-sm"
                            >
                              Connect Tool
                            </button>
                          )}
                        </div>
                        {isConnected && isKb && (
                          <div className="mt-4 pt-4 border-t border-platform-accent/30 space-y-4">
                            <div>
                              <label className="block text-xs font-medium text-platform-muted mb-2">
                                Top-K (vector matches per search){' '}
                                <span className="text-platform-muted font-normal">— saved with this agent</span>
                              </label>
                              <div className="flex items-center gap-4">
                                <input
                                  type="range"
                                  min={1}
                                  max={20}
                                  step={1}
                                  value={topKValue}
                                  onChange={(e) =>
                                    setToolTopK((prev) => ({
                                      ...prev,
                                      [tool.id]: clampTopK(Number(e.target.value)),
                                    }))
                                  }
                                  className="flex-1 cursor-pointer range-platform-highlight"
                                  style={
                                    {
                                      ['--range-fill' as string]: `${((topKValue - 1) / 19) * 100}%`,
                                    } as React.CSSProperties
                                  }
                                />
                                <span className="text-sm font-mono text-platform-highlight w-8 text-right tabular-nums">
                                  {topKValue}
                                </span>
                              </div>
                              <p className="text-[11px] text-platform-muted mt-1.5">
                                How many nearest chunks to retrieve from Qdrant (1–20). Use{' '}
                                <strong className="text-platform-muted">Save Agent</strong> in the header to
                                persist. The model can still pass a different top_k in a tool call to override for
                                that turn.
                              </p>
                            </div>
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 pr-2">
                                <span className="text-xs font-medium text-platform-muted block">
                                  Hybrid search{' '}
                                  <span className="text-platform-muted font-normal">— saved with this agent</span>
                                </span>
                                <p className="text-[11px] text-platform-muted mt-1">
                                  Combine dense vectors with full-text match on chunk text (RRF).
                                </p>
                              </div>
                              <button
                                type="button"
                                role="switch"
                                aria-checked={hybridValue}
                                aria-label={hybridValue ? 'Hybrid search on' : 'Hybrid search off'}
                                onClick={() =>
                                  setToolKbHybrid((prev) => ({
                                    ...prev,
                                    [tool.id]: !hybridValue,
                                  }))
                                }
                                className={`relative inline-flex h-7 w-12 flex-shrink-0 cursor-pointer rounded-full border transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-platform-highlight focus-visible:ring-offset-2 focus-visible:ring-offset-violet-50 ${
                                  hybridValue ? '' : 'bg-platform-hover border-platform-border-input'
                                }`}
                                style={
                                  hybridValue
                                    ? {
                                        backgroundColor: 'var(--text-highlight)',
                                        borderColor: 'var(--text-highlight)',
                                      }
                                    : undefined
                                }
                              >
                                <span
                                  className={`pointer-events-none inline-block h-6 w-6 transform rounded-full bg-platform-canvas shadow mt-0.5 transition ${
                                    hybridValue ? 'translate-x-5' : 'translate-x-0.5'
                                  }`}
                                />
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === 'test' && (
          <div className="max-w-6xl mx-auto">
            <div className="grid grid-cols-2 gap-6 h-full">
              {/* Left: Input */}
              <div className="flex flex-col">
                <label className="block text-sm font-medium text-platform-muted mb-2">
                  Test Question
                </label>
                <textarea
                  value={testQuestion}
                  onChange={(e) => setTestQuestion(e.target.value)}
                  placeholder="Enter your test question..."
                  className="flex-1 bg-platform-sidebar text-platform-ink px-4 py-3 rounded-lg border border-platform-border focus:outline-none focus:ring-2 focus:ring-platform-accent resize-none"
                  rows={10}
                />
                <button
                  onClick={handleTest}
                  disabled={!testQuestion.trim() || testLoading}
                  className="mt-4 px-6 py-3 bg-platform-accent hover:bg-platform-accent-hover disabled:bg-platform-hover disabled:cursor-not-allowed text-platform-accent-text rounded-lg transition-colors font-medium flex items-center justify-center gap-2"
                >
                  {testLoading ? (
                    <>
                      <Loader2 size={18} className="animate-spin" />
                      <span>Testing...</span>
                    </>
                  ) : (
                    <span>Test Agent</span>
                  )}
                </button>
              </div>

              {/* Right: Response */}
              <div className="flex flex-col">
                <div className="flex items-center justify-between mb-2">
                  <label className="block text-sm font-medium text-platform-muted">
                    Agent Response
                  </label>
                  {testTrace && testTrace.length > 0 && (
                    <button
                      onClick={() => setShowTraceModal(true)}
                      className="flex items-center gap-2 px-3 py-1.5 text-sm bg-platform-sidebar hover:bg-platform-hover text-platform-muted rounded-lg transition-colors"
                      title="View agent thinking & traces"
                    >
                      <Brain size={16} />
                      View traces
                    </button>
                  )}
                </div>
                <div className="flex-1 bg-platform-sidebar text-platform-ink px-4 py-3 rounded-lg border border-platform-border overflow-y-auto">
                  {testResponse ? (
                    <div className="whitespace-pre-wrap">{testResponse}</div>
                  ) : (
                    <div className="text-platform-muted">
                      Enter a test question and click &quot;Test Agent&quot;
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
      </div>

      {showTraceModal && testTrace && (
        <TraceModal trace={testTrace} onClose={() => setShowTraceModal(false)} />
      )}
    </div>
  );
};

export default CreateAgent;
