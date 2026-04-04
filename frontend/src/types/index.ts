// Type definitions for the application

export interface Agent {
  id: number;
  name: string;
  description: string | null;
  system_prompt: string;
  model: string;
  temperature: string;
  is_active: boolean;
  created_at: string;
  updated_at: string | null;
}

export interface Tool {
  id: number;
  name: string;
  description: string;
  tool_type: 'builtin' | 'custom';
  implementation: string | null;
  parameters: Record<string, any> | null;
  agent_id: number | null;
  created_at: string;
  updated_at: string | null;
}

export interface ChatMessage {
  id?: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp?: string;
  /** Per-assistant-message execution trace from the last /chat call (persisted in Supabase). */
  trace?: ChatTraceStep[];
}

export interface Conversation {
  id: string;
  agentId: number;
  agentName: string;
  messages: ChatMessage[];
  createdAt: string;
  updatedAt: string;
}

export interface ChatRequest {
  agent_id: number;
  messages: ChatMessage[];
  stream?: boolean;
  include_trace?: boolean;
}

export interface ChatTraceStep {
  type:
    | 'user_input'
    | 'agent_response'
    | 'tool_call'
    | 'tool_result'
    | 'system'
    | 'system_prompt'
    | 'conversation_history'
    | 'user_question'
    | 'agent_thinking'
    | 'final_response';
  content: string;
  label?: string;
  metadata?: Record<string, unknown>;
}

export interface ChatResponse {
  response: string;
  agent_id: number;
  trace?: ChatTraceStep[];
}

export type TabId = 'chat' | 'agent' | 'tool' | 'recipe' | 'admin';

export type RecipeType = 'knowledge_base';

export interface RecipeNode {
  id: string;
  tile_type: string;
  label: string;
  x: number;
  y: number;
  config: Record<string, unknown>;
}

export interface RecipeEdge {
  id: string;
  source: string;
  target: string;
}

export interface Recipe {
  id: number;
  name: string;
  description: string | null;
  recipe_type: string;
  use_default_template: boolean;
  nodes: RecipeNode[];
  edges: RecipeEdge[];
  settings: Record<string, unknown>;
  created_at: string;
  updated_at: string | null;
}

export interface RecipeRun {
  id: number;
  recipe_id: number;
  run_id: string;
  status: string;
  stage_logs: Array<Record<string, unknown>>;
  run_metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string | null;
}




