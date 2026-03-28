import React, { useEffect, useRef, useState } from 'react';
import { Plus, Play, Save } from 'lucide-react';
import type { Recipe, RecipeEdge, RecipeNode, RecipeRun } from '../types';
import { recipesAPI } from '../services/api';

const TILE_LIBRARY = [
  { tile_type: 'data_source', label: 'Data Source' },
  { tile_type: 'dataset', label: 'Dataset' },
  { tile_type: 'data_processing', label: 'Data Processing' },
  { tile_type: 'knowledge_base', label: 'Knowledge Base' },
];

const defaultKnowledgeBaseTemplate = (): { nodes: RecipeNode[]; edges: RecipeEdge[] } => {
  const n1 = `node_${crypto.randomUUID()}`;
  const n2 = `node_${crypto.randomUUID()}`;
  const n3 = `node_${crypto.randomUUID()}`;
  const n4 = `node_${crypto.randomUUID()}`;
  return {
    nodes: [
      {
        id: n1,
        tile_type: 'data_source',
        label: 'Data Source',
        x: 80,
        y: 120,
        config: { source_type: 'google_drive', drive_folder_link: '' },
      },
      {
        id: n2,
        tile_type: 'dataset',
        label: 'Dataset',
        x: 340,
        y: 120,
        config: {
          dataset_name: '',
          dataset_key: '',
          use_ocr: true,
          ocr_mode: 'pymupdf',
          ocr_endpoint: '',
          metadata_model: 'gemini-2.5-flash',
          metadata_schema_json: '{\n  "fields": []\n}',
        },
      },
      {
        id: n3,
        tile_type: 'data_processing',
        label: 'Data Processing',
        x: 600,
        y: 120,
        config: {
          embedding_provider: 'ollama',
          embedding_model: '',
          persist_in_supabase: true,
        },
      },
      {
        id: n4,
        tile_type: 'knowledge_base',
        label: 'Knowledge Base',
        x: 860,
        y: 120,
        config: {
          vector_db_endpoint: '',
          vector_db_api_key: '',
          index_name: '',
        },
      },
    ],
    edges: [
      { id: `edge_${crypto.randomUUID()}`, source: n1, target: n2 },
      { id: `edge_${crypto.randomUUID()}`, source: n2, target: n3 },
      { id: `edge_${crypto.randomUUID()}`, source: n3, target: n4 },
    ],
  };
};

const boxWidth = 220;
const boxHeight = 120;

const RecipeBuilder: React.FC = () => {
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [selectedRecipeId, setSelectedRecipeId] = useState<number | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [recipeType, setRecipeType] = useState<'knowledge_base'>('knowledge_base');
  const [useDefaultPromptOpen, setUseDefaultPromptOpen] = useState(true);
  const [nodes, setNodes] = useState<RecipeNode[]>([]);
  const [edges, setEdges] = useState<RecipeEdge[]>([]);
  const [runs, setRuns] = useState<RecipeRun[]>([]);
  const [saveMessage, setSaveMessage] = useState('');
  const [running, setRunning] = useState(false);
  const dragRef = useRef<{ nodeId: string; offsetX: number; offsetY: number } | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    void loadRecipes();
  }, []);

  const loadRecipes = async () => {
    try {
      const response = await recipesAPI.getAll();
      setRecipes(response.data);
      if (response.data.length > 0 && selectedRecipeId === null) {
        hydrateFromRecipe(response.data[0]);
      }
    } catch (error) {
      console.error('Failed to load recipes', error);
    }
  };

  const loadRuns = async (recipeId: number) => {
    try {
      const response = await recipesAPI.getRuns(recipeId);
      setRuns(response.data);
    } catch (error) {
      console.error('Failed to load runs', error);
      setRuns([]);
    }
  };

  const hydrateFromRecipe = (recipe: Recipe) => {
    setSelectedRecipeId(recipe.id);
    setName(recipe.name);
    setDescription(recipe.description || '');
    setRecipeType((recipe.recipe_type as 'knowledge_base') || 'knowledge_base');
    setNodes(recipe.nodes || []);
    setEdges(recipe.edges || []);
    setUseDefaultPromptOpen(false);
    void loadRuns(recipe.id);
  };

  const newRecipe = () => {
    setSelectedRecipeId(null);
    setName('');
    setDescription('');
    setRecipeType('knowledge_base');
    setNodes([]);
    setEdges([]);
    setRuns([]);
    setSaveMessage('');
    setUseDefaultPromptOpen(true);
  };

  const applyTemplateChoice = (useDefault: boolean) => {
    if (useDefault && recipeType === 'knowledge_base') {
      const template = defaultKnowledgeBaseTemplate();
      setNodes(template.nodes);
      setEdges(template.edges);
    } else {
      setNodes([]);
      setEdges([]);
    }
    setUseDefaultPromptOpen(false);
  };

  const addTile = (tileType: string, label: string, x = 120, y = 220) => {
    const newNode: RecipeNode = {
      id: `node_${crypto.randomUUID()}`,
      tile_type: tileType,
      label,
      x,
      y,
      config: {},
    };
    setNodes((prev) => [...prev, newNode]);
  };

  const onDragStartPalette = (event: React.DragEvent, tileType: string, label: string) => {
    event.dataTransfer.setData('application/json', JSON.stringify({ tileType, label }));
  };

  const onCanvasDrop = (event: React.DragEvent) => {
    event.preventDefault();
    const raw = event.dataTransfer.getData('application/json');
    if (!raw || !canvasRef.current) return;
    const payload = JSON.parse(raw) as { tileType: string; label: string };
    const rect = canvasRef.current.getBoundingClientRect();
    addTile(payload.tileType, payload.label, event.clientX - rect.left - 60, event.clientY - rect.top - 20);
  };

  const onNodeMouseDown = (event: React.MouseEvent, nodeId: string) => {
    if (!canvasRef.current) return;
    const node = nodes.find((n) => n.id === nodeId);
    if (!node) return;
    const rect = canvasRef.current.getBoundingClientRect();
    dragRef.current = {
      nodeId,
      offsetX: event.clientX - rect.left - node.x,
      offsetY: event.clientY - rect.top - node.y,
    };
  };

  const onCanvasMouseMove = (event: React.MouseEvent) => {
    if (!dragRef.current || !canvasRef.current) return;
    const rect = canvasRef.current.getBoundingClientRect();
    const x = event.clientX - rect.left - dragRef.current.offsetX;
    const y = event.clientY - rect.top - dragRef.current.offsetY;
    setNodes((prev) =>
      prev.map((node) => (node.id === dragRef.current?.nodeId ? { ...node, x: Math.max(0, x), y: Math.max(0, y) } : node))
    );
  };

  const stopDrag = () => {
    dragRef.current = null;
  };

  const addEdge = (source: string, target: string) => {
    if (!source || !target || source === target) return;
    const exists = edges.some((edge) => edge.source === source && edge.target === target);
    if (exists) return;
    setEdges((prev) => [...prev, { id: `edge_${crypto.randomUUID()}`, source, target }]);
  };

  const updateNodeConfig = (nodeId: string, key: string, value: string | boolean) => {
    setNodes((prev) =>
      prev.map((node) =>
        node.id === nodeId
          ? { ...node, config: { ...node.config, [key]: value } }
          : node
      )
    );
  };

  const saveRecipe = async () => {
    if (!name.trim()) {
      setSaveMessage('Recipe name is required.');
      return;
    }
    const payload = {
      name: name.trim(),
      description: description.trim(),
      recipe_type: recipeType,
      use_default_template: false,
      nodes,
      edges,
      settings: {},
    };
    try {
      if (selectedRecipeId) {
        const response = await recipesAPI.update(selectedRecipeId, payload);
        setRecipes((prev) => prev.map((item) => (item.id === response.data.id ? response.data : item)));
        setSaveMessage('Recipe updated.');
      } else {
        const response = await recipesAPI.create(payload);
        setRecipes((prev) => [response.data, ...prev]);
        setSelectedRecipeId(response.data.id);
        setSaveMessage('Recipe created.');
        void loadRuns(response.data.id);
      }
    } catch (error) {
      console.error('Failed to save recipe', error);
      setSaveMessage('Failed to save recipe.');
    }
  };

  const runRecipe = async () => {
    if (!selectedRecipeId) {
      setSaveMessage('Save recipe before running.');
      return;
    }
    setRunning(true);
    try {
      const response = await recipesAPI.run(selectedRecipeId);
      setRuns((prev) => [response.data, ...prev]);
      setSaveMessage(`Run started: ${response.data.run_id}`);
    } catch (error) {
      console.error('Failed to run recipe', error);
      setSaveMessage('Failed to start run.');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="flex-1 bg-gray-950 text-gray-100 p-4 overflow-hidden">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-xl font-semibold">Recipe Builder</h2>
        <div className="flex gap-2">
          <button onClick={newRecipe} className="px-3 py-2 rounded bg-gray-800 hover:bg-gray-700 text-sm">
            <Plus size={14} className="inline mr-2" />
            New Recipe
          </button>
          <button onClick={saveRecipe} className="px-3 py-2 rounded bg-primary-600 hover:bg-primary-500 text-sm">
            <Save size={14} className="inline mr-2" />
            Save
          </button>
          <button
            onClick={runRecipe}
            disabled={running}
            className="px-3 py-2 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-60 text-sm"
          >
            <Play size={14} className="inline mr-2" />
            Run
          </button>
        </div>
      </div>

      <div className="grid grid-cols-12 gap-4 h-[calc(100%-44px)]">
        <div className="col-span-3 bg-gray-900 border border-gray-800 rounded p-3 overflow-y-auto">
          <label className="text-xs text-gray-400">Saved Recipes</label>
          <select
            value={selectedRecipeId ?? ''}
            onChange={(event) => {
              const id = Number(event.target.value);
              const recipe = recipes.find((item) => item.id === id);
              if (recipe) hydrateFromRecipe(recipe);
            }}
            className="w-full mt-1 mb-3 bg-gray-800 border border-gray-700 rounded px-2 py-2 text-sm"
          >
            <option value="">Select recipe</option>
            {recipes.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>

          <label className="text-xs text-gray-400">Recipe Name</label>
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            className="w-full mt-1 mb-3 bg-gray-800 border border-gray-700 rounded px-2 py-2 text-sm"
            placeholder="Knowledge Base Recipe"
          />

          <label className="text-xs text-gray-400">Description</label>
          <textarea
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            className="w-full mt-1 mb-3 bg-gray-800 border border-gray-700 rounded px-2 py-2 text-sm h-20"
            placeholder="Describe this pipeline..."
          />

          <label className="text-xs text-gray-400">Recipe Type</label>
          <select
            value={recipeType}
            onChange={(event) => setRecipeType(event.target.value as 'knowledge_base')}
            className="w-full mt-1 mb-4 bg-gray-800 border border-gray-700 rounded px-2 py-2 text-sm"
          >
            <option value="knowledge_base">Knowledge Base Recipe</option>
          </select>

          <div className="text-xs text-gray-400 mb-2">Palette (Drag to canvas)</div>
          <div className="space-y-2">
            {TILE_LIBRARY.map((tile) => (
              <div
                key={tile.tile_type}
                draggable
                onDragStart={(event) => onDragStartPalette(event, tile.tile_type, tile.label)}
                className="cursor-grab rounded border border-gray-700 bg-gray-800 px-2 py-2 text-sm"
              >
                {tile.label}
              </div>
            ))}
          </div>

          <div className="mt-4 text-xs text-gray-400">Run Logs</div>
          <div className="mt-2 space-y-2 max-h-40 overflow-auto">
            {runs.map((run) => (
              <div key={run.id} className="rounded border border-gray-700 bg-gray-800 p-2 text-xs">
                <div className="font-medium">{run.run_id}</div>
                <div className="text-gray-400">{run.status}</div>
              </div>
            ))}
          </div>
          {saveMessage ? <p className="text-xs mt-3 text-gray-300">{saveMessage}</p> : null}
        </div>

        <div className="col-span-9 bg-gray-900 border border-gray-800 rounded p-2 relative overflow-hidden">
          {useDefaultPromptOpen ? (
            <div className="absolute inset-0 z-10 bg-black/50 flex items-center justify-center">
              <div className="bg-gray-900 border border-gray-700 rounded p-4 w-[420px]">
                <h3 className="font-semibold mb-2">Use default template?</h3>
                <p className="text-sm text-gray-300 mb-4">
                  Start with a pre-built Knowledge Base pipeline (Data Source → Dataset → Data Processing → Knowledge Base).
                </p>
                <div className="flex gap-2 justify-end">
                  <button onClick={() => applyTemplateChoice(false)} className="px-3 py-2 rounded bg-gray-700 text-sm">
                    No, start empty
                  </button>
                  <button onClick={() => applyTemplateChoice(true)} className="px-3 py-2 rounded bg-primary-600 text-sm">
                    Yes, use template
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          <div
            ref={canvasRef}
            onDragOver={(event) => event.preventDefault()}
            onDrop={onCanvasDrop}
            onMouseMove={onCanvasMouseMove}
            onMouseUp={stopDrag}
            onMouseLeave={stopDrag}
            className="relative w-full h-full rounded bg-gray-950"
          >
            <svg className="absolute inset-0 w-full h-full pointer-events-none">
              {edges.map((edge) => {
                const source = nodes.find((node) => node.id === edge.source);
                const target = nodes.find((node) => node.id === edge.target);
                if (!source || !target) return null;
                const x1 = source.x + boxWidth;
                const y1 = source.y + boxHeight / 2;
                const x2 = target.x;
                const y2 = target.y + boxHeight / 2;
                return (
                  <path
                    key={edge.id}
                    d={`M ${x1} ${y1} C ${x1 + 60} ${y1}, ${x2 - 60} ${y2}, ${x2} ${y2}`}
                    stroke="#7c83ff"
                    fill="none"
                    strokeWidth="2"
                  />
                );
              })}
            </svg>

            {nodes.map((node) => (
              <div
                key={node.id}
                style={{ left: node.x, top: node.y, width: boxWidth, minHeight: boxHeight }}
                className="absolute rounded border border-gray-700 bg-gray-900 p-2 shadow-lg"
              >
                <div
                  onMouseDown={(event) => onNodeMouseDown(event, node.id)}
                  className="text-sm font-semibold cursor-move border-b border-gray-700 pb-1 mb-2"
                >
                  {node.label}
                </div>
                <div className="space-y-1">
                  {node.tile_type === 'data_source' ? (
                    <input
                      value={String(node.config.drive_folder_link || '')}
                      onChange={(event) => updateNodeConfig(node.id, 'drive_folder_link', event.target.value)}
                      className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                      placeholder="Google Drive folder link"
                    />
                  ) : null}

                  {node.tile_type === 'dataset' ? (
                    <>
                      <input
                        value={String(node.config.dataset_name || '')}
                        onChange={(event) => updateNodeConfig(node.id, 'dataset_name', event.target.value)}
                        className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                        placeholder="Dataset name"
                      />
                      <select
                        value={String(node.config.ocr_mode || 'pymupdf')}
                        onChange={(event) => updateNodeConfig(node.id, 'ocr_mode', event.target.value)}
                        className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                      >
                        <option value="pymupdf">PyMuPDF OCR/Text</option>
                        <option value="endpoint">OCR Endpoint</option>
                      </select>
                      {String(node.config.ocr_mode || 'pymupdf') === 'endpoint' ? (
                        <input
                          value={String(node.config.ocr_endpoint || '')}
                          onChange={(event) => updateNodeConfig(node.id, 'ocr_endpoint', event.target.value)}
                          className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                          placeholder="OCR endpoint URL"
                        />
                      ) : null}
                    </>
                  ) : null}

                  {node.tile_type === 'data_processing' ? (
                    <select
                      value={String(node.config.embedding_provider || 'ollama')}
                      onChange={(event) => updateNodeConfig(node.id, 'embedding_provider', event.target.value)}
                      className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                    >
                      <option value="ollama">Ollama</option>
                      <option value="google">Google</option>
                      <option value="aws">AWS</option>
                    </select>
                  ) : null}

                  {node.tile_type === 'knowledge_base' ? (
                    <>
                      <input
                        value={String(node.config.vector_db_endpoint || '')}
                        onChange={(event) => updateNodeConfig(node.id, 'vector_db_endpoint', event.target.value)}
                        className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                        placeholder="Vector DB endpoint"
                      />
                      <input
                        value={String(node.config.index_name || '')}
                        onChange={(event) => updateNodeConfig(node.id, 'index_name', event.target.value)}
                        className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                        placeholder="Index name"
                      />
                    </>
                  ) : null}
                </div>
                <div className="mt-2">
                  <select
                    defaultValue=""
                    onChange={(event) => addEdge(node.id, event.target.value)}
                    className="w-full bg-gray-800 border border-gray-700 rounded px-1 py-1 text-xs"
                  >
                    <option value="">Connect to...</option>
                    {nodes
                      .filter((candidate) => candidate.id !== node.id)
                      .map((candidate) => (
                        <option key={candidate.id} value={candidate.id}>
                          {candidate.label}
                        </option>
                      ))}
                  </select>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};

export default RecipeBuilder;
