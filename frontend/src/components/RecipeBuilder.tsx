/**
 * RecipeBuilder — Production-level no-code pipeline editor.
 *
 * Canvas interactions:
 *   • Drag background     → pan
 *   • Scroll wheel        → zoom toward cursor
 *   • Drag tile header    → move tile
 *   • Click tile body     → open config modal
 *   • Click output port ● → enter connecting mode, then click input port ● to wire
 *   • Click an edge       → delete it
 *   • ✕ on tile           → delete tile + its edges
 */
import React, { useEffect, useRef, useState } from 'react';
import {
  Plus, Play, Save, Database, Cloud, Cpu, BookOpen, X, Hash,
} from 'lucide-react';
import type { Recipe, RecipeEdge, RecipeNode, RecipeRun } from '../types';
import { recipesAPI } from '../services/api';

// ── Tile geometry ─────────────────────────────────────────────────────────────
const TW = 164;   // tile width  (px, canvas coords)
const TH = 78;    // tile height
const PR = 7;     // port radius

type TTile = 'data_source' | 'dataset' | 'data_processing' | 'knowledge_base';

// ── Per-tile visual config ────────────────────────────────────────────────────
const TILE_META: Record<TTile, {
  label: string;
  Icon: React.ElementType;
  accent: string;
  bg: string;
  border: string;
  sub: (c: Record<string, unknown>) => string;
}> = {
  data_source: {
    label: 'Data Source', Icon: Cloud,
    accent: '#818cf8', bg: 'rgba(30,27,75,.94)', border: '#4f46e5',
    sub: (c) => c.drive_folder_link ? '✓ Drive linked' : 'Configure source',
  },
  dataset: {
    label: 'Dataset', Icon: Database,
    accent: '#34d399', bg: 'rgba(2,44,34,.94)', border: '#059669',
    sub: (c) => String(c.dataset_name || 'Configure dataset'),
  },
  data_processing: {
    label: 'Data Processing', Icon: Cpu,
    accent: '#fbbf24', bg: 'rgba(28,25,23,.94)', border: '#d97706',
    sub: (c) => `Embeddings · ${c.embedding_provider || 'ollama'}`,
  },
  knowledge_base: {
    label: 'Knowledge Base', Icon: BookOpen,
    accent: '#f472b6', bg: 'rgba(31,10,26,.94)', border: '#be185d',
    sub: (c) => c.index_name ? `Index: ${c.index_name}` : 'Configure KB',
  },
};

const PALETTE: { tile_type: TTile; label: string }[] = [
  { tile_type: 'data_source', label: 'Data Source' },
  { tile_type: 'dataset', label: 'Dataset' },
  { tile_type: 'data_processing', label: 'Data Processing' },
  { tile_type: 'knowledge_base', label: 'Knowledge Base' },
];

// ── Default Knowledge-Base template ──────────────────────────────────────────
const mkTemplate = (): { nodes: RecipeNode[]; edges: RecipeEdge[] } => {
  const ids = [0, 1, 2, 3].map(() => `node_${crypto.randomUUID()}`);
  const gap = TW + 90;
  return {
    nodes: [
      { id: ids[0], tile_type: 'data_source',    label: 'Data Source',    x: 60, y: 180, config: { source_type: 'google_drive', drive_folder_link: '' } },
      { id: ids[1], tile_type: 'dataset',         label: 'Dataset',        x: 60 + gap,     y: 180, config: { dataset_name: '', ocr_mode: 'pymupdf', ocr_endpoint: '', metadata_model: 'gemini-2.5-flash', metadata_schema_json: '{\n  "fields": []\n}' } },
      { id: ids[2], tile_type: 'data_processing', label: 'Data Processing',x: 60 + gap * 2, y: 180, config: { embedding_provider: 'ollama', embedding_model: '', persist_in_supabase: true } },
      { id: ids[3], tile_type: 'knowledge_base',  label: 'Knowledge Base', x: 60 + gap * 3, y: 180, config: { vector_db_endpoint: '', vector_db_api_key: '', index_name: '' } },
    ],
    edges: [
      { id: `edge_${crypto.randomUUID()}`, source: ids[0], target: ids[1] },
      { id: `edge_${crypto.randomUUID()}`, source: ids[1], target: ids[2] },
      { id: `edge_${crypto.randomUUID()}`, source: ids[2], target: ids[3] },
    ],
  };
};

// ═══════════════════════════════════════════════════════════════════════════════
// Config Modal
// ═══════════════════════════════════════════════════════════════════════════════
interface ModalProps {
  node: RecipeNode;
  onClose: () => void;
  onSave: (nodeId: string, cfg: Record<string, unknown>) => void;
}

type TestStatus =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'success'; fileCount: number; cappedCount: number; preview: string[]; authMethod?: string }
  | { state: 'error'; message: string };

const SOURCE_TYPES = [
  { id: 'google_drive', label: 'Google Drive', available: true },
  { id: 'aws_s3',       label: 'AWS S3',        available: false },
  { id: 'gcp_storage',  label: 'Google Cloud Storage', available: false },
  { id: 'dropbox',      label: 'Dropbox',       available: false },
  { id: 'onedrive',     label: 'OneDrive',      available: false },
];

const ConfigModal: React.FC<ModalProps> = ({ node, onClose, onSave }) => {
  const m = TILE_META[node.tile_type as TTile];
  const [cfg, setCfg] = useState<Record<string, unknown>>({ ...node.config });
  const set = (k: string, v: unknown) => setCfg((p) => ({ ...p, [k]: v }));

  // Data Source — test connection state
  const [testStatus, setTestStatus] = useState<TestStatus>({ state: 'idle' });

  const runTestConnection = async () => {
    const url   = String(cfg.drive_folder_link ?? '').trim();
    const maxDocs = cfg.max_documents ? Number(cfg.max_documents) : undefined;
    if (!url) { setTestStatus({ state: 'error', message: 'Please enter a Drive folder URL first.' }); return; }
    setTestStatus({ state: 'loading' });
    try {
      const res = await fetch('/api/v1/recipes/test-datasource', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ source_type: 'google_drive', drive_url: url, max_documents: maxDocs }),
      });
      const data = await res.json();
      if (data.success) {
        setTestStatus({ state: 'success', fileCount: data.file_count, cappedCount: data.capped_count, preview: data.preview ?? [], authMethod: data.auth_method });
      } else {
        setTestStatus({ state: 'error', message: data.error ?? 'Unknown error from server.' });
      }
    } catch (err) {
      setTestStatus({ state: 'error', message: `Network error: ${String(err)}` });
    }
  };

  const Field = ({ label, k, ph, type = 'text', hint }: { label: string; k: string; ph?: string; type?: string; hint?: string }) => (
    <div>
      <label className="block text-xs font-medium text-gray-400 mb-1.5">{label}</label>
      <input
        type={type}
        value={String(cfg[k] ?? '')}
        onChange={(e) => set(k, e.target.value)}
        placeholder={ph}
        className="w-full bg-gray-800/80 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-100 focus:outline-none focus:ring-1 focus:ring-indigo-500 placeholder-gray-600 transition"
      />
      {hint && <p className="text-xs text-gray-500 mt-1">{hint}</p>}
    </div>
  );

  const Sel = ({ label, k, opts, hint }: { label: string; k: string; opts: { v: string; l: string }[]; hint?: string }) => (
    <div>
      <label className="block text-xs font-medium text-gray-400 mb-1.5">{label}</label>
      <select
        value={String(cfg[k] ?? opts[0]?.v ?? '')}
        onChange={(e) => set(k, e.target.value)}
        className="w-full bg-gray-800/80 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-100 focus:outline-none focus:ring-1 focus:ring-indigo-500"
      >
        {opts.map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}
      </select>
      {hint && <p className="text-xs text-gray-500 mt-1">{hint}</p>}
    </div>
  );

  const Toggle = ({ label, k, hint }: { label: string; k: string; hint?: string }) => (
    <div className="flex items-center justify-between py-1">
      <div>
        <span className="text-sm text-gray-200">{label}</span>
        {hint && <p className="text-xs text-gray-500">{hint}</p>}
      </div>
      <button
        onClick={() => set(k, !cfg[k])}
        className={`relative inline-flex w-10 h-5 rounded-full transition-colors ${cfg[k] ? 'bg-indigo-600' : 'bg-gray-700'}`}
      >
        <span className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow transition-transform ${cfg[k] ? 'translate-x-5' : 'translate-x-0'}`} />
      </button>
    </div>
  );

  const TA = ({ label, k, ph, hint }: { label: string; k: string; ph?: string; hint?: string }) => (
    <div>
      <label className="block text-xs font-medium text-gray-400 mb-1.5">{label}</label>
      <textarea
        value={String(cfg[k] ?? '')}
        onChange={(e) => set(k, e.target.value)}
        placeholder={ph}
        rows={4}
        className="w-full bg-gray-800/80 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-100 focus:outline-none focus:ring-1 focus:ring-indigo-500 placeholder-gray-600 font-mono resize-none"
      />
      {hint && <p className="text-xs text-gray-500 mt-1">{hint}</p>}
    </div>
  );

  const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div className="border-t border-gray-800 pt-4 mt-2 space-y-3">
      <p className="text-[10px] font-bold text-gray-500 uppercase tracking-widest">{title}</p>
      {children}
    </div>
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/65 backdrop-blur-sm" onClick={onClose} />
      <div className="relative bg-gray-900 border border-gray-700/80 rounded-2xl w-[520px] max-h-[85vh] flex flex-col shadow-2xl shadow-black/70 animate-in fade-in zoom-in-95">
        {/* Header */}
        <div
          className="flex items-center gap-3 px-5 py-4 border-b border-gray-800 rounded-t-2xl"
          style={{ borderLeftColor: m.accent, borderLeftWidth: 4 }}
        >
          <div className="w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0" style={{ background: m.bg, border: `1px solid ${m.border}` }}>
            <m.Icon size={17} style={{ color: m.accent }} />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="font-semibold text-gray-100 text-sm">{m.label}</h3>
            <p className="text-xs text-gray-500">Configure this pipeline stage</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-gray-800 text-gray-500 hover:text-gray-200 transition">
            <X size={16} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-3">
          {node.tile_type === 'data_source' && (
            <div className="space-y-4">
              {/* ── Source Type ─────────────────────────────────────────────── */}
              <div>
                <label className="block text-xs font-medium text-gray-400 mb-1.5">Source Type</label>
                <div className="grid grid-cols-1 gap-2">
                  {SOURCE_TYPES.map((src) => {
                    const active = String(cfg.source_type ?? 'google_drive') === src.id;
                    return (
                      <button
                        key={src.id}
                        disabled={!src.available}
                        onClick={() => { if (src.available) { set('source_type', src.id); setTestStatus({ state: 'idle' }); } }}
                        className={[
                          'flex items-center gap-3 px-3.5 py-2.5 rounded-xl border text-sm transition text-left',
                          active
                            ? 'border-indigo-600/70 bg-indigo-900/25 text-gray-100'
                            : src.available
                              ? 'border-gray-700 bg-gray-800/50 text-gray-300 hover:border-gray-600'
                              : 'border-gray-800 bg-gray-900/30 text-gray-600 cursor-not-allowed opacity-60',
                        ].join(' ')}
                      >
                        <span className={`w-2 h-2 rounded-full flex-shrink-0 ${active ? 'bg-indigo-500' : src.available ? 'bg-gray-600' : 'bg-gray-700'}`} />
                        <span className="flex-1 font-medium">{src.label}</span>
                        {!src.available && (
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-600 border border-gray-700 rounded px-1.5 py-0.5">
                            Soon
                          </span>
                        )}
                        {active && src.available && (
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-indigo-400">Selected</span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* ── Google Drive fields (shown when source_type = google_drive) ─ */}
              {String(cfg.source_type ?? 'google_drive') === 'google_drive' && (
                <>
                  {/* Folder URL */}
                  <div>
                    <label className="block text-xs font-medium text-gray-400 mb-1.5">Google Drive Folder URL</label>
                    <input
                      type="text"
                      value={String(cfg.drive_folder_link ?? '')}
                      onChange={(e) => { set('drive_folder_link', e.target.value); setTestStatus({ state: 'idle' }); }}
                      placeholder="https://drive.google.com/drive/folders/..."
                      className="w-full bg-gray-800/80 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-100 focus:outline-none focus:ring-1 focus:ring-indigo-500 placeholder-gray-600 transition"
                    />
                    <p className="text-xs text-gray-500 mt-1">
                      Set sharing to "Anyone with the link can view". Supported: .pdf, .doc, .docx, .xlsx, .xls, Google Sheets &amp; Docs.
                    </p>
                  </div>

                  {/* Max Documents */}
                  <div>
                    <label className="block text-xs font-medium text-gray-400 mb-1.5">Max Documents</label>
                    <input
                      type="number"
                      min={1}
                      value={String(cfg.max_documents ?? '')}
                      onChange={(e) => { set('max_documents', e.target.value === '' ? undefined : parseInt(e.target.value, 10)); }}
                      placeholder="Leave blank for all documents"
                      className="w-full bg-gray-800/80 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-100 focus:outline-none focus:ring-1 focus:ring-indigo-500 placeholder-gray-600 transition"
                    />
                    <p className="text-xs text-gray-500 mt-1">
                      Limit ingestion to the first N documents (e.g. 5 for a quick test run).
                    </p>
                  </div>

                  {/* Test Connection */}
                  <div className="border-t border-gray-800 pt-3">
                    <div className="flex items-center gap-3">
                      <button
                        onClick={runTestConnection}
                        disabled={testStatus.state === 'loading'}
                        className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium bg-gray-800 border border-gray-700 text-gray-200 hover:bg-gray-700 hover:border-gray-600 transition disabled:opacity-50 disabled:cursor-wait"
                      >
                        {testStatus.state === 'loading' ? (
                          <>
                            <svg className="animate-spin w-3.5 h-3.5 text-indigo-400" viewBox="0 0 24 24" fill="none">
                              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8z"/>
                            </svg>
                            Testing…
                          </>
                        ) : (
                          <>
                            <svg className="w-3.5 h-3.5 text-indigo-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z"/>
                            </svg>
                            Test Connection
                          </>
                        )}
                      </button>
                      <p className="text-xs text-gray-500">Verifies access and counts supported files.</p>
                    </div>

                    {/* Success result */}
                    {testStatus.state === 'success' && (() => {
                      const isApiKey   = testStatus.authMethod === 'api_key';
                      const zeroApiKey = isApiKey && testStatus.fileCount === 0;
                      return (
                        <div className={`mt-3 rounded-xl border px-4 py-3 space-y-2 ${zeroApiKey ? 'border-amber-700/50 bg-amber-900/15' : 'border-emerald-700/50 bg-emerald-900/20'}`}>
                          <div className="flex items-center gap-2 flex-wrap">
                            {zeroApiKey ? (
                              <svg className="w-4 h-4 text-amber-400 flex-shrink-0" viewBox="0 0 20 20" fill="currentColor">
                                <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd"/>
                              </svg>
                            ) : (
                              <svg className="w-4 h-4 text-emerald-400 flex-shrink-0" viewBox="0 0 20 20" fill="currentColor">
                                <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414L8.414 15l-4.121-4.121a1 1 0 011.414-1.415L8.414 12.17l7.879-7.878a1 1 0 011.414 0z" clipRule="evenodd"/>
                              </svg>
                            )}
                            <span className={`text-sm font-semibold ${zeroApiKey ? 'text-amber-300' : 'text-emerald-300'}`}>
                              {zeroApiKey ? 'Connected — but 0 files visible' : 'Connection successful'}
                            </span>
                            {/* Auth method badge */}
                            <span className={`ml-auto text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                              isApiKey
                                ? 'border-gray-600 text-gray-500'
                                : 'border-indigo-700/60 text-indigo-400 bg-indigo-900/30'
                            }`}>
                              {isApiKey ? 'API Key' : 'Service Account'}
                            </span>
                          </div>

                          {zeroApiKey ? (
                            <div className="space-y-1.5">
                              <p className="text-xs text-amber-400/90 leading-relaxed">
                                The folder is reachable, but the Google Drive API returns no files when using only an API key for
                                <strong> "Anyone with link"</strong> shared folders.
                              </p>
                              <p className="text-xs text-amber-400/70 leading-relaxed">
                                To list and read files you need a <strong>Service Account</strong>:
                              </p>
                              <ol className="text-xs text-gray-400 space-y-0.5 list-decimal list-inside">
                                <li>GCP Console → IAM → Service Accounts → Create → Add Key (JSON)</li>
                                <li>Save the JSON file to <code className="text-indigo-400">backend/credentials/google-sa.json</code></li>
                                <li>Add <code className="text-indigo-400">GOOGLE_SERVICE_ACCOUNT_FILE=credentials/google-sa.json</code> to <code className="text-indigo-400">backend/.env</code></li>
                                <li>Share the Drive folder with the service account email (Viewer)</li>
                                <li>Restart the backend and test again</li>
                              </ol>
                            </div>
                          ) : (
                            <>
                              <p className="text-xs text-emerald-400/80">
                                {testStatus.fileCount} supported document{testStatus.fileCount !== 1 ? 's' : ''} found
                                {cfg.max_documents && testStatus.cappedCount < testStatus.fileCount
                                  ? ` — capped to ${testStatus.cappedCount} by Max Documents setting`
                                  : ''}.
                              </p>
                              {testStatus.preview.length > 0 && (
                                <ul className="space-y-0.5">
                                  {testStatus.preview.map((name, i) => (
                                    <li key={i} className="text-xs text-gray-400 flex items-center gap-1.5">
                                      <span className="w-1 h-1 rounded-full bg-gray-600 flex-shrink-0" />
                                      {name}
                                    </li>
                                  ))}
                                  {testStatus.fileCount > testStatus.preview.length && (
                                    <li className="text-xs text-gray-500 italic">
                                      +{testStatus.fileCount - testStatus.preview.length} more…
                                    </li>
                                  )}
                                </ul>
                              )}
                            </>
                          )}
                        </div>
                      );
                    })()}

                    {/* Error result */}
                    {testStatus.state === 'error' && (
                      <div className="mt-3 rounded-xl border border-red-700/50 bg-red-900/20 px-4 py-3 flex gap-2.5">
                        <svg className="w-4 h-4 text-red-400 flex-shrink-0 mt-0.5" viewBox="0 0 20 20" fill="currentColor">
                          <path fillRule="evenodd" d="M18 10A8 8 0 11 2 10a8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd"/>
                        </svg>
                        <p className="text-xs text-red-300 leading-relaxed">{testStatus.message}</p>
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          )}

          {node.tile_type === 'dataset' && (<>
            <Field label="Dataset Name" k="dataset_name" ph="my-knowledge-base" hint="Displayed on the tile after saving." />
            <Section title="OCR / Text Extraction">
              <Sel
                label="OCR Mode" k="ocr_mode"
                opts={[{ v: 'pymupdf', l: 'PyMuPDF (fast, open-source)' }, { v: 'endpoint', l: 'Custom OCR Endpoint' }]}
              />
              {String(cfg.ocr_mode ?? 'pymupdf') === 'endpoint' && (
                <Field label="OCR Endpoint URL" k="ocr_endpoint" ph="https://api.ocr-service.com/extract" />
              )}
            </Section>
            <Section title="Metadata Extraction (LLM)">
              <Sel
                label="LLM Model" k="metadata_model"
                opts={[
                  { v: 'gemini-2.5-flash', l: 'Gemini 2.5 Flash (Google)' },
                  { v: 'gemini-2.0-pro',   l: 'Gemini 2.0 Pro (Google)' },
                  { v: 'gpt-4o',           l: 'GPT-4o (OpenAI)' },
                  { v: 'claude-3-5-sonnet',l: 'Claude 3.5 Sonnet (Anthropic)' },
                ]}
                hint="Extracts structured metadata from each document."
              />
              <TA
                label="Metadata Schema (JSON)" k="metadata_schema_json"
                ph={'{\n  "fields": [\n    { "name": "title", "type": "string" }\n  ]\n}'}
                hint="Leave empty to let the model auto-detect entities."
              />
            </Section>
          </>)}

          {node.tile_type === 'data_processing' && (<>
            <Sel
              label="Embedding Provider" k="embedding_provider"
              opts={[
                { v: 'ollama',  l: 'Ollama (local)' },
                { v: 'google',  l: 'Google Cloud (Vertex AI)' },
                { v: 'aws',     l: 'AWS Bedrock' },
                { v: 'openai',  l: 'OpenAI' },
              ]}
            />
            <Field
              label="Embedding Model" k="embedding_model"
              ph="e.g. mxbai-embed-large, text-embedding-004"
              hint="Leave blank to use the provider default."
            />
            <Section title="Storage">
              <Toggle label="Store chunks in Supabase" k="persist_in_supabase" hint="Saves each chunk + embedding for auditing." />
            </Section>
          </>)}

          {node.tile_type === 'knowledge_base' && (<>
            <Field
              label="Vector DB Endpoint" k="vector_db_endpoint"
              ph="https://xxxx-xxxx.aws.cloud.qdrant.io"
              hint="Your Qdrant Cloud cluster URL or any Qdrant-compatible endpoint."
            />
            <Field
              label="Vector DB API Key" k="vector_db_api_key" type="password"
              ph="••••••••••••"
              hint="API key for authenticating with Qdrant Cloud."
            />
            <Field
              label="Index / Collection Name" k="index_name"
              ph="my-knowledge-base-v1"
              hint='This name will be selectable in the "Create Tool" tab when adding a Knowledge Base.'
            />
          </>)}
        </div>

        {/* Footer */}
        <div className="flex gap-2 justify-end px-5 py-4 border-t border-gray-800 rounded-b-2xl">
          <button onClick={onClose} className="px-4 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-sm text-gray-300 transition">
            Cancel
          </button>
          <button
            onClick={() => { onSave(node.id, cfg); onClose(); }}
            className="px-4 py-1.5 rounded-lg text-sm font-semibold text-white transition"
            style={{ background: m.accent }}
          >
            Apply Changes
          </button>
        </div>
      </div>
    </div>
  );
};

// ═══════════════════════════════════════════════════════════════════════════════
// Main RecipeBuilder
// ═══════════════════════════════════════════════════════════════════════════════
const RecipeBuilder: React.FC = () => {
  // ── Recipe state ──────────────────────────────────────────────────────────
  const [recipes, setRecipes]           = useState<Recipe[]>([]);
  const [selectedId, setSelectedId]     = useState<number | null>(null);
  const [name, setName]                 = useState('');
  const [description, setDescription]  = useState('');
  const [recipeType, setRecipeType]     = useState<'knowledge_base'>('knowledge_base');
  const [nodes, setNodes]               = useState<RecipeNode[]>([]);
  const [edges, setEdges]               = useState<RecipeEdge[]>([]);
  const [runs, setRuns]                 = useState<RecipeRun[]>([]);
  const [msg, setMsg]                   = useState('');
  const [running, setRunning]           = useState(false);
  // 'type'     → user picks recipe type
  // 'template' → user picks template vs empty canvas
  // null       → canvas active (editing)
  const [onboardStep, setOnboardStep]   = useState<'type' | 'template' | null>('type');

  // ── Canvas state ──────────────────────────────────────────────────────────
  const [zoom, setZoom]               = useState(1);
  const [pan, setPan]                 = useState({ x: 0, y: 0 });
  const [editNode, setEditNode]       = useState<RecipeNode | null>(null);
  const [connectFrom, setConnectFrom] = useState<string | null>(null);
  const [connectMouse, setConnectMouse] = useState({ x: 0, y: 0 });
  const [hoveredEdge, setHoveredEdge] = useState<string | null>(null);

  // ── Stable refs ───────────────────────────────────────────────────────────
  const viewRef      = useRef<HTMLDivElement>(null);
  const panRef       = useRef(pan);
  const zoomRef      = useRef(zoom);
  const dragRef      = useRef<{
    kind: 'node'; nodeId: string; ox: number; oy: number;
  } | {
    kind: 'pan'; sx: number; sy: number; spx: number; spy: number;
  } | null>(null);
  const clickStart   = useRef<{ x: number; y: number } | null>(null);
  const wasDrag      = useRef(false);

  useEffect(() => { panRef.current  = pan;  }, [pan]);
  useEffect(() => { zoomRef.current = zoom; }, [zoom]);

  // ── Coordinate helpers ────────────────────────────────────────────────────
  const toCanvas = (sx: number, sy: number) => {
    if (!viewRef.current) return { x: 0, y: 0 };
    const r = viewRef.current.getBoundingClientRect();
    return {
      x: (sx - r.left - panRef.current.x) / zoomRef.current,
      y: (sy - r.top  - panRef.current.y) / zoomRef.current,
    };
  };

  // ── Load recipes on mount ─────────────────────────────────────────────────
  useEffect(() => { void loadRecipes(); }, []);

  const loadRecipes = async () => {
    try {
      const res = await recipesAPI.getAll();
      setRecipes(res.data);
      if (res.data.length > 0) hydrateFromRecipe(res.data[0]);
    } catch (e) { console.error('loadRecipes', e); }
  };

  const loadRuns = async (id: number) => {
    try { const res = await recipesAPI.getRuns(id); setRuns(res.data); }
    catch { setRuns([]); }
  };

  const hydrateFromRecipe = (r: Recipe) => {
    setSelectedId(r.id);
    setName(r.name);
    setDescription(r.description || '');
    setRecipeType((r.recipe_type as 'knowledge_base') || 'knowledge_base');
    setNodes(r.nodes || []);
    setEdges(r.edges || []);
    setOnboardStep(null);
    void loadRuns(r.id);
  };

  const newRecipe = () => {
    setSelectedId(null); setName(''); setDescription('');
    setRecipeType('knowledge_base');
    setNodes([]); setEdges([]); setRuns([]); setMsg('');
    setOnboardStep('type');
    setPan({ x: 0, y: 0 }); setZoom(1);
    setConnectFrom(null);
  };

  const applyTemplate = (use: boolean) => {
    if (use && recipeType === 'knowledge_base') {
      const t = mkTemplate(); setNodes(t.nodes); setEdges(t.edges);
    } else { setNodes([]); setEdges([]); }
    setOnboardStep(null);
  };

  // ── Save / Run ────────────────────────────────────────────────────────────
  const saveRecipe = async () => {
    if (!name.trim()) { setMsg('Recipe name is required.'); return; }
    const payload = {
      name: name.trim(), description: description.trim(),
      recipe_type: recipeType, use_default_template: false,
      nodes, edges, settings: {},
    };
    try {
      if (selectedId) {
        const res = await recipesAPI.update(selectedId, payload);
        setRecipes((p) => p.map((r) => (r.id === res.data.id ? res.data : r)));
        setMsg('Saved ✓');
      } else {
        const res = await recipesAPI.create(payload);
        setRecipes((p) => [res.data, ...p]);
        setSelectedId(res.data.id);
        void loadRuns(res.data.id);
        setMsg('Created ✓');
      }
    } catch { setMsg('Failed to save.'); }
  };

  const runRecipe = async () => {
    if (!selectedId) { setMsg('Save before running.'); return; }
    setRunning(true);
    try {
      const res = await recipesAPI.run(selectedId);
      setRuns((p) => [res.data, ...p]);
      setMsg(`Run started ✓`);
    } catch { setMsg('Failed to start run.'); }
    finally { setRunning(false); }
  };

  // ── Node helpers ──────────────────────────────────────────────────────────
  const addTile = (tileType: string, label: string, x: number, y: number) =>
    setNodes((p) => [...p, { id: `node_${crypto.randomUUID()}`, tile_type: tileType, label, x, y, config: {} }]);

  const delNode = (nodeId: string) => {
    setNodes((p) => p.filter((n) => n.id !== nodeId));
    setEdges((p) => p.filter((e) => e.source !== nodeId && e.target !== nodeId));
    if (connectFrom === nodeId) setConnectFrom(null);
  };

  const updateConfig = (nodeId: string, cfg: Record<string, unknown>) =>
    setNodes((p) => p.map((n) => (n.id === nodeId ? { ...n, config: cfg } : n)));

  // ── Edge helpers ──────────────────────────────────────────────────────────
  const addEdge = (src: string, tgt: string) => {
    if (!src || !tgt || src === tgt) return;
    if (edges.some((e) => e.source === src && e.target === tgt)) return;
    setEdges((p) => [...p, { id: `edge_${crypto.randomUUID()}`, source: src, target: tgt }]);
  };

  const delEdge = (edgeId: string) => setEdges((p) => p.filter((e) => e.id !== edgeId));

  // ── Zoom (wheel) ──────────────────────────────────────────────────────────
  useEffect(() => {
    const el = viewRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const factor  = e.deltaY > 0 ? 0.9 : 1.1;
      const newZ    = Math.min(Math.max(zoomRef.current * factor, 0.2), 2.5);
      const r       = el.getBoundingClientRect();
      const cx      = e.clientX - r.left;
      const cy      = e.clientY - r.top;
      const cxC     = (cx - panRef.current.x) / zoomRef.current;
      const cyC     = (cy - panRef.current.y) / zoomRef.current;
      setPan({ x: cx - cxC * newZ, y: cy - cyC * newZ });
      setZoom(newZ);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);

  // ── Document-level drag/pan handlers ─────────────────────────────────────
  // Using document listeners instead of React onMouseMove so the mouse can
  // never "escape" the viewport mid-drag (the #1 cause of broken drag UX).
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      const d = dragRef.current;
      if (!d) return;

      if (d.kind === 'pan') {
        const newPan = { x: d.spx + e.clientX - d.sx, y: d.spy + e.clientY - d.sy };
        panRef.current = newPan;          // keep ref in sync immediately
        setPan(newPan);
      } else if (d.kind === 'node') {
        if (!viewRef.current) return;
        const r   = viewRef.current.getBoundingClientRect();
        const cx  = (e.clientX - r.left - panRef.current.x) / zoomRef.current;
        const cy  = (e.clientY - r.top  - panRef.current.y) / zoomRef.current;
        wasDrag.current = true;
        setNodes((p) =>
          p.map((n) =>
            n.id === d.nodeId
              ? { ...n, x: Math.max(0, cx - d.ox), y: Math.max(0, cy - d.oy) }
              : n
          )
        );
      }
    };

    const onUp = () => { dragRef.current = null; };

    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup',  onUp);
    return () => {
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup',  onUp);
    };
  }, []); // empty deps — everything reads from stable refs

  /** Background mousedown → start pan */
  const handleViewportDown = (e: React.MouseEvent) => {
    if (connectFrom) { setConnectFrom(null); return; }
    dragRef.current = {
      kind: 'pan',
      sx: e.clientX, sy: e.clientY,
      spx: panRef.current.x, spy: panRef.current.y,
    };
    e.preventDefault();
  };

  /** Tile mousedown → start node drag */
  const handleNodeDown = (e: React.MouseEvent, node: RecipeNode) => {
    e.stopPropagation();
    if (connectFrom) { setConnectFrom(null); return; }
    clickStart.current = { x: e.clientX, y: e.clientY };
    wasDrag.current    = false;
    if (!viewRef.current) return;
    const r = viewRef.current.getBoundingClientRect();
    dragRef.current = {
      kind: 'node', nodeId: node.id,
      ox: (e.clientX - r.left - panRef.current.x) / zoomRef.current - node.x,
      oy: (e.clientY - r.top  - panRef.current.y) / zoomRef.current - node.y,
    };
    e.preventDefault();
  };

  /** Tile mouseup — open config modal if it was a click (not a drag) */
  const handleNodeUp = (e: React.MouseEvent, node: RecipeNode) => {
    if (!wasDrag.current && clickStart.current) {
      const dx = Math.abs(e.clientX - clickStart.current.x);
      const dy = Math.abs(e.clientY - clickStart.current.y);
      if (dx < 5 && dy < 5) setEditNode(node);
    }
    clickStart.current = null;
  };

  /** Viewport mousemove — only used for the connecting-preview line */
  const handleViewportMouseMove = (e: React.MouseEvent) => {
    if (!connectFrom || dragRef.current) return;
    if (!viewRef.current) return;
    const r  = viewRef.current.getBoundingClientRect();
    setConnectMouse({
      x: (e.clientX - r.left - panRef.current.x) / zoomRef.current,
      y: (e.clientY - r.top  - panRef.current.y) / zoomRef.current,
    });
  };

  // ── Palette drag-drop ─────────────────────────────────────────────────────
  const onPaletteDragStart = (e: React.DragEvent, tileType: string, label: string) =>
    e.dataTransfer.setData('application/json', JSON.stringify({ tileType, label }));

  const onCanvasDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const raw = e.dataTransfer.getData('application/json');
    if (!raw) return;
    const { tileType, label } = JSON.parse(raw) as { tileType: string; label: string };
    const pos = toCanvas(e.clientX, e.clientY);
    addTile(tileType, label, pos.x - TW / 2, pos.y - TH / 2);
  };

  // ── Port positions (canvas coords) ────────────────────────────────────────
  const inPort  = (n: RecipeNode) => ({ x: n.x,      y: n.y + TH / 2 });
  const outPort = (n: RecipeNode) => ({ x: n.x + TW, y: n.y + TH / 2 });

  // ── Derived ───────────────────────────────────────────────────────────────
  const hexId  = selectedId ? selectedId.toString(16).padStart(8, '0').toUpperCase() : null;
  const dotGap = 24 * zoom;

  // ═══════════════════════════════════════════════════════════════════════════
  // Render
  // ═══════════════════════════════════════════════════════════════════════════
  return (
    <div className="flex flex-col flex-1 overflow-hidden" style={{ height: '100%', background: '#0a0a0f' }}>

      {/* ── Top Bar ───────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-white/5 bg-gray-900/70 backdrop-blur-sm flex-shrink-0">
        <div className="flex items-center gap-3">
          <h2 className="text-sm font-semibold text-gray-100 tracking-tight">Recipe Builder</h2>
          {hexId && (
            <span className="flex items-center gap-1 px-2 py-0.5 rounded-md bg-gray-800 border border-gray-700/80 text-[10px] text-gray-500 font-mono">
              <Hash size={9} />
              {hexId}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <button onClick={newRecipe}   className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-xs font-medium text-gray-200 transition">
            <Plus size={12} /> New
          </button>
          <button onClick={saveRecipe}  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-medium text-white transition">
            <Save size={12} /> Save
          </button>
          <button onClick={runRecipe} disabled={running}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-xs font-medium text-white transition"
          >
            <Play size={12} fill="currentColor" /> {running ? 'Running…' : 'Run'}
          </button>
        </div>
      </div>

      {/* ── Body ──────────────────────────────────────────────────────────── */}
      <div className="flex flex-1 min-h-0">

        {/* Left panel */}
        <div className="w-60 flex-shrink-0 border-r border-white/5 bg-gray-900/30 flex flex-col overflow-hidden">
          <div className="flex-1 overflow-y-auto p-4 space-y-4">

            {/* Recipe selector */}
            <div>
              <label className="text-[10px] font-bold text-gray-600 uppercase tracking-widest">Saved</label>
              <select
                value={selectedId ?? ''}
                onChange={(e) => { const r = recipes.find((x) => x.id === Number(e.target.value)); if (r) hydrateFromRecipe(r); }}
                className="w-full mt-1 bg-gray-800 border border-gray-700/60 rounded-lg px-2.5 py-1.5 text-xs text-gray-200 focus:outline-none focus:ring-1 focus:ring-gray-600"
              >
                <option value="">Select recipe…</option>
                {recipes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </div>

            {/* Name */}
            <div>
              <label className="text-[10px] font-bold text-gray-600 uppercase tracking-widest">Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full mt-1 bg-gray-800 border border-gray-700/60 rounded-lg px-2.5 py-1.5 text-xs text-gray-200 focus:outline-none focus:ring-1 focus:ring-gray-600 placeholder-gray-600"
                placeholder="My Knowledge Base"
              />
            </div>

            {/* Description */}
            <div>
              <label className="text-[10px] font-bold text-gray-600 uppercase tracking-widest">Description</label>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full mt-1 bg-gray-800 border border-gray-700/60 rounded-lg px-2.5 py-1.5 text-xs text-gray-200 focus:outline-none focus:ring-1 focus:ring-gray-600 placeholder-gray-600 h-14 resize-none"
                placeholder="Describe this pipeline…"
              />
            </div>

            {/* Type */}
            <div>
              <label className="text-[10px] font-bold text-gray-600 uppercase tracking-widest">Type</label>
              <select
                value={recipeType}
                onChange={(e) => setRecipeType(e.target.value as 'knowledge_base')}
                className="w-full mt-1 bg-gray-800 border border-gray-700/60 rounded-lg px-2.5 py-1.5 text-xs text-gray-200 focus:outline-none"
              >
                <option value="knowledge_base">Knowledge Base Recipe</option>
              </select>
            </div>

            {/* Palette */}
            <div>
              <label className="text-[10px] font-bold text-gray-600 uppercase tracking-widest">Palette · drag to canvas</label>
              <div className="mt-2 space-y-1.5">
                {PALETTE.map((t) => {
                  const m = TILE_META[t.tile_type];
                  return (
                    <div
                      key={t.tile_type}
                      draggable
                      onDragStart={(e) => onPaletteDragStart(e, t.tile_type, t.label)}
                      className="flex items-center gap-2.5 px-2.5 py-2 rounded-lg border cursor-grab active:cursor-grabbing hover:brightness-110 transition"
                      style={{ background: m.bg, borderColor: m.border }}
                    >
                      <m.Icon size={12} style={{ color: m.accent, flexShrink: 0 }} />
                      <span className="text-[11px] font-medium" style={{ color: m.accent }}>{m.label}</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Run logs */}
            <div>
              <label className="text-[10px] font-bold text-gray-600 uppercase tracking-widest">Run Logs</label>
              {runs.length === 0
                ? <p className="text-xs text-gray-700 mt-2 italic">No runs yet.</p>
                : (
                  <div className="mt-2 space-y-1.5 max-h-40 overflow-y-auto">
                    {runs.map((r) => (
                      <div key={r.id} className="px-2.5 py-2 rounded-lg bg-gray-800/60 border border-gray-700/50">
                        <div className="text-[10px] font-mono text-gray-400 truncate">{r.run_id}</div>
                        <div className={`text-[10px] mt-0.5 ${r.status === 'completed' ? 'text-emerald-400' : r.status === 'failed' ? 'text-red-400' : 'text-amber-400'}`}>
                          {r.status}
                        </div>
                      </div>
                    ))}
                  </div>
                )
              }
              {msg && (
                <p className="text-[11px] mt-3 px-2.5 py-1.5 rounded-lg bg-gray-800/50 text-gray-400">{msg}</p>
              )}
            </div>

          </div>
        </div>

        {/* ── Canvas ──────────────────────────────────────────────────────── */}
        <div
          ref={viewRef}
          className="relative flex-1 min-w-0 overflow-hidden"
          onMouseDown={handleViewportDown}
          onMouseMove={handleViewportMouseMove}
          onDragOver={(e) => e.preventDefault()}
          onDrop={onCanvasDrop}
          onKeyDown={(e) => { if (e.key === 'Escape') setConnectFrom(null); }}
          tabIndex={-1}
          style={{
            background: '#0a0a0f',
            backgroundImage: `radial-gradient(circle, #1d2433 1.5px, transparent 1.5px)`,
            backgroundSize: `${dotGap}px ${dotGap}px`,
            backgroundPosition: `${pan.x % dotGap}px ${pan.y % dotGap}px`,
            cursor: connectFrom ? 'crosshair' : 'default',
            userSelect: 'none',
            outline: 'none',
          }}
        >
          {/* Step 1 — Recipe type selection */}
          {onboardStep === 'type' && (
            <div className="absolute inset-0 z-20 bg-black/75 backdrop-blur-sm flex items-center justify-center">
              <div className="bg-gray-900 border border-gray-700/80 rounded-2xl p-6 w-[480px] shadow-2xl">
                <h3 className="font-semibold text-gray-100 mb-1 text-base">Choose a recipe type</h3>
                <p className="text-sm text-gray-500 mb-5">Each recipe type has a different pipeline structure and available tiles.</p>

                {/* Available types */}
                <div className="space-y-2 mb-4">
                  <button
                    onClick={() => { setRecipeType('knowledge_base'); setOnboardStep('template'); }}
                    className="w-full flex items-start gap-3.5 px-4 py-3.5 rounded-xl border border-indigo-700/60 bg-indigo-900/25 hover:bg-indigo-900/40 text-left transition group"
                  >
                    <div className="w-9 h-9 rounded-lg bg-indigo-900/60 border border-indigo-700/60 flex items-center justify-center flex-shrink-0 mt-0.5">
                      <BookOpen size={17} className="text-indigo-400" />
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-gray-100 group-hover:text-white">Knowledge Base Recipe</div>
                      <div className="text-xs text-gray-500 mt-0.5 leading-relaxed">
                        Ingest documents from Google Drive, run OCR & metadata extraction, generate embeddings, and push to a vector database (Qdrant).
                      </div>
                    </div>
                  </button>

                  {/* Placeholder for future types — greyed out */}
                  {[
                    { label: 'Web Scraper Recipe',     desc: 'Crawl websites, chunk content and index into a vector store.' },
                    { label: 'API Connector Recipe',   desc: 'Pull data from REST/GraphQL APIs and transform into embeddings.' },
                    { label: 'Database Sync Recipe',   desc: 'Mirror rows from SQL/NoSQL databases into a searchable knowledge base.' },
                  ].map((t) => (
                    <div
                      key={t.label}
                      className="w-full flex items-start gap-3.5 px-4 py-3.5 rounded-xl border border-gray-800 bg-gray-800/20 opacity-45 cursor-not-allowed"
                    >
                      <div className="w-9 h-9 rounded-lg bg-gray-800 border border-gray-700 flex items-center justify-center flex-shrink-0 mt-0.5">
                        <Plus size={14} className="text-gray-600" />
                      </div>
                      <div>
                        <div className="text-sm font-semibold text-gray-400">{t.label} <span className="text-[10px] font-normal text-gray-600 ml-1">Coming soon</span></div>
                        <div className="text-xs text-gray-600 mt-0.5 leading-relaxed">{t.desc}</div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex justify-end">
                  <button onClick={() => setOnboardStep(null)} className="px-3 py-1.5 rounded-lg text-xs text-gray-500 hover:text-gray-300 transition">
                    Skip → open empty canvas
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Step 2 — Template choice (shown after type is picked) */}
          {onboardStep === 'template' && (
            <div className="absolute inset-0 z-20 bg-black/75 backdrop-blur-sm flex items-center justify-center">
              <div className="bg-gray-900 border border-gray-700/80 rounded-2xl p-6 w-[420px] shadow-2xl">
                <div className="w-10 h-10 rounded-xl bg-indigo-900/50 border border-indigo-700/60 flex items-center justify-center mb-4">
                  <BookOpen size={18} className="text-indigo-400" />
                </div>
                <div className="text-[10px] font-bold text-indigo-500 uppercase tracking-widest mb-1">Knowledge Base Recipe</div>
                <h3 className="font-semibold text-gray-100 mb-1">Start with a template?</h3>
                <p className="text-sm text-gray-400 mb-5 leading-relaxed">
                  Load the pre-built pipeline:<br />
                  <span className="text-gray-300 font-medium text-xs">Data Source → Dataset → Data Processing → Knowledge Base</span>
                </p>
                <div className="flex gap-2">
                  <button
                    onClick={() => setOnboardStep('type')}
                    className="px-3 py-2 rounded-lg text-xs text-gray-500 hover:text-gray-300 transition"
                  >
                    ← Back
                  </button>
                  <div className="flex gap-2 ml-auto">
                    <button onClick={() => applyTemplate(false)} className="px-4 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-sm transition">
                      Start empty
                    </button>
                    <button onClick={() => applyTemplate(true)} className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-medium transition">
                      Use template
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Connecting-mode hint */}
          {connectFrom && (
            <div className="absolute top-3 left-1/2 -translate-x-1/2 z-10 px-3 py-1.5 rounded-full bg-indigo-600/90 backdrop-blur text-xs text-white shadow-lg pointer-events-none">
              Click the <strong>input port ●</strong> on a tile to connect &nbsp;·&nbsp; <kbd className="bg-white/20 px-1.5 rounded text-[10px]">Esc</kbd> to cancel
            </div>
          )}

          {/* Empty-state hint */}
          {!onboardStep && nodes.length === 0 && (
            <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
              <div className="text-center opacity-20">
                <BookOpen size={44} className="mx-auto mb-3 text-gray-500" />
                <p className="text-sm text-gray-400">Drag tiles from the palette to build your pipeline</p>
              </div>
            </div>
          )}

          {/* ── Transformed canvas content (zoom + pan) ── */}
          <div
            style={{
              transform: `translate(${pan.x}px,${pan.y}px) scale(${zoom})`,
              transformOrigin: '0 0',
              width: 4000, height: 3000,
              position: 'absolute',
            }}
          >
            {/* SVG layer: edges + connecting preview */}
            <svg
              width={4000} height={3000}
              style={{ position: 'absolute', inset: 0, overflow: 'visible', pointerEvents: 'none' }}
            >
              <defs>
                <marker id="arrow-normal" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                  <path d="M0,0 L0,6 L6,3 z" fill="#6366f1" fillOpacity="0.7" />
                </marker>
                <marker id="arrow-hover" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
                  <path d="M0,0 L0,6 L6,3 z" fill="#f87171" />
                </marker>
              </defs>

              {edges.map((edge) => {
                const src = nodes.find((n) => n.id === edge.source);
                const tgt = nodes.find((n) => n.id === edge.target);
                if (!src || !tgt) return null;
                const sp  = outPort(src);
                const tp  = inPort(tgt);
                const cpx = (sp.x + tp.x) / 2;
                const d   = `M ${sp.x} ${sp.y} C ${cpx} ${sp.y}, ${cpx} ${tp.y}, ${tp.x} ${tp.y}`;
                const isHovered = hoveredEdge === edge.id;
                return (
                  <g
                    key={edge.id}
                    style={{ pointerEvents: 'all', cursor: 'pointer' }}
                    onClick={() => delEdge(edge.id)}
                    onMouseEnter={() => setHoveredEdge(edge.id)}
                    onMouseLeave={() => setHoveredEdge(null)}
                  >
                    {/* Wide invisible hit target */}
                    <path d={d} stroke="transparent" strokeWidth={14} fill="none" />
                    {/* Visible edge */}
                    <path
                      d={d}
                      stroke={isHovered ? '#f87171' : '#6366f1'}
                      strokeWidth={isHovered ? 2.5 : 1.8}
                      fill="none"
                      strokeOpacity={isHovered ? 1 : 0.65}
                      markerEnd={isHovered ? 'url(#arrow-hover)' : 'url(#arrow-normal)'}
                      style={{ transition: 'stroke 0.15s, stroke-width 0.15s' }}
                    />
                    {/* Delete hint on hover */}
                    {isHovered && (() => {
                      const mx = (sp.x + tp.x) / 2;
                      const my = (sp.y + tp.y) / 2;
                      return (
                        <g transform={`translate(${mx},${my})`}>
                          <circle r={9} fill="#1f2937" stroke="#374151" />
                          <line x1={-3} y1={-3} x2={3} y2={3} stroke="#f87171" strokeWidth={1.5} strokeLinecap="round" />
                          <line x1={3} y1={-3} x2={-3} y2={3} stroke="#f87171" strokeWidth={1.5} strokeLinecap="round" />
                        </g>
                      );
                    })()}
                  </g>
                );
              })}

              {/* Connecting preview line */}
              {connectFrom && (() => {
                const src = nodes.find((n) => n.id === connectFrom);
                if (!src) return null;
                const sp  = outPort(src);
                const cpx = (sp.x + connectMouse.x) / 2;
                const d   = `M ${sp.x} ${sp.y} C ${cpx} ${sp.y}, ${cpx} ${connectMouse.y}, ${connectMouse.x} ${connectMouse.y}`;
                return (
                  <path d={d} stroke="#818cf8" strokeWidth={1.8} fill="none" strokeDasharray="6 3" strokeOpacity={0.9} />
                );
              })()}
            </svg>

            {/* Tile nodes */}
            {nodes.map((node) => {
              const m         = TILE_META[node.tile_type as TTile];
              const isConnSrc = connectFrom === node.id;

              return (
                <div key={node.id} style={{ position: 'absolute', left: node.x, top: node.y, width: TW, height: TH }}>

                  {/* Input port (left) */}
                  <div
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (connectFrom && connectFrom !== node.id) {
                        addEdge(connectFrom, node.id);
                        setConnectFrom(null);
                      }
                    }}
                    style={{
                      position: 'absolute', left: -PR, top: TH / 2 - PR,
                      width: PR * 2, height: PR * 2, borderRadius: '50%', zIndex: 10,
                      background: connectFrom && connectFrom !== node.id ? m.accent : '#111827',
                      border: `2px solid ${connectFrom && connectFrom !== node.id ? m.accent : '#374151'}`,
                      cursor: connectFrom ? 'crosshair' : 'default',
                      boxShadow: connectFrom && connectFrom !== node.id ? `0 0 12px ${m.accent}` : 'none',
                      transition: 'all 0.15s',
                    }}
                  />

                  {/* Tile body */}
                  <div
                    onMouseDown={(e) => handleNodeDown(e, node)}
                    onMouseUp={(e) => handleNodeUp(e, node)}
                    style={{
                      width: '100%', height: '100%',
                      background: m.bg,
                      border: `1px solid ${isConnSrc ? m.accent : m.border}`,
                      borderLeft: `3px solid ${m.accent}`,
                      borderRadius: 10,
                      cursor: 'grab',
                      boxShadow: isConnSrc
                        ? `0 0 0 2px ${m.accent}50, 0 8px 28px rgba(0,0,0,0.55)`
                        : '0 4px 18px rgba(0,0,0,0.45)',
                      transition: 'box-shadow 0.15s, border-color 0.15s',
                      position: 'relative',
                      overflow: 'hidden',
                    }}
                  >
                    {/* Subtle inner gradient */}
                    <div style={{ position: 'absolute', inset: 0, background: `linear-gradient(135deg, ${m.accent}08 0%, transparent 60%)`, pointerEvents: 'none' }} />

                    {/* Delete button */}
                    <button
                      onMouseDown={(e) => e.stopPropagation()}
                      onClick={(e) => { e.stopPropagation(); delNode(node.id); }}
                      style={{
                        position: 'absolute', top: 5, right: 5,
                        width: 18, height: 18, borderRadius: 5, border: 'none',
                        background: 'rgba(255,255,255,0.05)', cursor: 'pointer',
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                        color: '#4b5563', zIndex: 2,
                      }}
                      className="hover:!bg-red-500/25 hover:!text-red-400 transition"
                    >
                      <X size={9} />
                    </button>

                    {/* Content */}
                    <div style={{ padding: '10px 26px 10px 10px', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 5, position: 'relative', zIndex: 1 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                        <div style={{
                          width: 27, height: 27, borderRadius: 7,
                          background: `${m.accent}1a`,
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          flexShrink: 0,
                        }}>
                          <m.Icon size={13} style={{ color: m.accent }} />
                        </div>
                        <span style={{ fontSize: 11, fontWeight: 600, color: '#e5e7eb', lineHeight: 1.2 }}>
                          {m.label}
                        </span>
                      </div>
                      <span style={{ fontSize: 10, color: '#6b7280', paddingLeft: 34, lineHeight: 1.3, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>
                        {m.sub(node.config)}
                      </span>
                    </div>
                  </div>

                  {/* Output port (right) */}
                  <div
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation();
                      setConnectFrom(node.id);
                      setConnectMouse(outPort(node));
                    }}
                    style={{
                      position: 'absolute', right: -PR, top: TH / 2 - PR,
                      width: PR * 2, height: PR * 2, borderRadius: '50%', zIndex: 10,
                      background: isConnSrc ? m.accent : '#111827',
                      border: `2px solid ${isConnSrc ? m.accent : '#374151'}`,
                      cursor: 'crosshair',
                      boxShadow: isConnSrc ? `0 0 14px ${m.accent}` : 'none',
                      transition: 'all 0.15s',
                    }}
                    title="Click to connect →"
                  />
                </div>
              );
            })}
          </div>

          {/* Zoom controls (fixed over canvas) */}
          <div className="absolute bottom-4 right-4 flex flex-col gap-1 z-10">
            <button
              onClick={() => { const nz = Math.min(zoom * 1.25, 2.5); const cx = viewRef.current!.offsetWidth / 2; const cy = viewRef.current!.offsetHeight / 2; const cxC = (cx - pan.x) / zoom; const cyC = (cy - pan.y) / zoom; setPan({ x: cx - cxC * nz, y: cy - cyC * nz }); setZoom(nz); }}
              className="w-8 h-8 rounded-lg bg-gray-800/90 border border-gray-700/60 flex items-center justify-center hover:bg-gray-700 transition text-gray-400 text-base leading-none"
              title="Zoom in"
            >+</button>
            <button
              onClick={() => { const nz = Math.max(zoom * 0.8, 0.2); const cx = viewRef.current!.offsetWidth / 2; const cy = viewRef.current!.offsetHeight / 2; const cxC = (cx - pan.x) / zoom; const cyC = (cy - pan.y) / zoom; setPan({ x: cx - cxC * nz, y: cy - cyC * nz }); setZoom(nz); }}
              className="w-8 h-8 rounded-lg bg-gray-800/90 border border-gray-700/60 flex items-center justify-center hover:bg-gray-700 transition text-gray-400 text-base leading-none"
              title="Zoom out"
            >−</button>
            <button
              onClick={() => { setPan({ x: 0, y: 0 }); setZoom(1); }}
              className="w-8 h-8 rounded-lg bg-gray-800/90 border border-gray-700/60 flex items-center justify-center hover:bg-gray-700 transition text-gray-500 text-[9px] font-mono"
              title="Reset view"
            >1:1</button>
          </div>

          {/* Zoom badge */}
          <div className="absolute bottom-4 left-4 z-10 px-2 py-1 rounded-md bg-gray-800/70 border border-gray-700/50 text-[10px] text-gray-600 font-mono">
            {Math.round(zoom * 100)}%
          </div>
        </div>
      </div>

      {/* Config modal */}
      {editNode && (
        <ConfigModal
          node={editNode}
          onClose={() => setEditNode(null)}
          onSave={(nodeId, cfg) => { updateConfig(nodeId, cfg); setEditNode(null); }}
        />
      )}
    </div>
  );
};

export default RecipeBuilder;
