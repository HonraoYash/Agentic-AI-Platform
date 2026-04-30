import axios, { AxiosResponse } from 'axios';
import type {
  Agent,
  Tool,
  ChatMessage,
  ChatResponse,
  LangSmithTracePayload,
  Recipe,
  RecipeRun,
  RecipeNode,
  RecipeEdge,
} from '../types';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1';
const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL || 'ws://localhost:8000';
export const API_ORIGIN = API_BASE_URL.replace(/\/api\/v1\/?$/, '');

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Inject Supabase JWT on every request so the backend can verify the caller
import { supabase } from '../lib/supabase';

api.interceptors.request.use(async (config) => {
  const { data: { session } } = await supabase.auth.getSession();
  if (session?.access_token) {
    config.headers.Authorization = `Bearer ${session.access_token}`;
  }
  return config;
});

// Agents API
export const agentsAPI = {
  getAll: (): Promise<AxiosResponse<Agent[]>> => api.get('/agents/'),
  getActive: (): Promise<AxiosResponse<Agent[]>> => api.get('/agents/active'),
  getById: (id: number): Promise<AxiosResponse<Agent>> => api.get(`/agents/${id}`),
  create: (data: Partial<Agent>): Promise<AxiosResponse<Agent>> => api.post('/agents/', data),
  update: (id: number, data: Partial<Agent>): Promise<AxiosResponse<Agent>> => api.put(`/agents/${id}`, data),
  delete: (id: number): Promise<AxiosResponse<void>> => api.delete(`/agents/${id}`),
  getMessageLangSmithTrace: (
    agentId: number,
    messageId: string,
  ): Promise<AxiosResponse<LangSmithTracePayload>> =>
    api.get(`/agents/${agentId}/messages/${messageId}/trace`),
};

// Available built-in tool template (for creation)
export interface AvailableBuiltinTool {
  name: string;
  description: string;
  parameters?: Record<string, unknown>;
}

// Tools API
export const toolsAPI = {
  getAll: (): Promise<AxiosResponse<Tool[]>> => api.get('/tools/'),
  getBuiltin: (): Promise<AxiosResponse<Tool[]>> => api.get('/tools/builtin'),
  getAvailableBuiltin: (): Promise<AxiosResponse<AvailableBuiltinTool[]>> => api.get('/tools/available-builtin'),
  createBuiltin: (data: {
    builtin_name: string;
    name?: string;
    description?: string;
    agent_id?: number;
    knowledge_base_index?: string;
    embedding_model?: string;
    embedding_provider?: string;
  }): Promise<AxiosResponse<Tool>> => api.post('/tools/create-builtin', data),
  getByAgent: (agentId: number): Promise<AxiosResponse<Tool[]>> => api.get(`/tools/agent/${agentId}`),
  getById: (id: number): Promise<AxiosResponse<Tool>> => api.get(`/tools/${id}`),
  invoke: (id: number, parameters?: Record<string, unknown>): Promise<AxiosResponse<Record<string, unknown>>> =>
    api.post(`/tools/${id}/invoke`, { parameters: parameters || {} }),
  create: (data: Partial<Tool>): Promise<AxiosResponse<Tool>> => api.post('/tools/', data),
  update: (id: number, data: Partial<Tool>): Promise<AxiosResponse<Tool>> => api.put(`/tools/${id}`, data),
  delete: (id: number): Promise<AxiosResponse<void>> => api.delete(`/tools/${id}`),
};

// Models API
export const modelsAPI = {
  getAvailable: () => api.get('/models/available'),
  getOllamaModels: () => api.get('/models/ollama'),
};

// Assets API
export const assetsAPI = {
  uploadImage: async (file: File): Promise<{ image_id: string; url: string; filename: string }> => {
    const form = new FormData();
    form.append('file', file);
    const response = await api.post('/assets/upload-image', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },
};

// Chat API with WebSocket support
export const chatAPI = {
  chat: async (
    agentId: number,
    messages: ChatMessage[],
    options?: { include_trace?: boolean; idempotency_key?: string }
  ): Promise<ChatResponse> => {
    const response = await api.post<ChatResponse>('/chat/', {
      agent_id: agentId,
      messages,
      stream: false,
      include_trace: options?.include_trace ?? true,
      idempotency_key: options?.idempotency_key,
    });
    return response.data;
  },
  
  // WebSocket-based chat streaming
  createWebSocket: (
    agentId: number,
    messages: ChatMessage[],
    onMessage: (chunk: string) => void,
    onError?: (error: Error) => void,
    onClose?: () => void
  ): WebSocket => {
    const ws = new WebSocket(`${WS_BASE_URL}/ws/chat`);
    
    ws.onopen = () => {
      ws.send(JSON.stringify({
        agent_id: agentId,
        messages,
        stream: true,
      }));
    };
    
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.type === 'chunk' && data.content) {
          onMessage(data.content);
        } else if (data.type === 'done') {
          ws.close();
          if (onClose) onClose();
        } else if (data.type === 'error') {
          const error = new Error(data.message || 'WebSocket error');
          if (onError) onError(error);
        }
      } catch (error) {
        console.error('Error parsing WebSocket message:', error);
        if (onError) onError(error as Error);
      }
    };
    
    ws.onerror = (error) => {
      console.error('WebSocket error:', error);
      if (onError) onError(new Error('WebSocket connection error'));
    };
    
    ws.onclose = () => {
      if (onClose) onClose();
    };
    
    return ws;
  },
  
  // Fallback SSE streaming (for compatibility)
  chatStream: async (agentId: number, messages: ChatMessage[], onChunk: (chunk: string) => void): Promise<void> => {
    const response = await fetch(`${API_BASE_URL}/chat/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        agent_id: agentId,
        messages,
        stream: true,
      }),
    });

    if (!response.body) {
      throw new Error('Response body is null');
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || ''; // Keep incomplete line in buffer

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const data = line.slice(6);
          if (data === '[DONE]') {
            return;
          }
          onChunk(data);
        }
      }
    }
  },
};

export interface KnowledgeBaseIndexOption {
  index_name: string;
  embedding_model: string;
  embedding_provider: string;
  recipe_name?: string | null;
  recipe_id?: number | null;
  last_completed_run_id?: string | null;
}

// Recipes API
export const recipesAPI = {
  getTypes: () => api.get('/recipes/types'),
  getKnowledgeBaseIndexes: (): Promise<AxiosResponse<KnowledgeBaseIndexOption[]>> =>
    api.get('/recipes/knowledge-base-indexes'),
  getEmbeddingModels: (): Promise<
    AxiosResponse<{
      models: { id: string; label: string; provider: string; model: string; embedding_dim?: number }[];
    }>
  > => api.get('/recipes/embedding-models'),
  getAll: (): Promise<AxiosResponse<Recipe[]>> => api.get('/recipes/'),
  getById: (id: number): Promise<AxiosResponse<Recipe>> => api.get(`/recipes/${id}`),
  create: (data: {
    name: string;
    description?: string;
    recipe_type: string;
    use_default_template: boolean;
    nodes: RecipeNode[];
    edges: RecipeEdge[];
    settings?: Record<string, unknown>;
  }): Promise<AxiosResponse<Recipe>> => api.post('/recipes/', data),
  update: (
    id: number,
    data: Partial<{
      name: string;
      description: string;
      recipe_type: string;
      use_default_template: boolean;
      nodes: RecipeNode[];
      edges: RecipeEdge[];
      settings: Record<string, unknown>;
    }>
  ): Promise<AxiosResponse<Recipe>> => api.put(`/recipes/${id}`, data),
  run: (id: number): Promise<AxiosResponse<RecipeRun>> => api.post(`/recipes/${id}/run`),
  getRuns: (id: number): Promise<AxiosResponse<RecipeRun[]>> => api.get(`/recipes/${id}/runs`),
  cancelRun: (recipeId: number, runId: string): Promise<AxiosResponse<{ run_id: string; status: string }>> =>
    api.post(`/recipes/${recipeId}/runs/${runId}/cancel`),
};

export default api;
