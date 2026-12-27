import React from 'react';

export function PolyglotArchitectureSVG() {
  return (
    <div className="theme-card rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 overflow-x-auto">
      <div className="text-xs font-mono uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-3">
        Figure 1 — Polyglot Multi-Agent System Architecture
      </div>
      <svg viewBox="0 0 860 230" className="w-full min-w-[640px] h-auto" role="img" aria-label="Polyglot Multi-Agent Architecture Diagram">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981" />
          </marker>
        </defs>

        <rect x="20" y="75" width="160" height="80" rx="10" fill="#0f172a" stroke="#10b981" strokeWidth="2" />
        <text x="100" y="106" textAnchor="middle" fill="#f8fafc" fontSize="13" fontWeight="600">web-academy</text>
        <text x="100" y="126" textAnchor="middle" fill="#94a3b8" fontSize="11">React + Vite (:5173)</text>
        <text x="100" y="142" textAnchor="middle" fill="#10b981" fontSize="10">SSE / Offline Demo</text>

        <rect x="240" y="65" width="190" height="100" rx="10" fill="#0f172a" stroke="#38bdf8" strokeWidth="2" />
        <text x="335" y="98" textAnchor="middle" fill="#f8fafc" fontSize="13" fontWeight="600">svc-adk-orchestrator-go</text>
        <text x="335" y="118" textAnchor="middle" fill="#94a3b8" fontSize="11">Go ADK v2 (:8000)</text>
        <text x="335" y="136" textAnchor="middle" fill="#38bdf8" fontSize="10">Coordinator + HITL Gate</text>
        <text x="335" y="152" textAnchor="middle" fill="#94a3b8" fontSize="10">/api/chat • /api/harness</text>

        <rect x="500" y="18" width="185" height="60" rx="8" fill="#0f172a" stroke="#f59e0b" strokeWidth="1.5" />
        <text x="592" y="42" textAnchor="middle" fill="#f8fafc" fontSize="12" fontWeight="600">svc-rag-python (:8001)</text>
        <text x="592" y="60" textAnchor="middle" fill="#fbbf24" fontSize="10">Search Docs + Gemma Router</text>

        <rect x="500" y="92" width="185" height="60" rx="8" fill="#0f172a" stroke="#a78bfa" strokeWidth="1.5" />
        <text x="592" y="116" textAnchor="middle" fill="#f8fafc" fontSize="12" fontWeight="600">svc-mcp-go (:8002)</text>
        <text x="592" y="134" textAnchor="middle" fill="#c4b5fd" fontSize="10">JSON-RPC 2.0 • HMAC Token</text>

        <rect x="500" y="166" width="185" height="52" rx="8" fill="#0f172a" stroke="#f43f5e" strokeWidth="1.5" />
        <text x="592" y="188" textAnchor="middle" fill="#f8fafc" fontSize="12" fontWeight="600">svc-evals-python (:8003)</text>
        <text x="592" y="205" textAnchor="middle" fill="#fb7185" fontSize="10">16 Golden Cases • OTel</text>

        <rect x="735" y="55" width="110" height="120" rx="10" fill="#064e3b" stroke="#10b981" strokeWidth="2" />
        <text x="790" y="88" textAnchor="middle" fill="#ecfdf5" fontSize="12" fontWeight="700">Google SDK</text>
        <text x="790" y="110" textAnchor="middle" fill="#a7f3d0" fontSize="10">Gemini 2.5 Pro</text>
        <text x="790" y="128" textAnchor="middle" fill="#a7f3d0" fontSize="10">Gemma 3 SLM</text>
        <text x="790" y="146" textAnchor="middle" fill="#a7f3d0" fontSize="10">text-embedding-004</text>

        <line x1="180" y1="115" x2="236" y2="115" stroke="#10b981" strokeWidth="2" markerEnd="url(#arrow)" />
        <line x1="430" y1="95" x2="496" y2="48" stroke="#10b981" strokeWidth="1.8" markerEnd="url(#arrow)" />
        <line x1="430" y1="115" x2="496" y2="122" stroke="#10b981" strokeWidth="1.8" markerEnd="url(#arrow)" />
        <line x1="430" y1="138" x2="496" y2="192" stroke="#10b981" strokeWidth="1.8" markerEnd="url(#arrow)" />
        <line x1="685" y1="48" x2="731" y2="95" stroke="#10b981" strokeWidth="1.5" markerEnd="url(#arrow)" />
        <line x1="685" y1="122" x2="731" y2="115" stroke="#10b981" strokeWidth="1.5" markerEnd="url(#arrow)" />
      </svg>
    </div>
  );
}

export function HybridRagPipelineSVG() {
  const steps = [
    { x: 16, num: '1', title: 'You Ask', sub: '"Why is checkout slow?"', stroke: '#38bdf8' },
    { x: 222, num: '2', title: 'Search Docs', sub: 'Pick top matching snippets', stroke: '#f59e0b' },
    { x: 428, num: '3', title: 'Build Prompt', sub: 'Question + those snippets', stroke: '#a78bfa' },
    { x: 634, num: '4', title: 'Model Answers', sub: 'Reply with source links', stroke: '#10b981' },
  ];

  return (
    <div className="theme-card rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 overflow-x-auto">
      <div className="text-xs font-mono uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-3">
        Figure 2 — RAG in 4 Simple Steps (Search First, Then Answer)
      </div>
      <svg viewBox="0 0 820 110" className="w-full min-w-[600px] h-auto" role="img" aria-label="RAG in 4 Simple Steps">
        <defs>
          <marker id="arrow2" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981" />
          </marker>
        </defs>
        {steps.map((s, i) => (
          <g key={s.num}>
            <rect x={s.x} y={16} width="170" height="78" rx="10" fill="#0f172a" stroke={s.stroke} strokeWidth="1.8" />
            <text x={s.x + 85} y={40} textAnchor="middle" fill={s.stroke} fontSize="11" fontWeight="700">STEP {s.num}</text>
            <text x={s.x + 85} y={60} textAnchor="middle" fill="#f8fafc" fontSize="13" fontWeight="600">{s.title}</text>
            <text x={s.x + 85} y={78} textAnchor="middle" fill="#94a3b8" fontSize="10.5">{s.sub}</text>
            {i < steps.length - 1 && (
              <line x1={s.x + 170} y1={55} x2={s.x + 202} y2={55} stroke="#10b981" strokeWidth="2" markerEnd="url(#arrow2)" />
            )}
          </g>
        ))}
      </svg>
    </div>
  );
}
