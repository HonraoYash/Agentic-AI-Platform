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
  ChevronDown, AlertTriangle, CheckCircle2, Loader2, ClipboardList, Square, Layers,
} from 'lucide-react';
import type { Recipe, RecipeEdge, RecipeNode, RecipeRun } from '../types';
import { recipesAPI } from '../services/api';

// ── Tile geometry ─────────────────────────────────────────────────────────────
const TW  = 164;  // normal tile width
const TH  = 78;   // normal tile height
const TWs = 128;  // small (data_processing) tile width
const THs = 44;   // small tile height
const PR  = 7;    // port radius

type TTile = 'data_source' | 'dataset' | 'data_processing' | 'embedding' | 'knowledge_base';

// ── Per-tile visual config (pastel fills for palette + canvas; accents stay saturated) ──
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
    accent: '#5c5ce6',
    bg: 'color-mix(in srgb, #818cf8 14%, #ffffff)',
    border: 'color-mix(in srgb, #818cf8 32%, #e5e5e5)',
    sub: (c) => c.drive_folder_link ? '✓ Drive linked' : 'Configure source',
  },
  dataset: {
    label: 'Dataset', Icon: Database,
    accent: '#059669',
    bg: 'color-mix(in srgb, #34d399 12%, #ffffff)',
    border: 'color-mix(in srgb, #34d399 28%, #e5e5e5)',
    sub: (c) => String(c.dataset_name || 'Configure dataset'),
  },
  data_processing: {
    label: 'Data Processing', Icon: Cpu,
    accent: '#b45309',
    bg: 'color-mix(in srgb, #fbbf24 16%, #ffffff)',
    border: 'color-mix(in srgb, #f59e0b 30%, #e5e5e5)',
    sub: (c) => c.ocr_mode === 'endpoint' ? 'Custom OCR' : 'PyMuPDF',
  },
  embedding: {
    label: 'Embedding', Icon: Layers,
    accent: '#0e7490',
    bg: 'color-mix(in srgb, #22d3ee 12%, #ffffff)',
    border: 'color-mix(in srgb, #22d3ee 28%, #e5e5e5)',
    // Subline with vector size is filled in where the catalog is loaded (see canvas render).
    sub: (c) => (c.embedding_model_id ? String(c.embedding_model_id).replace(/_/g, ' ') : 'Select model'),
  },
  knowledge_base: {
    label: 'Knowledge Base', Icon: BookOpen,
    accent: '#be185d',
    bg: 'color-mix(in srgb, #f472b6 11%, #ffffff)',
    border: 'color-mix(in srgb, #ec4899 26%, #e5e5e5)',
    sub: (c) => c.index_name ? `Index: ${String(c.index_name)}` : 'Set index name',
  },
};

// data_processing is intentionally excluded — it auto-spawns when Dataset is connected to another tile
const PALETTE: { tile_type: TTile; label: string }[] = [
  { tile_type: 'data_source',   label: 'Data Source' },
  { tile_type: 'dataset',       label: 'Dataset' },
  { tile_type: 'embedding',     label: 'Embedding' },
  { tile_type: 'knowledge_base', label: 'Knowledge Base' },
];

// ── Default Knowledge-Base template ──────────────────────────────────────────
const mkTemplate = (): { nodes: RecipeNode[]; edges: RecipeEdge[] } => {
  const ids = [0, 1, 2, 3, 4].map(() => `node_${crypto.randomUUID()}`);
  const gap  = TW + 90;
  const gapS = TWs + 60;
  const dpY  = 180 + Math.round((TH - THs) / 2);
  return {
    nodes: [
      { id: ids[0], tile_type: 'data_source',    label: 'Data Source',     x: 60,                  y: 180, config: { source_type: 'google_drive', drive_folder_link: '' } },
      { id: ids[1], tile_type: 'dataset',        label: 'Dataset',         x: 60 + gap,            y: 180, config: { dataset_name: '', chunk_token_limit: 512 } },
      { id: ids[2], tile_type: 'data_processing', label: 'Data Processing', x: 60 + gap * 2,       y: dpY, config: { ocr_mode: 'pymupdf', ocr_endpoint: '' } },
      { id: ids[3], tile_type: 'embedding',      label: 'Embedding',       x: 60 + gap * 2 + gapS, y: 180, config: { embedding_model_id: 'google_gemini_embedding_001' } },
      { id: ids[4], tile_type: 'knowledge_base', label: 'Knowledge Base', x: 60 + gap * 3 + gapS, y: 180, config: { index_name: '', overwrite_index: true } },
    ],
    edges: [
      { id: `edge_${crypto.randomUUID()}`, source: ids[0], target: ids[1] },
      { id: `edge_${crypto.randomUUID()}`, source: ids[1], target: ids[2] },
      { id: `edge_${crypto.randomUUID()}`, source: ids[2], target: ids[3] },
      { id: `edge_${crypto.randomUUID()}`, source: ids[3], target: ids[4] },
    ],
  };
};

// ═══════════════════════════════════════════════════════════════════════════════
// Config Modal — shared field helpers (defined OUTSIDE ConfigModal so their
// function identity is stable across renders and React never remounts inputs)
// ═══════════════════════════════════════════════════════════════════════════════

// Context that carries cfg + setter so child field components can read/update
// modal state without needing props drilling through every JSX tree level.
const ModalCtx = React.createContext<{
  cfg: Record<string, unknown>;
  set: (k: string, v: unknown) => void;
}>({ cfg: {}, set: () => {} });

const Field = ({ label, k, ph, type = 'text', hint }: {
  label: string; k: string; ph?: string; type?: string; hint?: string;
}) => {
  const { cfg, set } = React.useContext(ModalCtx);
  return (
    <div>
      <label className="block text-xs font-medium text-platform-muted mb-1.5">{label}</label>
      <input
        type={type}
        value={String(cfg[k] ?? '')}
        onChange={(e) => set(k, e.target.value)}
        placeholder={ph}
        className="w-full bg-platform-sidebar border border-platform-border rounded-lg px-3 py-2 text-sm text-platform-ink focus:outline-none focus:ring-1 focus:ring-platform-accent placeholder:text-platform-placeholder transition"
      />
      {hint && <p className="text-xs text-platform-muted mt-1">{hint}</p>}
    </div>
  );
};

const Sel = ({ label, k, opts, hint }: {
  label: string; k: string; opts: { v: string; l: string; dim?: number }[]; hint?: string;
}) => {
  const { cfg, set } = React.useContext(ModalCtx);
  return (
    <div>
      <label className="block text-xs font-medium text-platform-muted mb-1.5">{label}</label>
      <select
        value={String(cfg[k] ?? opts[0]?.v ?? '')}
        onChange={(e) => set(k, e.target.value)}
        className="w-full bg-platform-sidebar border border-platform-border rounded-lg px-3 py-2 text-sm text-platform-ink focus:outline-none focus:ring-1 focus:ring-platform-accent"
      >
        {opts.map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}
      </select>
      {hint && <p className="text-xs text-platform-muted mt-1">{hint}</p>}
    </div>
  );
};

const Toggle = ({ label, k, hint }: { label: string; k: string; hint?: string }) => {
  const { cfg, set } = React.useContext(ModalCtx);
  return (
    <div className="flex items-center justify-between py-1">
      <div>
        <span className="text-sm text-platform-ink">{label}</span>
        {hint && <p className="text-xs text-platform-muted">{hint}</p>}
      </div>
      <button
        onClick={() => set(k, !cfg[k])}
        className={`relative inline-flex w-10 h-5 rounded-full transition-colors ${cfg[k] ? 'bg-platform-accent' : 'bg-platform-border-input'}`}
      >
        <span className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow transition-transform ${cfg[k] ? 'translate-x-5' : 'translate-x-0'}`} />
      </button>
    </div>
  );
};

const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <div className="border-t border-platform-border pt-4 mt-2 space-y-3">
    <p className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">{title}</p>
    {children}
  </div>
);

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
  const set = React.useCallback((k: string, v: unknown) => setCfg((p) => ({ ...p, [k]: v })), []);

  // Data Source — test connection state
  const [testStatus, setTestStatus] = useState<TestStatus>({ state: 'idle' });

  const [embModelOpts, setEmbModelOpts] = useState<{ v: string; l: string; dim?: number }[]>([]);

  React.useEffect(() => {
    if (node.tile_type !== 'embedding') return;
    void (async () => {
      try {
        const res = await recipesAPI.getEmbeddingModels();
        const models = res.data?.models ?? [];
        setEmbModelOpts(
          models.map((m) => {
            const dim = typeof m.embedding_dim === 'number' ? m.embedding_dim : undefined;
            const l =
              dim != null ? `${m.label} · ${dim}-dim` : m.label;
            return { v: m.id, l, dim };
          }),
        );
      } catch {
        setEmbModelOpts([
          { v: 'google_gemini_embedding_001', l: 'Google — gemini-embedding-001 (recommended) · 768-dim', dim: 768 },
          { v: 'hf_clip_vit_b32', l: 'Hugging Face — CLIP ViT-B-32 (text) · 512-dim', dim: 512 },
        ]);
      }
    })();
  }, [node.tile_type, node.id]);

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

  return (
    <ModalCtx.Provider value={{ cfg, set }}>
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/35 backdrop-blur-sm" onClick={onClose} />
      <div className="relative bg-platform-canvas border border-platform-border rounded-2xl w-[520px] max-h-[85vh] flex flex-col shadow-2xl shadow-lg animate-in fade-in zoom-in-95">
        {/* Header */}
        <div
          className="flex items-center gap-3 px-5 py-4 border-b border-platform-border rounded-t-2xl"
          style={{ borderLeftColor: m.accent, borderLeftWidth: 4 }}
        >
          <div className="w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0" style={{ background: m.bg, border: `1px solid ${m.border}` }}>
            <m.Icon size={17} style={{ color: m.accent }} />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="font-semibold text-platform-ink text-sm">{m.label}</h3>
            <p className="text-xs text-platform-muted">Configure this pipeline stage</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-platform-sidebar text-platform-muted hover:text-platform-ink transition">
            <X size={16} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-3">
          {node.tile_type === 'data_source' && (
            <div className="space-y-4">
              {/* ── Source Type ─────────────────────────────────────────────── */}
              <div>
                <label className="block text-xs font-medium text-platform-muted mb-1.5">Source Type</label>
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
                            ? 'border-platform-accent bg-violet-50 text-platform-ink'
                            : src.available
                              ? 'border-platform-border bg-platform-sidebar text-platform-muted hover:border-platform-border-input'
                              : 'border-platform-border bg-platform-sidebar text-platform-muted cursor-not-allowed opacity-60',
                        ].join(' ')}
                      >
                        <span className={`w-2 h-2 rounded-full flex-shrink-0 ${active ? 'bg-platform-accent' : src.available ? 'bg-platform-muted' : 'bg-platform-border-input'}`} />
                        <span className="flex-1 font-medium">{src.label}</span>
                        {!src.available && (
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-platform-muted border border-platform-border rounded px-1.5 py-0.5">
                            Soon
                          </span>
                        )}
                        {active && src.available && (
                          <span className="text-[10px] font-semibold uppercase tracking-wider text-platform-accent">Selected</span>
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
                    <label className="block text-xs font-medium text-platform-muted mb-1.5">Google Drive Folder URL</label>
                    <input
                      type="text"
                      value={String(cfg.drive_folder_link ?? '')}
                      onChange={(e) => { set('drive_folder_link', e.target.value); setTestStatus({ state: 'idle' }); }}
                      placeholder="https://drive.google.com/drive/folders/..."
                      className="w-full bg-platform-sidebar border border-platform-border rounded-lg px-3 py-2 text-sm text-platform-ink focus:outline-none focus:ring-1 focus:ring-platform-accent placeholder:text-platform-placeholder transition"
                    />
                    <p className="text-xs text-platform-muted mt-1">
                      Set sharing to "Anyone with the link can view". Supported: .pdf, .doc, .docx, .xlsx, .xls, Google Sheets &amp; Docs.
                    </p>
                  </div>

                  {/* Max Documents */}
                  <div>
                    <label className="block text-xs font-medium text-platform-muted mb-1.5">Max Documents</label>
                    <input
                      type="number"
                      min={1}
                      value={String(cfg.max_documents ?? '')}
                      onChange={(e) => { set('max_documents', e.target.value === '' ? undefined : parseInt(e.target.value, 10)); }}
                      placeholder="Leave blank for all documents"
                      className="w-full bg-platform-sidebar border border-platform-border rounded-lg px-3 py-2 text-sm text-platform-ink focus:outline-none focus:ring-1 focus:ring-platform-accent placeholder:text-platform-placeholder transition"
                    />
                    <p className="text-xs text-platform-muted mt-1">
                      Limit ingestion to the first N documents (e.g. 5 for a quick test run).
                    </p>
                  </div>

                  {/* Test Connection */}
                  <div className="border-t border-platform-border pt-3">
                    <div className="flex items-center gap-3">
                      <button
                        onClick={runTestConnection}
                        disabled={testStatus.state === 'loading'}
                        className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium bg-platform-sidebar border border-platform-border text-platform-ink hover:bg-platform-hover hover:border-platform-border-input transition disabled:opacity-50 disabled:cursor-wait"
                      >
                        {testStatus.state === 'loading' ? (
                          <>
                            <svg className="animate-spin w-3.5 h-3.5 text-platform-accent" viewBox="0 0 24 24" fill="none">
                              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8z"/>
                            </svg>
                            Testing…
                          </>
                        ) : (
                          <>
                            <svg className="w-3.5 h-3.5 text-platform-accent" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z"/>
                            </svg>
                            Test Connection
                          </>
                        )}
                      </button>
                      <p className="text-xs text-platform-muted">Verifies access and counts supported files.</p>
                    </div>

                    {/* Success result */}
                    {testStatus.state === 'success' && (() => {
                      const isApiKey   = testStatus.authMethod === 'api_key';
                      const zeroApiKey = isApiKey && testStatus.fileCount === 0;
                      return (
                        <div className={`mt-3 rounded-xl border px-4 py-3 space-y-2 ${zeroApiKey ? 'border-platform-warning/40 bg-platform-warning/10' : 'border-platform-success/40 bg-platform-success/10'}`}>
                          <div className="flex items-center gap-2 flex-wrap">
                            {zeroApiKey ? (
                              <svg className="w-4 h-4 text-platform-warning flex-shrink-0" viewBox="0 0 20 20" fill="currentColor">
                                <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd"/>
                              </svg>
                            ) : (
                              <svg className="w-4 h-4 text-platform-success flex-shrink-0" viewBox="0 0 20 20" fill="currentColor">
                                <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414L8.414 15l-4.121-4.121a1 1 0 011.414-1.415L8.414 12.17l7.879-7.878a1 1 0 011.414 0z" clipRule="evenodd"/>
                              </svg>
                            )}
                            <span className={`text-sm font-semibold ${zeroApiKey ? 'text-platform-warning' : 'text-platform-success'}`}>
                              {zeroApiKey ? 'Connected — but 0 files visible' : 'Connection successful'}
                            </span>
                            {/* Auth method badge */}
                            <span className={`ml-auto text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                              isApiKey
                                ? 'border-platform-border-input text-platform-muted'
                                : 'border-platform-accent text-platform-accent bg-violet-50'
                            }`}>
                              {isApiKey ? 'API Key' : 'Service Account'}
                            </span>
                          </div>

                          {zeroApiKey ? (
                            <div className="space-y-1.5">
                              <p className="text-xs text-platform-warning/90 leading-relaxed">
                                The folder is reachable, but the Google Drive API returns no files when using only an API key for
                                <strong> "Anyone with link"</strong> shared folders.
                              </p>
                              <p className="text-xs text-platform-warning/70 leading-relaxed">
                                To list and read files you need a <strong>Service Account</strong>:
                              </p>
                              <ol className="text-xs text-platform-muted space-y-0.5 list-decimal list-inside">
                                <li>GCP Console → IAM → Service Accounts → Create → Add Key (JSON)</li>
                                <li>Save the JSON file to <code className="text-platform-accent">backend/credentials/google-sa.json</code></li>
                                <li>Add <code className="text-platform-accent">GOOGLE_SERVICE_ACCOUNT_FILE=credentials/google-sa.json</code> to <code className="text-platform-accent">backend/.env</code></li>
                                <li>Share the Drive folder with the service account email (Viewer)</li>
                                <li>Restart the backend and test again</li>
                              </ol>
                            </div>
                          ) : (
                            <>
                              <p className="text-xs text-platform-success/80">
                                {testStatus.fileCount} supported document{testStatus.fileCount !== 1 ? 's' : ''} found
                                {cfg.max_documents && testStatus.cappedCount < testStatus.fileCount
                                  ? ` — capped to ${testStatus.cappedCount} by Max Documents setting`
                                  : ''}.
                              </p>
                              {testStatus.preview.length > 0 && (
                                <ul className="space-y-0.5">
                                  {testStatus.preview.map((name, i) => (
                                    <li key={i} className="text-xs text-platform-muted flex items-center gap-1.5">
                                      <span className="w-1 h-1 rounded-full bg-platform-muted flex-shrink-0" />
                                      {name}
                                    </li>
                                  ))}
                                  {testStatus.fileCount > testStatus.preview.length && (
                                    <li className="text-xs text-platform-muted italic">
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
                      <div className="mt-3 rounded-xl border border-platform-error/40 bg-platform-error/10 px-4 py-3 flex gap-2.5">
                        <svg className="w-4 h-4 text-platform-error flex-shrink-0 mt-0.5" viewBox="0 0 20 20" fill="currentColor">
                          <path fillRule="evenodd" d="M18 10A8 8 0 11 2 10a8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd"/>
                        </svg>
                        <p className="text-xs text-platform-error leading-relaxed">{testStatus.message}</p>
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          )}

          {node.tile_type === 'dataset' && (<>
            <Field
              label="Dataset Name" k="dataset_name" ph="my-knowledge-base"
              hint="A unique name for this document collection. Shown on the tile after saving."
            />
            <Field
              label="Chunk size (tokens)" k="chunk_token_limit" type="number" ph="512"
              hint="OCR text is split into chunks of at most this many tokens (cl100k tokenizer) before embedding."
            />
          </>)}

          {node.tile_type === 'data_processing' && (<>
            {/* ── OCR / Text Extraction ──────────────────────────────────── */}
            <Section title="OCR / Text Extraction">
              <Sel
                label="OCR Engine" k="ocr_mode"
                opts={[
                  { v: 'pymupdf',  l: 'PyMuPDF + Tesseract for scanned PDFs (recommended)' },
                  { v: 'endpoint', l: 'Custom OCR Endpoint only' },
                ]}
              />
              <p className="text-[10px] text-platform-muted leading-relaxed">
                Scanned PDFs need the <span className="text-platform-muted">tesseract</span> binary on the machine that runs the API.
                <span className="text-platform-muted"> macOS:</span>{' '}
                <code className="text-platform-muted">brew install tesseract</code>
                {' '}(optional <code className="text-platform-muted">brew install tesseract-lang</code>).
                <span className="text-platform-muted"> Linux (Debian/Ubuntu):</span>{' '}
                <code className="text-platform-muted">sudo apt-get install -y tesseract-ocr</code>
                {' '}— not for Mac; <code className="text-platform-muted">apt-get</code> is not a zsh command on macOS.
                Optional: OCR URL below if local Tesseract is unavailable (e.g. some cloud hosts).
              </p>
              <Field
                label="OCR Endpoint URL (optional fallback)"
                k="ocr_endpoint"
                ph="https://your-ocr-service/extract"
                hint="Used when native PDF text and local Tesseract OCR are empty. Leave blank if you only use local Tesseract."
              />
              {String(cfg.ocr_mode ?? 'pymupdf') === 'endpoint' && (
                <p className="text-[10px] text-platform-warning">Primary extraction is your endpoint only (no local PDF text / Tesseract first).</p>
              )}
            </Section>
            <p className="text-[10px] text-platform-muted leading-relaxed">
              Stores one row per document in Supabase <code className="text-platform-muted">public.recipe_run_artifacts</code> (<code className="text-platform-muted">artifact_type=ocr</code>) with OCR text and token-based chunks.
            </p>
          </>)}

          {node.tile_type === 'embedding' && (<>
            <Section title="Embedding model">
              <p className="text-[10px] text-platform-muted mb-2 leading-relaxed">
                Reads OCR rows from <code className="text-platform-muted">recipe_run_artifacts</code>, embeds each chunk, and upserts rows with <code className="text-platform-muted">artifact_type=embeddings</code>.
                Each option lists the <span className="text-platform-muted">vector size</span> (dimension) used for Qdrant indexes.
              </p>
              <Sel
                label="Model"
                k="embedding_model_id"
                opts={embModelOpts.length ? embModelOpts : [{ v: 'google_gemini_embedding_001', l: 'Loading models…' }]}
                hint="Configured on the server. For Hugging Face, set HUGGINGFACE_API_TOKEN in backend .env."
              />
            </Section>
          </>)}

          {node.tile_type === 'knowledge_base' && (<>
            <Section title="Index">
              {/* Informational banner */}
              <div className="rounded-lg bg-violet-50 border border-platform-accent/30 px-3 py-2.5 text-[10px] text-platform-accent leading-relaxed">
                <span className="font-semibold text-platform-accent">How indexes work:</span>{' '}
                Each <em>Index Name</em> maps to a Qdrant collection in your platform's cluster.
                The collection is auto-created if it doesn't exist.
                Use the same index name across runs to accumulate embeddings, or a new name for a clean slate.
                Qdrant credentials are configured once in the platform settings (<code className="text-platform-accent">.env</code>).
              </div>

              <Field
                label="Index Name" k="index_name"
                ph="my-kb-v1"
                hint='A unique name for this index (becomes the Qdrant collection name). Use the same name across recipe runs to reuse or update this index. Selectable later in "Create Tool → Knowledge Base".'
              />
              <Toggle
                label="Overwrite index on re-run"
                k="overwrite_index"
                hint="If ON, the collection is deleted and recreated on each run — guarantees a clean index matching the latest extraction. If OFF, new embeddings are appended to existing ones (useful for incremental ingestion)."
              />
            </Section>

            <p className="text-[10px] text-platform-muted leading-relaxed">
              Vectors and chunk text are loaded from Supabase <code className="text-platform-muted">recipe_run_artifacts</code> (<code className="text-platform-muted">embeddings</code>). Set{' '}
              <span className="font-mono text-platform-muted">QDRANT_URL</span> and{' '}
              <span className="font-mono text-platform-muted">QDRANT_API_KEY</span> in backend <span className="font-mono">.env</span>.
            </p>
          </>)}
        </div>

        {/* Footer */}
        <div className="flex gap-2 justify-end px-5 py-4 border-t border-platform-border rounded-b-2xl">
          <button onClick={onClose} className="px-4 py-1.5 rounded-lg bg-platform-sidebar hover:bg-platform-hover text-sm text-platform-muted transition">
            Cancel
          </button>
          <button
            onClick={() => { onSave(node.id, cfg); onClose(); }}
            className="px-4 py-1.5 rounded-lg text-sm font-semibold text-platform-ink transition"
            style={{ background: m.accent }}
          >
            Apply Changes
          </button>
        </div>
      </div>
    </div>
    </ModalCtx.Provider>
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
  const [runSidebarOpen, setRunSidebarOpen]   = useState(false);
  const [expandedRunId, setExpandedRunId]     = useState<string | null>(null);
  const [validIssues, setValidIssues]         = useState<{ errors: string[]; warnings: string[] } | null>(null);
  const [preparingRun, setPreparingRun]       = useState(false);  // shows placeholder before real run arrives
  const [datasetCollision, setDatasetCollision] = useState<{ datasetName: string; existingSource: string; newSource: string } | null>(null);
  const [nameError, setNameError]             = useState(false);  // inline error on the name field
  /** Catalog vector sizes: recipe embedding_model_id → dim, API model id (e.g. gemini-embedding-001) → dim */
  const [embeddingDimByModelId, setEmbeddingDimByModelId] = useState<Record<string, number>>({});
  const [embeddingDimByApiModel, setEmbeddingDimByApiModel] = useState<Record<string, number>>({});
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
  const pollRef      = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => { panRef.current  = pan;  }, [pan]);
  useEffect(() => { zoomRef.current = zoom; }, [zoom]);
  useEffect(() => { return () => { if (pollRef.current) clearInterval(pollRef.current); }; }, []);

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

  useEffect(() => {
    void (async () => {
      try {
        const res = await recipesAPI.getEmbeddingModels();
        const models = res.data?.models ?? [];
        const byId: Record<string, number> = {};
        const byApi: Record<string, number> = {};
        for (const m of models) {
          if (typeof m.embedding_dim !== 'number') continue;
          byId[m.id] = m.embedding_dim;
          byApi[m.model] = m.embedding_dim;
        }
        const gemDim = byId.google_gemini_embedding_001;
        if (gemDim != null) {
          if (byId.google_text_embedding_004 == null) byId.google_text_embedding_004 = gemDim;
          if (byId.google_text_embedding_005 == null) byId.google_text_embedding_005 = gemDim;
        }
        const gemApi = byApi['gemini-embedding-001'];
        if (gemApi != null) {
          if (byApi['text-embedding-004'] == null) byApi['text-embedding-004'] = gemApi;
          if (byApi['text-embedding-005'] == null) byApi['text-embedding-005'] = gemApi;
        }
        setEmbeddingDimByModelId(byId);
        setEmbeddingDimByApiModel(byApi);
      } catch {
        setEmbeddingDimByModelId({
          google_gemini_embedding_001: 768,
          google_text_embedding_004: 768,
          google_text_embedding_005: 768,
          hf_clip_vit_b32: 512,
        });
        setEmbeddingDimByApiModel({
          'gemini-embedding-001': 768,
          'text-embedding-005': 768,
          'text-embedding-004': 768,
          'sentence-transformers/clip-ViT-B-32': 512,
        });
      }
    })();
  }, []);

  const loadRecipes = async () => {
    try {
      const res = await recipesAPI.getAll();
      setRecipes(res.data);
      if (res.data.length > 0) hydrateFromRecipe(res.data[0]);
    } catch (e) { console.error('loadRecipes', e); }
  };

  const loadRuns = async (id: number) => {
    try {
      const res = await recipesAPI.getRuns(id);
      setRuns(res.data);
      // If any run is still active, start polling so the sidebar updates automatically
      const hasActive = res.data.some(r => r.status === 'running' || r.status === 'pending');
      if (hasActive) startPolling(id);
    }
    catch { setRuns([]); }
  };

  // ── Polling ───────────────────────────────────────────────────────────────
  const startPolling = (id: number) => {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const res = await recipesAPI.getRuns(id);
        setPreparingRun(false);
        setRuns(res.data);
        // Auto-expand the most-recent active run
        const active = res.data.find(r => r.status === 'running' || r.status === 'pending');
        if (active) setExpandedRunId(active.run_id);
        // Surface dataset-collision warning if the backend flagged one
        for (const run of res.data) {
          const logs = (run.stage_logs as Array<Record<string, unknown>>) || [];
          const collision = logs.find(l => l.dataset_name_collision === true);
          if (collision) {
            setDatasetCollision({
              datasetName: String(collision.dataset_name ?? ''),
              existingSource: String(collision.existing_source ?? ''),
              newSource: String(collision.new_source ?? ''),
            });
            break;
          }
        }
        const stillActive = res.data.some(r => r.status === 'running' || r.status === 'pending');
        if (!stillActive) { clearInterval(pollRef.current!); pollRef.current = null; setRunning(false); }
      } catch { clearInterval(pollRef.current!); pollRef.current = null; }
    }, 1200);   // poll every 1.2 s for near-real-time feel
  };

  // ── Validation ────────────────────────────────────────────────────────────
  const validateRecipe = (): { errors: string[]; warnings: string[] } => {
    const errors: string[] = [];
    const warnings: string[] = [];

    if (!name.trim()) errors.push('Recipe name is required.');
    if (nodes.length === 0) { errors.push('Canvas is empty — add at least one tile.'); return { errors, warnings }; }

    // Required fields per tile type
    for (const node of nodes) {
      const cfg = node.config;
      if (node.tile_type === 'data_source') {
        const link = ((cfg.drive_folder_link ?? cfg.drive_url ?? '') as string).trim();
        if (!link) errors.push('Data Source: Drive folder link is required.');
      }
      if (node.tile_type === 'dataset') {
        if (!(cfg.dataset_name as string)?.trim()) errors.push('Dataset: Dataset name is required.');
      }
      if (node.tile_type === 'embedding') {
        if (!(cfg.embedding_model_id as string)?.trim()) errors.push('Embedding: Choose an embedding model.');
      }
      if (node.tile_type === 'knowledge_base') {
        if (!(cfg.index_name as string)?.trim()) errors.push('Knowledge Base: Index Name is required.');
      }
    }

    // Connectivity: find tiles with no edges at all
    const connectedIds = new Set(edges.flatMap(e => [e.source, e.target]));
    const isolated = nodes.filter(n => !connectedIds.has(n.id));
    if (isolated.length > 0 && nodes.length > 1)
      warnings.push(`${isolated.length} tile(s) are not connected to any edge.`);

    // Meaningful pipeline hints
    const types = new Set(nodes.map(n => n.tile_type));
    if (!types.has('data_source')) warnings.push('No Data Source tile — pipeline has no input.');
    if (!types.has('knowledge_base')) warnings.push('No Knowledge Base tile — pipeline has no vector DB output.');
    if (!types.has('dataset')) warnings.push('No Dataset tile — documents will not be stored.');
    if (!types.has('embedding')) warnings.push('No Embedding tile — add one between Data Processing and Knowledge Base.');
    if (nodes.some((n) => n.tile_type === 'metadata_extraction')) {
      errors.push('Remove the legacy Metadata Extraction tile and use Embedding instead.');
    }

    return { errors, warnings };
  };

  const hydrateFromRecipe = (r: Recipe) => {
    // Stop any active polling from the previous recipe
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    setSelectedId(r.id);
    setName(r.name);
    setDescription(r.description || '');
    setRecipeType((r.recipe_type as 'knowledge_base') || 'knowledge_base');
    const migrated = (r.nodes || []).map((n) =>
      n.tile_type === 'metadata_extraction'
        ? { ...n, tile_type: 'embedding', label: 'Embedding', config: { embedding_model_id: 'google_gemini_embedding_001' } }
        : n,
    );
    setNodes(migrated);
    setEdges(r.edges || []);
    setOnboardStep(null);
    // Clear runs immediately so the previous recipe's runs aren't visible
    setRuns([]);
    setExpandedRunId(null);
    setRunning(false);
    setPreparingRun(false);
    setDatasetCollision(null);
    void loadRuns(r.id);
  };

  const newRecipe = () => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    setSelectedId(null); setName(''); setDescription('');
    setRecipeType('knowledge_base');
    setNodes([]); setEdges([]); setRuns([]); setMsg('');
    setOnboardStep('type');
    setPan({ x: 0, y: 0 }); setZoom(1);
    setConnectFrom(null);
    setNameError(false);
    setRunning(false); setPreparingRun(false);
    setExpandedRunId(null); setDatasetCollision(null);
  };

  const applyTemplate = (use: boolean) => {
    if (use && recipeType === 'knowledge_base') {
      const t = mkTemplate(); setNodes(t.nodes); setEdges(t.edges);
    } else { setNodes([]); setEdges([]); }
    setOnboardStep(null);
  };

  // ── Save / Run ────────────────────────────────────────────────────────────
  const saveRecipe = async () => {
    if (!name.trim()) {
      setNameError(true);
      setMsg('');
      // Scroll the left panel to the name field so the user sees the error
      document.getElementById('recipe-name-input')?.focus();
      return;
    }
    setNameError(false);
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

  const runRecipe = () => {
    if (!name.trim()) {
      setNameError(true);
      document.getElementById('recipe-name-input')?.focus();
      return;
    }
    if (!selectedId) {
      // Auto-save first if not yet saved
      void saveRecipe().then(() => {
        const issues = validateRecipe();
        if (issues.errors.length > 0 || issues.warnings.length > 0) { setValidIssues(issues); return; }
        void doRun();
      });
      return;
    }
    const issues = validateRecipe();
    if (issues.errors.length > 0 || issues.warnings.length > 0) {
      setValidIssues(issues);
      return;
    }
    void doRun();
  };

  const doRun = async () => {
    setValidIssues(null);
    setRunning(true);
    setRunSidebarOpen(true);
    setPreparingRun(true);   // show "Preparing run…" placeholder immediately
    setDatasetCollision(null);
    try {
      const res = await recipesAPI.run(selectedId!);
      const newRun = res.data;
      setPreparingRun(false);
      setRuns((p) => [newRun, ...p]);
      setExpandedRunId(newRun.run_id);
      setMsg('');
      startPolling(selectedId!);
    } catch {
      setPreparingRun(false);
      setMsg('Failed to start run.');
      setRunning(false);
    }
  };

  // ── Node helpers ──────────────────────────────────────────────────────────
  const addTile = (tileType: string, label: string, x: number, y: number) => {
    setNodes((p) => [...p, { id: `node_${crypto.randomUUID()}`, tile_type: tileType, label, x, y, config: {} }]);
  };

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

    const srcNode = nodes.find((n) => n.id === src);

    // Dataset → auto-insert Data Processing, and if target is KB also insert Embedding.
    if (srcNode?.tile_type === 'dataset') {
      const alreadyHasDP = nodes.some(
        (n) => n.tile_type === 'data_processing' && edges.some((e) => e.source === src && e.target === n.id),
      );
      if (!alreadyHasDP) {
        const dpId = `node_${crypto.randomUUID()}`;
        const tgtNode = nodes.find((n) => n.id === tgt);
        const dpX = tgtNode
          ? Math.round((srcNode.x + TW + tgtNode.x) / 2 - TWs / 2)
          : srcNode.x + TW + 60;
        const dpY = srcNode.y + Math.round((TH - THs) / 2);

        if (tgtNode?.tile_type === 'knowledge_base') {
          const embId = `node_${crypto.randomUUID()}`;
          const embX = Math.round((srcNode.x + TW + TWs + tgtNode.x) / 2 - TW / 2);
          const embY = srcNode.y;
          setNodes((p) => [
            ...p,
            {
              id: dpId,
              tile_type: 'data_processing',
              label: 'Data Processing',
              x: dpX,
              y: dpY,
              config: { ocr_mode: 'pymupdf', ocr_endpoint: '' },
            },
            {
              id: embId,
              tile_type: 'embedding',
              label: 'Embedding',
              x: embX,
              y: embY,
              config: { embedding_model_id: 'google_gemini_embedding_001' },
            },
          ]);
          setEdges((p) => [
            ...p,
            { id: `edge_${crypto.randomUUID()}`, source: src, target: dpId },
            { id: `edge_${crypto.randomUUID()}`, source: dpId, target: embId },
            { id: `edge_${crypto.randomUUID()}`, source: embId, target: tgt },
          ]);
          return;
        }

        setNodes((p) => [
          ...p,
          {
            id: dpId,
            tile_type: 'data_processing',
            label: 'Data Processing',
            x: dpX,
            y: dpY,
            config: { ocr_mode: 'pymupdf', ocr_endpoint: '' },
          },
        ]);
        setEdges((p) => [
          ...p,
          { id: `edge_${crypto.randomUUID()}`, source: src, target: dpId },
          { id: `edge_${crypto.randomUUID()}`, source: dpId, target: tgt },
        ]);
        return;
      }
    }

    // Data Processing → Knowledge Base: insert Embedding if missing.
    if (srcNode?.tile_type === 'data_processing') {
      const tgtNode = nodes.find((n) => n.id === tgt);
      if (tgtNode?.tile_type === 'knowledge_base') {
        const hasEmb = nodes.some(
          (n) =>
            n.tile_type === 'embedding' &&
            edges.some((e) => e.source === src && e.target === n.id),
        );
        if (!hasEmb) {
          const embId = `node_${crypto.randomUUID()}`;
          const embX = Math.round((srcNode.x + TWs + tgtNode.x) / 2 - TW / 2);
          const embY = srcNode.y + Math.round((THs - TH) / 2);
          setNodes((p) => [
            ...p,
            {
              id: embId,
              tile_type: 'embedding',
              label: 'Embedding',
              x: embX,
              y: embY,
              config: { embedding_model_id: 'google_gemini_embedding_001' },
            },
          ]);
          setEdges((p) => [
            ...p,
            { id: `edge_${crypto.randomUUID()}`, source: src, target: embId },
            { id: `edge_${crypto.randomUUID()}`, source: embId, target: tgt },
          ]);
          return;
        }
      }
    }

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
  const tileW = (n: RecipeNode) => n.tile_type === 'data_processing' ? TWs : TW;
  const tileH = (n: RecipeNode) => n.tile_type === 'data_processing' ? THs : TH;
  const inPort  = (n: RecipeNode) => ({ x: n.x,           y: n.y + tileH(n) / 2 });
  const outPort = (n: RecipeNode) => ({ x: n.x + tileW(n), y: n.y + tileH(n) / 2 });

  // ── Stage-status helpers ──────────────────────────────────────────────────
  // These are the stage names the backend executor actually emits.
  // Stage names match the backend executor (`embedding` reads/writes run artifact JSONs).
  type StageStatus = 'pending' | 'running' | 'completed' | 'failed';
  const KB_STAGES: TTile[] = ['data_source', 'dataset', 'data_processing', 'embedding', 'knowledge_base'];

  const recipeDatasetName = nodes.find(n => n.tile_type === 'dataset')?.config.dataset_name as string | undefined;
  const recipeIndexName   = nodes.find(n => n.tile_type === 'knowledge_base')?.config.index_name as string | undefined;
  const recipeEmbeddingModelId = nodes.find((n) => n.tile_type === 'embedding')?.config.embedding_model_id as
    string | undefined;

  const stageSubtitle = (stageType: string): string | undefined => {
    if (stageType === 'dataset') return 'Drive download';
    if (stageType === 'data_processing') return 'OCR · token chunks → JSON';
    if (stageType === 'embedding') {
      const id = recipeEmbeddingModelId;
      const dim = id ? embeddingDimByModelId[id] : undefined;
      return dim != null
        ? `Embed chunks → JSON · ${dim}-dim vectors`
        : 'Embed chunks → JSON';
    }
    return undefined;
  };

  const deriveStageStatus = (run: RecipeRun, stageType: string): { status: StageStatus; message?: string } => {
    // Executor logs use { stage, status, details: { reason } } — NOT node_type/level/message
    const L = run.stage_logs as Array<Record<string, unknown>>;

    // Map tile_type → executor stage name (they match for KB pipeline)
    const stageName = stageType; // e.g. 'data_source', 'dataset', etc.

    // All logs for this stage (both started/ok and error entries)
    const stageLogs = L.filter(l => l.stage === stageName);

    // Cancelled stage
    const cancelledLog = stageLogs.find(l => l.status === 'cancelled');
    if (cancelledLog) {
      return { status: 'failed', message: 'Cancelled by user.' };
    }

    // Check for an error entry
    const errorLog = stageLogs.find(l => l.status === 'error');
    if (errorLog) {
      const details = errorLog.details as Record<string, unknown> | undefined;
      const reason  = details?.reason as string | undefined;
      return { status: 'failed', message: reason || String(errorLog.message ?? 'Unknown error') };
    }

    // Completed stage: has a log with status 'ok'
    const hasOk = stageLogs.some(l => l.status === 'ok');
    if (hasOk) return { status: 'completed' };

    // Stage was started but not yet finished
    const hasStarted = stageLogs.some(l => l.status === 'started');
    if (hasStarted) return { status: 'running' };

    // Nothing logged yet — check overall run and predecessor stages
    if (run.status === 'cancelled') return { status: 'pending' };  // not reached yet
    if (run.status === 'completed') return { status: 'completed' };
    if (run.status === 'failed') {
      // If a later stage already logged, this one must have completed
      const idx = KB_STAGES.indexOf(stageType as TTile);
      const laterHasLogs = KB_STAGES.slice(idx + 1).some(s => L.some(l => l.stage === s));
      return { status: laterHasLogs ? 'completed' : 'pending' };
    }
    // Infer "running" for stages after the first only when all prior stages are done.
    // IMPORTANT: idx === 0 must NOT use an empty slice — [].every(...) is always true in JS,
    // which incorrectly showed "Data Source" as running during init / DB work before any log.
    if (run.status === 'running') {
      const idx = KB_STAGES.indexOf(stageType as TTile);
      if (idx > 0) {
        const prevAllDone = KB_STAGES.slice(0, idx).every(s => L.some(l => l.stage === s && l.status === 'ok'));
        if (prevAllDone) return { status: 'running' };
      }
    }
    return { status: 'pending' };
  };

  const formatRunTime = (isoStr: string) => {
    const diff = Math.floor((Date.now() - new Date(isoStr).getTime()) / 1000);
    if (diff < 60)   return `${diff}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    return new Date(isoStr).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };

  // ── Derived ───────────────────────────────────────────────────────────────
  const hexId  = selectedId ? selectedId.toString(16).padStart(8, '0').toUpperCase() : null;
  const dotGap = 24 * zoom;

  // ═══════════════════════════════════════════════════════════════════════════
  // Render
  // ═══════════════════════════════════════════════════════════════════════════
  return (
    <div className="flex flex-col flex-1 overflow-hidden bg-platform-canvas" style={{ height: '100%' }}>

      {/* ── Top Bar ───────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-platform-border bg-platform-canvas backdrop-blur-sm flex-shrink-0">
        <div className="flex items-center gap-3">
          <h2 className="text-sm font-semibold text-platform-ink tracking-tight">Recipe Builder</h2>
        </div>
        <div className="flex items-center gap-1.5">
          {hexId && (
            <span
              className="flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[10px] text-platform-muted font-mono mr-1"
              style={{
                backgroundColor: 'var(--highlight-id-chip-bg)',
                borderColor: 'var(--highlight-id-chip-border)',
              }}
            >
              <Hash size={9} />
              {hexId}
            </span>
          )}
          <button onClick={newRecipe} className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-platform-sidebar hover:bg-platform-hover text-xs font-medium text-platform-ink transition">
            <Plus size={12} /> New
          </button>
          <button onClick={saveRecipe} className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-platform-accent hover:bg-platform-accent-hover text-xs font-medium text-platform-accent-text transition">
            <Save size={12} /> Save
          </button>
          <button
            onClick={runRecipe} disabled={running}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-platform-success hover:opacity-90 disabled:opacity-50 text-xs font-medium text-platform-accent-text transition"
          >
            {running
              ? <><Loader2 size={11} className="animate-spin" /> Running…</>
              : <><Play size={12} fill="currentColor" /> Run Recipe</>
            }
          </button>
          <button
            onClick={() => setRunSidebarOpen(o => !o)}
            title="Toggle run history"
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition border ${
              runSidebarOpen
                ? 'bg-platform-hover border-platform-border-input text-platform-ink'
                : 'bg-platform-sidebar border-platform-border text-platform-muted hover:bg-platform-hover hover:text-platform-ink'
            }`}
          >
            <ClipboardList size={12} />
            {runs.length > 0 && <span className="text-[10px] font-mono">{runs.length}</span>}
          </button>
        </div>
      </div>

      {/* ── Body ──────────────────────────────────────────────────────────── */}
      <div className="flex flex-1 min-h-0">

        {/* Left panel */}
        <div className="w-60 flex-shrink-0 border-r border-platform-border bg-platform-sidebar flex flex-col overflow-hidden">
          <div className="flex-1 overflow-y-auto p-4 space-y-4">

            {/* Recipe selector */}
            <div>
              <label className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">Saved</label>
              <select
                value={selectedId ?? ''}
                onChange={(e) => { const r = recipes.find((x) => x.id === Number(e.target.value)); if (r) hydrateFromRecipe(r); }}
                className="w-full mt-1 bg-platform-sidebar border border-platform-border rounded-lg px-2.5 py-1.5 text-xs text-platform-ink focus:outline-none focus:ring-1 focus:ring-platform-accent"
              >
                <option value="">Select recipe…</option>
                {recipes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </div>

            {/* Name — required */}
            <div>
              <div className="flex items-center justify-between">
                <label className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">
                  Name <span className="text-red-500 normal-case font-normal">*</span>
                </label>
                {nameError && (
                  <span className="text-[9px] text-platform-error font-medium">Required — enter a name to save</span>
                )}
              </div>
              <input
                id="recipe-name-input"
                value={name}
                onChange={(e) => { setName(e.target.value); if (e.target.value.trim()) setNameError(false); }}
                className={`w-full mt-1 bg-platform-sidebar rounded-lg px-2.5 py-1.5 text-xs text-platform-ink focus:outline-none focus:ring-1 placeholder:text-platform-placeholder border transition ${
                  nameError
                    ? 'border-red-500/70 ring-1 ring-red-500/40 placeholder-red-900'
                    : 'border-platform-border focus:ring-platform-accent'
                }`}
                placeholder={nameError ? 'Name is required ↑' : 'My Knowledge Base'}
              />
            </div>

            {/* Description */}
            <div>
              <label className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">Description</label>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full mt-1 bg-platform-sidebar border border-platform-border rounded-lg px-2.5 py-1.5 text-xs text-platform-ink focus:outline-none focus:ring-1 focus:ring-platform-accent placeholder:text-platform-placeholder h-14 resize-none"
                placeholder="Describe this pipeline…"
              />
            </div>

            {/* Type */}
            <div>
              <label className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">Type</label>
              <select
                value={recipeType}
                onChange={(e) => setRecipeType(e.target.value as 'knowledge_base')}
                className="w-full mt-1 bg-platform-sidebar border border-platform-border rounded-lg px-2.5 py-1.5 text-xs text-platform-ink focus:outline-none"
              >
                <option value="knowledge_base">Knowledge Base Recipe</option>
              </select>
            </div>

            {/* Palette */}
            <div>
              <label className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">Palette · drag to canvas</label>
              <div className="mt-2 space-y-1.5">
                {PALETTE.map((t) => {
                  const m = TILE_META[t.tile_type];
                  return (
                    <div
                      key={t.tile_type}
                      draggable
                      onDragStart={(e) => onPaletteDragStart(e, t.tile_type, t.label)}
                      className="flex items-center gap-2.5 px-2.5 py-2 rounded-lg border cursor-grab active:cursor-grabbing hover:shadow-sm transition"
                      style={{ background: m.bg, borderColor: m.border }}
                    >
                      <m.Icon size={12} style={{ color: m.accent, flexShrink: 0 }} />
                      <span className="text-[11px] font-medium" style={{ color: m.accent }}>{m.label}</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Run history shortcut */}
            {selectedId && (
              <div>
                <label className="text-[10px] font-bold text-platform-muted uppercase tracking-widest">Runs</label>
                <button
                  onClick={() => setRunSidebarOpen(true)}
                  className="w-full mt-1.5 flex items-center justify-between px-2.5 py-2 rounded-lg bg-platform-sidebar border border-platform-border hover:bg-platform-hover transition"
                >
                  <span className="text-[11px] text-platform-muted">View run history</span>
                  <span className="text-[10px] text-platform-muted font-mono">{runs.length} run{runs.length !== 1 ? 's' : ''}</span>
                </button>
                {msg && (
                  <p className="text-[11px] mt-2 px-2.5 py-1.5 rounded-lg bg-platform-sidebar text-platform-muted">{msg}</p>
                )}
              </div>
            )}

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
            background: 'var(--bg-sidebar)',
            backgroundImage: `radial-gradient(circle, var(--text-primary) 1.5px, transparent 1.5px)`,
            backgroundSize: `${dotGap}px ${dotGap}px`,
            backgroundPosition: `${pan.x % dotGap}px ${pan.y % dotGap}px`,
            cursor: connectFrom ? 'crosshair' : 'default',
            userSelect: 'none',
            outline: 'none',
          }}
        >
          {/* Step 1 — Recipe type selection */}
          {onboardStep === 'type' && (
            <div className="absolute inset-0 z-20 bg-black/40 backdrop-blur-sm flex items-center justify-center">
              <div className="bg-platform-canvas border border-platform-border rounded-2xl p-6 w-[480px] shadow-2xl">
                <h3 className="font-semibold text-platform-ink mb-1 text-base">Choose a recipe type</h3>
                <p className="text-sm text-platform-muted mb-5">Each recipe type has a different pipeline structure and available tiles.</p>

                {/* Available types */}
                <div className="space-y-2 mb-4">
                  <button
                    onClick={() => { setRecipeType('knowledge_base'); setOnboardStep('template'); }}
                    className="w-full flex items-start gap-3.5 px-4 py-3.5 rounded-xl border border-platform-accent bg-violet-50 hover:bg-platform-sidebar text-left transition group"
                  >
                    <div className="w-9 h-9 rounded-lg bg-platform-sidebar border border-platform-accent flex items-center justify-center flex-shrink-0 mt-0.5">
                      <BookOpen size={17} className="text-platform-accent" />
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-platform-ink group-hover:text-platform-ink">Knowledge Base Recipe</div>
                      <div className="text-xs text-platform-muted mt-0.5 leading-relaxed">
                        Ingest from Google Drive, write OCR+chunk JSONs per run, embed via the Embedding tile, then push vectors to Qdrant.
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
                      className="w-full flex items-start gap-3.5 px-4 py-3.5 rounded-xl border border-platform-border bg-platform-sidebar/20 opacity-45 cursor-not-allowed"
                    >
                      <div className="w-9 h-9 rounded-lg bg-platform-sidebar border border-platform-border flex items-center justify-center flex-shrink-0 mt-0.5">
                        <Plus size={14} className="text-platform-muted" />
                      </div>
                      <div>
                        <div className="text-sm font-semibold text-platform-muted">{t.label} <span className="text-[10px] font-normal text-platform-muted ml-1">Coming soon</span></div>
                        <div className="text-xs text-platform-muted mt-0.5 leading-relaxed">{t.desc}</div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex justify-end">
                  <button onClick={() => setOnboardStep(null)} className="px-3 py-1.5 rounded-lg text-xs text-platform-muted hover:text-platform-muted transition">
                    Skip → open empty canvas
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Step 2 — Template choice (shown after type is picked) */}
          {onboardStep === 'template' && (
            <div className="absolute inset-0 z-20 bg-black/40 backdrop-blur-sm flex items-center justify-center">
              <div className="bg-platform-canvas border border-platform-border rounded-2xl p-6 w-[420px] shadow-2xl">
                <div className="w-10 h-10 rounded-xl bg-violet-100 border border-platform-accent flex items-center justify-center mb-4">
                  <BookOpen size={18} className="text-platform-accent" />
                </div>
                <div className="text-[10px] font-bold text-platform-accent uppercase tracking-widest mb-1">Knowledge Base Recipe</div>
                <h3 className="font-semibold text-platform-ink mb-1">Start with a template?</h3>
                <p className="text-sm text-platform-muted mb-5 leading-relaxed">
                  Load the pre-built pipeline:<br />
                  <span className="text-platform-muted font-medium text-xs">Data Source → Dataset → Data Processing → Embedding → Knowledge Base</span>
                </p>
                <div className="flex gap-2">
                  <button
                    onClick={() => setOnboardStep('type')}
                    className="px-3 py-2 rounded-lg text-xs text-platform-muted hover:text-platform-muted transition"
                  >
                    ← Back
                  </button>
                  <div className="flex gap-2 ml-auto">
                    <button onClick={() => applyTemplate(false)} className="px-4 py-2 rounded-lg bg-platform-sidebar hover:bg-platform-hover text-sm transition">
                      Start empty
                    </button>
                    <button onClick={() => applyTemplate(true)} className="px-4 py-2 rounded-lg bg-platform-accent hover:bg-platform-accent-hover text-sm font-medium text-platform-accent-text transition">
                      Use template
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Connecting-mode hint */}
          {connectFrom && (
            <div className="absolute top-3 left-1/2 -translate-x-1/2 z-10 px-3 py-1.5 rounded-full bg-platform-accent/95 backdrop-blur text-xs text-platform-accent-text shadow-lg pointer-events-none">
              Click the <strong>input port ●</strong> on a tile to connect &nbsp;·&nbsp; <kbd className="bg-white/25 px-1.5 rounded text-[10px]">Esc</kbd> to cancel
            </div>
          )}

          {/* Empty-state hint */}
          {!onboardStep && nodes.length === 0 && (
            <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
              <div className="text-center opacity-20">
                <BookOpen size={44} className="mx-auto mb-3 text-platform-muted" />
                <p className="text-sm text-platform-muted">Drag tiles from the palette to build your pipeline</p>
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
                          <circle r={9} fill="#ffffff" stroke="#d4d4d4" />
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
              const isDP      = node.tile_type === 'data_processing';
              const tw        = isDP ? TWs : TW;
              const th        = isDP ? THs : TH;

              return (
                <div key={node.id} style={{ position: 'absolute', left: node.x, top: node.y, width: tw, height: th }}>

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
                      position: 'absolute', left: -PR, top: th / 2 - PR,
                      width: PR * 2, height: PR * 2, borderRadius: '50%', zIndex: 10,
                      background: connectFrom && connectFrom !== node.id ? m.accent : '#ffffff',
                      border: `2px solid ${connectFrom && connectFrom !== node.id ? m.accent : m.border}`,
                      cursor: connectFrom ? 'crosshair' : 'default',
                      boxShadow: connectFrom && connectFrom !== node.id ? `0 0 12px ${m.accent}66` : 'none',
                      transition: 'all 0.15s',
                    }}
                  />

                  {/* ── Tile body ──────────────────────────────────────────── */}
                  {isDP ? (
                    /* Small pill tile for Data Processing */
                    <div
                      onMouseDown={(e) => handleNodeDown(e, node)}
                      onMouseUp={(e) => handleNodeUp(e, node)}
                      style={{
                        width: '100%', height: '100%',
                        background: m.bg,
                        border: `1.5px solid ${isConnSrc ? m.accent : m.border}`,
                        borderRadius: th / 2,           // full pill shape
                        cursor: 'grab',
                        boxShadow: isConnSrc
                          ? `0 0 0 2px ${m.accent}55, 0 4px 14px rgba(15,23,42,0.08)`
                          : `0 2px 10px rgba(15,23,42,0.07), inset 0 1px 0 rgba(255,255,255,0.85)`,
                        transition: 'box-shadow 0.15s, border-color 0.15s',
                        position: 'relative', overflow: 'hidden',
                        display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                        padding: '0 10px 0 8px',
                      }}
                    >
                      {/* inner glow accent */}
                      <div style={{ position: 'absolute', inset: 0, background: `linear-gradient(90deg, color-mix(in srgb, ${m.accent} 12%, transparent) 0%, transparent 70%)`, pointerEvents: 'none', borderRadius: 'inherit' }} />
                      <div style={{ width: 20, height: 20, borderRadius: 10, background: `color-mix(in srgb, ${m.accent} 24%, transparent)`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, position: 'relative', zIndex: 1 }}>
                        <m.Icon size={10} style={{ color: m.accent }} />
                      </div>
                      <span style={{ fontSize: 10, fontWeight: 600, color: 'var(--text-primary)', whiteSpace: 'nowrap', position: 'relative', zIndex: 1, letterSpacing: '0.01em' }}>
                        {m.label}
                      </span>
                      {/* delete */}
                      <button
                        onMouseDown={(e) => e.stopPropagation()}
                        onClick={(e) => { e.stopPropagation(); delNode(node.id); }}
                        style={{
                          position: 'absolute', top: 3, right: 4,
                          width: 14, height: 14, borderRadius: 7, border: 'none',
                          background: 'transparent', cursor: 'pointer',
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          color: 'var(--text-muted)', zIndex: 2,
                        }}
                        className="hover:!text-platform-error transition"
                      >
                        <X size={7} />
                      </button>
                    </div>
                  ) : (
                    /* Normal tile */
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
                          ? `0 0 0 2px ${m.accent}55, 0 8px 24px rgba(15,23,42,0.1)`
                          : '0 4px 16px rgba(15,23,42,0.08)',
                        transition: 'box-shadow 0.15s, border-color 0.15s',
                        position: 'relative',
                        overflow: 'hidden',
                      }}
                    >
                      <div style={{ position: 'absolute', inset: 0, background: `linear-gradient(135deg, color-mix(in srgb, ${m.accent} 10%, transparent) 0%, transparent 60%)`, pointerEvents: 'none' }} />
                      <button
                        onMouseDown={(e) => e.stopPropagation()}
                        onClick={(e) => { e.stopPropagation(); delNode(node.id); }}
                        style={{
                          position: 'absolute', top: 5, right: 5,
                          width: 18, height: 18, borderRadius: 5, border: 'none',
                          background: 'rgba(0,0,0,0.04)', cursor: 'pointer',
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          color: 'var(--text-muted)', zIndex: 2,
                        }}
                        className="hover:!bg-red-500/25 hover:!text-platform-error transition"
                      >
                        <X size={9} />
                      </button>
                      <div style={{ padding: '10px 26px 10px 10px', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: 5, position: 'relative', zIndex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                          <div style={{ width: 27, height: 27, borderRadius: 7, background: `color-mix(in srgb, ${m.accent} 22%, transparent)`, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                            <m.Icon size={13} style={{ color: m.accent }} />
                          </div>
                          <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-primary)', lineHeight: 1.2 }}>
                            {m.label}
                          </span>
                        </div>
                        <span style={{ fontSize: 10, color: 'var(--text-muted)', paddingLeft: 34, lineHeight: 1.3, overflow: 'hidden', whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>
                          {node.tile_type === 'embedding'
                            ? (() => {
                                const id = String(node.config.embedding_model_id ?? '');
                                const dim = id ? embeddingDimByModelId[id] : undefined;
                                const base = id ? id.replace(/_/g, ' ') : 'Select model';
                                return dim != null ? `${base} · ${dim}-dim` : base;
                              })()
                            : m.sub(node.config)}
                        </span>
                      </div>
                    </div>
                  )}

                  {/* Output port (right) */}
                  <div
                    onMouseDown={(e) => e.stopPropagation()}
                    onClick={(e) => {
                      e.stopPropagation();
                      setConnectFrom(node.id);
                      setConnectMouse(outPort(node));
                    }}
                    style={{
                      position: 'absolute', right: -PR, top: th / 2 - PR,
                      width: PR * 2, height: PR * 2, borderRadius: '50%', zIndex: 10,
                      background: isConnSrc ? m.accent : '#ffffff',
                      border: `2px solid ${isConnSrc ? m.accent : m.border}`,
                      cursor: 'crosshair',
                      boxShadow: isConnSrc ? `0 0 14px ${m.accent}66` : 'none',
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
              className="w-8 h-8 rounded-lg bg-platform-sidebar/90 border border-platform-border flex items-center justify-center hover:bg-platform-hover transition text-platform-muted text-base leading-none"
              title="Zoom in"
            >+</button>
            <button
              onClick={() => { const nz = Math.max(zoom * 0.8, 0.2); const cx = viewRef.current!.offsetWidth / 2; const cy = viewRef.current!.offsetHeight / 2; const cxC = (cx - pan.x) / zoom; const cyC = (cy - pan.y) / zoom; setPan({ x: cx - cxC * nz, y: cy - cyC * nz }); setZoom(nz); }}
              className="w-8 h-8 rounded-lg bg-platform-sidebar/90 border border-platform-border flex items-center justify-center hover:bg-platform-hover transition text-platform-muted text-base leading-none"
              title="Zoom out"
            >−</button>
            <button
              onClick={() => { setPan({ x: 0, y: 0 }); setZoom(1); }}
              className="w-8 h-8 rounded-lg bg-platform-sidebar/90 border border-platform-border flex items-center justify-center hover:bg-platform-hover transition text-platform-muted text-[9px] font-mono"
              title="Reset view"
            >1:1</button>
          </div>

          {/* Zoom badge */}
          <div className="absolute bottom-4 left-4 z-10 px-2 py-1 rounded-md bg-platform-sidebar/70 border border-platform-border text-[10px] text-platform-muted font-mono">
            {Math.round(zoom * 100)}%
          </div>
        </div>

        {/* ── Run Sidebar ──────────────────────────────────────────────── */}
        {runSidebarOpen && (
          <div className="w-80 flex-shrink-0 flex flex-col border-l border-platform-border bg-platform-canvas/60 backdrop-blur-sm overflow-hidden">
            {/* sidebar header */}
            <div className="flex items-center justify-between px-4 py-3 border-b border-platform-border flex-shrink-0">
              <div className="flex items-center gap-2">
                <ClipboardList size={13} className="text-platform-muted" />
                <span className="text-xs font-semibold text-platform-ink">Recipe Runs</span>
                {running && <Loader2 size={11} className="animate-spin text-platform-success ml-1" />}
              </div>
              <button onClick={() => setRunSidebarOpen(false)} className="text-platform-muted hover:text-platform-muted transition">
                <X size={14} />
              </button>
            </div>

            {/* run list */}
            <div className="flex-1 overflow-y-auto p-3 space-y-2">

              {/* Dataset-collision warning banner */}
              {datasetCollision && (
                <div className="rounded-xl border border-platform-warning/40 bg-platform-warning/10 px-3 py-2.5 space-y-1">
                  <div className="flex items-center gap-1.5">
                    <AlertTriangle size={11} className="text-platform-warning flex-shrink-0" />
                    <span className="text-[10px] font-semibold text-platform-warning">Dataset source changed</span>
                  </div>
                  <p className="text-[9px] text-platform-warning leading-relaxed">
                    <span className="font-mono text-platform-warning">{datasetCollision.datasetName}</span> previously pointed to a different source. The existing record will be updated.
                  </p>
                  <button
                    onClick={() => setDatasetCollision(null)}
                    className="text-[9px] text-amber-600 hover:text-platform-warning underline mt-1"
                  >Dismiss</button>
                </div>
              )}

              {/* Preparing run placeholder — shown immediately when Run is pressed */}
              {preparingRun && (
                <div className="rounded-xl border border-platform-warning/30 bg-platform-warning/10 px-3 py-3 flex items-center gap-2.5">
                  <Loader2 size={14} className="animate-spin text-platform-warning flex-shrink-0" />
                  <div>
                    <div className="text-[10px] font-semibold text-platform-warning">Preparing run…</div>
                    <div className="text-[9px] text-platform-muted mt-0.5">Queuing recipe for execution</div>
                  </div>
                </div>
              )}

              {!preparingRun && runs.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-32 text-center">
                  <ClipboardList size={22} className="text-platform-muted mb-2" />
                  <p className="text-xs text-platform-muted">No runs yet.</p>
                  <p className="text-[10px] text-platform-muted mt-1">Press "Run Recipe" to start.</p>
                </div>
              ) : runs.map((run) => {
                const isExpanded = expandedRunId === run.run_id;
                const runStatusKey = String(run.status ?? '').toLowerCase().trim();
                const isActive = runStatusKey === 'running' || runStatusKey === 'pending' || runStatusKey === 'created';
                /** Inline colors so status always picks up palette (in addition to dot + expanded grid). */
                const runStatusColor =
                  runStatusKey === 'completed' ? 'var(--success)'
                  : runStatusKey === 'failed' ? 'var(--error)'
                  : runStatusKey === 'cancelled' ? 'var(--text-muted)'
                  : runStatusKey === 'running' || runStatusKey === 'created' ? 'var(--warning)'
                  : 'var(--text-muted)';
                const statusDot = runStatusKey === 'completed' ? 'bg-platform-success'
                  : runStatusKey === 'failed'    ? 'bg-platform-error'
                  : runStatusKey === 'cancelled' ? 'bg-platform-muted'
                  : runStatusKey === 'running' || runStatusKey === 'created' ? 'bg-platform-warning animate-pulse'
                  : 'bg-platform-muted animate-pulse';

                const cancelRun = async (e: React.MouseEvent) => {
                  e.stopPropagation();
                  try {
                    await recipesAPI.cancelRun(selectedId!, run.run_id);
                    // Optimistic update — polling will sync the real state
                    setRuns(p => p.map(r => r.run_id === run.run_id ? { ...r, status: 'cancelled' } : r));
                  } catch { /* ignore — polling will correct state */ }
                };

                return (
                  <div key={run.run_id} className={`rounded-xl border overflow-hidden transition ${
                    isActive ? 'border-platform-warning/40 bg-platform-warning/10' : 'border-platform-border bg-platform-sidebar/40'
                  }`}>
                    {/* run header row */}
                    <button
                      className="w-full flex items-center gap-2.5 px-3 py-2.5 text-left hover:bg-platform-hover/30 transition"
                      onClick={() => setExpandedRunId(isExpanded ? null : run.run_id)}
                    >
                      <div className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${statusDot}`} />
                      <div className="flex-1 min-w-0">
                        <div className="text-[10px] font-mono text-platform-muted truncate">{run.run_id}</div>
                        <div
                          className="text-[9px] font-medium mt-0.5 capitalize"
                          style={{ color: runStatusColor }}
                        >
                          {run.status}
                        </div>
                      </div>
                      <span className="text-[9px] text-platform-muted flex-shrink-0">{formatRunTime(run.created_at)}</span>
                      {/* Stop button — only shown for active runs */}
                      {isActive && (
                        <button
                          title="Stop this run"
                          onClick={cancelRun}
                          className="ml-1 flex-shrink-0 p-0.5 rounded hover:bg-red-900/40 text-platform-error hover:text-platform-error transition"
                        >
                          <Square size={10} fill="currentColor" />
                        </button>
                      )}
                      <ChevronDown size={10} className={`text-platform-muted flex-shrink-0 transition-transform ${isExpanded ? 'rotate-180' : ''}`} />
                    </button>

                    {/* expanded details */}
                    {isExpanded && (
                      <div className="border-t border-platform-border/40 px-3 pt-3 pb-3 space-y-3">

                        {/* meta grid */}
                        <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[10px]">
                          {[
                            ['Run ID',   run.run_id],
                            ['Status',   run.status],
                            ['Dataset', (run.run_metadata?.dataset_name as string) || recipeDatasetName || '—'],
                            ['Qdrant index', (run.run_metadata?.index_name as string) || recipeIndexName || '—'],
                            ['Embeddings', (run.run_metadata?.embedding_provider as string) || '—'],
                            [
                              'Embed model',
                              (() => {
                                const apiModel = (run.run_metadata?.embedding_model as string) || '';
                                const idFallback = recipeEmbeddingModelId || '';
                                const dim =
                                  (apiModel ? embeddingDimByApiModel[apiModel] : undefined) ??
                                  (idFallback ? embeddingDimByModelId[idFallback] : undefined);
                                const label = apiModel || idFallback || '—';
                                return dim != null ? `${label} (${dim}-dim)` : label;
                              })(),
                            ],
                            ['Files',    (run.run_metadata?.file_count   as string | number) ?? '—'],
                            ['Started',  new Date(run.created_at).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' })],
                          ].map(([k, v]) => (
                            <React.Fragment key={String(k)}>
                              <span className="text-platform-muted whitespace-nowrap">{k}</span>
                              <span
                                className={`font-mono truncate ${k === 'Status' ? '' : 'text-platform-muted'}`}
                                style={k === 'Status' ? { color: runStatusColor } : undefined}
                              >
                                {String(v)}
                              </span>
                            </React.Fragment>
                          ))}
                        </div>

                          {/* stage pipeline */}
                        <div>
                          <div className="text-[9px] font-bold text-platform-muted uppercase tracking-widest mb-2">Stage Pipeline</div>
                          <div className="space-y-1.5">
                            {KB_STAGES.map((stageType, idx) => {
                              const sm   = TILE_META[stageType];
                              const { status: sStatus, message: sMsg } = deriveStageStatus(run, stageType);
                              const subtitle = stageSubtitle(stageType);
                              return (
                                <div key={stageType} className="relative">
                                  {/* connector line */}
                                  {idx < KB_STAGES.length - 1 && (
                                    <div className="absolute left-[14px] top-[30px] w-px h-3 bg-platform-border z-0" />
                                  )}
                                  <div className={`relative z-10 flex items-start gap-2.5 px-2.5 py-2 rounded-lg border transition ${
                                    sStatus === 'running'   ? 'bg-platform-warning/10 border-platform-warning/25'
                                    : sStatus === 'failed'  ? 'bg-platform-error/10 border-platform-error/30'
                                    : sStatus === 'completed' ? 'border-platform-success/30 bg-platform-success/5'
                                    : 'border-transparent bg-transparent'
                                  }`}>
                                    {/* status icon */}
                                    <div className="flex-shrink-0 mt-0.5">
                                      {sStatus === 'completed' && <CheckCircle2 size={14} className="text-platform-success" />}
                                      {sStatus === 'failed'    && <AlertTriangle size={14} className="text-platform-error" />}
                                      {sStatus === 'running'   && <Loader2 size={14} className="animate-spin text-platform-warning" />}
                                      {sStatus === 'pending'   && (
                                        <div className="w-3.5 h-3.5 rounded-full border-2 border-platform-border mt-0.5" />
                                      )}
                                    </div>
                                    <div className="flex-1 min-w-0">
                                      <div className="flex items-center gap-1.5">
                                        <sm.Icon size={9} style={{ color: sm.accent }} />
                                        <span className={`text-[10px] font-semibold ${
                                          sStatus === 'completed' ? 'text-platform-ink'
                                          : sStatus === 'running'   ? 'text-platform-warning'
                                          : sStatus === 'failed'    ? 'text-platform-error'
                                          : 'text-platform-muted'
                                        }`}>
                                          {sm.label}
                                        </span>
                                        {sStatus === 'running' && (
                                          <span className="text-[9px] text-amber-500 animate-pulse ml-auto">processing…</span>
                                        )}
                                        {sStatus === 'completed' && (
                                          <span className="text-[9px] text-emerald-600 ml-auto font-mono">✓ done</span>
                                        )}
                                      </div>
                                      {subtitle && sStatus !== 'failed' && (
                                        <p className="text-[9px] text-platform-muted mt-0.5">{subtitle}</p>
                                      )}
                                      {/* Error reason — shown prominently in a red callout */}
                                      {sStatus === 'failed' && sMsg && (
                                        <div className="mt-1.5 px-2 py-1.5 rounded-md bg-red-950/60 border border-red-700/40">
                                          <p className="text-[9px] text-platform-error font-mono leading-relaxed break-words">{sMsg}</p>
                                        </div>
                                      )}
                                      {sStatus === 'failed' && !sMsg && (
                                        <p className="text-[9px] text-platform-error mt-0.5">Stage failed — check backend logs for details.</p>
                                      )}
                                    </div>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Config modal */}
      {editNode && (
        <ConfigModal
          node={editNode}
          onClose={() => setEditNode(null)}
          onSave={(nodeId, cfg) => { updateConfig(nodeId, cfg); setEditNode(null); }}
        />
      )}

      {/* ── Validation Modal ────────────────────────────────────────────────── */}
      {validIssues && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm">
          <div className="bg-platform-canvas border border-platform-border rounded-2xl w-[440px] shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-platform-border flex items-center gap-2.5">
              <AlertTriangle size={16} className="text-platform-warning flex-shrink-0" />
              <h3 className="text-sm font-semibold text-platform-ink">Recipe validation</h3>
            </div>
            <div className="px-5 py-4 space-y-3 max-h-80 overflow-y-auto">
              {validIssues.errors.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold text-platform-error uppercase tracking-widest mb-1.5">Blocking errors</p>
                  <ul className="space-y-1.5">
                    {validIssues.errors.map((e, i) => (
                      <li key={i} className="flex items-start gap-2 px-3 py-2 rounded-lg bg-red-950/40 border border-red-800/40">
                        <AlertTriangle size={11} className="text-platform-error flex-shrink-0 mt-0.5" />
                        <span className="text-xs text-platform-error">{e}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {validIssues.warnings.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold text-platform-warning uppercase tracking-widest mb-1.5">Warnings</p>
                  <ul className="space-y-1.5">
                    {validIssues.warnings.map((w, i) => (
                      <li key={i} className="flex items-start gap-2 px-3 py-2 rounded-lg bg-amber-950/40 border border-amber-800/40">
                        <AlertTriangle size={11} className="text-platform-warning flex-shrink-0 mt-0.5" />
                        <span className="text-xs text-platform-warning">{w}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <div className="px-5 py-3.5 border-t border-platform-border flex items-center justify-end gap-2">
              <button
                onClick={() => setValidIssues(null)}
                className="px-4 py-1.5 rounded-lg bg-platform-sidebar hover:bg-platform-hover text-sm text-platform-muted transition"
              >
                Fix Issues
              </button>
              {validIssues.errors.length === 0 && (
                <button
                  onClick={() => void doRun()}
                  className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-sm font-semibold text-platform-ink transition"
                >
                  Run Anyway
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default RecipeBuilder;
