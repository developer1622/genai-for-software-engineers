import React, { useEffect, useRef, useState } from 'react';
import html2canvas from 'html2canvas';
import { jsPDF } from 'jspdf';
import {
  Activity,
  Check,
  Copy,
  Download,
  Moon,
  Server,
  Sun,
  Terminal,
  WifiOff,
} from 'lucide-react';
import {
  CONCEPTS,
  EUREKA_MAPPINGS,
  EVOLUTION_TIMELINE,
  INDUSTRY_BLUEPRINTS,
} from './data/curriculum';
import { HybridRagPipelineSVG, PolyglotArchitectureSVG } from './components/Infographics';

const NAV_ITEMS = [
  { id: 'overview', label: 'Overview' },
  { id: 'os-mapping', label: 'OS to GenAI Map' },
  { id: 'timeline', label: 'Evolution Timeline' },
  ...CONCEPTS.map((c) => ({ id: c.id, label: `${c.number}  ${c.title.split(':')[0]}` })),
  { id: 'blueprints', label: 'Industry Blueprints' },
  { id: 'ollama-local', label: 'Local Ollama + Go' },
  { id: 'references', label: 'Callouts & Papers' },
];

export default function App() {
  const [darkMode, setDarkMode] = useState(true);
  const [backendLive, setBackendLive] = useState(false);
  const [activeIndustry, setActiveIndustry] = useState('fintech');
  const [activeSection, setActiveSection] = useState('overview');
  const [exporting, setExporting] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [sandboxTrace, setSandboxTrace] = useState<string[]>([]);
  const exportRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', darkMode);
  }, [darkMode]);

  useEffect(() => {
    const checkBackend = async () => {
      try {
        const res = await fetch('http://localhost:8000/api/health', { signal: AbortSignal.timeout(1200) });
        setBackendLive(res.ok);
      } catch {
        setBackendLive(false);
      }
    };
    checkBackend();
  }, []);

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1500);
  };

  const jumpTo = (id: string) => {
    setActiveSection(id);
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const runSandbox = (industryId: string) => {
    const bp = INDUSTRY_BLUEPRINTS.find((b) => b.id === industryId) ?? INDUSTRY_BLUEPRINTS[0];
    setSandboxTrace([
      `1. router.classify -> model=gemma-3-4b-it industry=${bp.id} service=${bp.service}`,
      `2. rag.search -> BM25 + text-embedding-004 + RRF(k=60) query="${bp.ragQuery}"`,
      `3. mcp.tools/call -> check_escalation_policy -> minted HMAC token`,
      `4. result -> ${bp.sampleResponse} [${backendLive ? 'LIVE :8000' : 'DEMO MODE'}]`,
    ]);
  };

  const exportSinglePagePdf = async () => {
    if (!exportRef.current || exporting) return;
    setExporting(true);
    const el = exportRef.current;
    const prevDark = darkMode;
    try {
      el.classList.add('pdf-export-mode');
      await new Promise((r) => setTimeout(r, 120));

      const width = el.scrollWidth;
      const height = el.scrollHeight;
      const canvas = await html2canvas(el, {
        scale: 1.5,
        backgroundColor: '#ffffff',
        windowWidth: width,
        windowHeight: height,
        useCORS: true,
      });
      const imgData = canvas.toDataURL('image/png');
      const pdf = new jsPDF({
        orientation: height > width ? 'portrait' : 'landscape',
        unit: 'px',
        format: [width, height],
      });
      pdf.addImage(imgData, 'PNG', 0, 0, width, height);
      pdf.save('Intro-to-GenAI-Driven-Engineering-Complete-Guide.pdf');
    } finally {
      el.classList.remove('pdf-export-mode');
      setDarkMode(prevDark);
      setExporting(false);
    }
  };

  const visibleBlueprints = exporting
    ? INDUSTRY_BLUEPRINTS
    : INDUSTRY_BLUEPRINTS.filter((b) => b.id === activeIndustry);

  return (
    <div className="min-h-screen bg-white text-black dark:bg-[#000000] dark:text-white transition-colors duration-300 ease-base">
      {/* Top Bar */}
      <header className="sticky top-0 z-50 border-b border-zinc-200 dark:border-[#272727] bg-white/90 dark:bg-[#000000]/90 backdrop-blur">
        <div className="px-6 h-14 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-7 h-7 rounded-md bg-emerald-600 text-white flex items-center justify-center shrink-0">
              <Terminal className="w-4 h-4" />
            </div>
            <div className="truncate">
              <div className="text-sm font-semibold truncate">GenAI Engineering Field Guide</div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Google stack • Go & Python</div>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <div
              className={`hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${
                backendLive
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                  : 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
              }`}
            >
              {backendLive ? <Server className="w-3.5 h-3.5" /> : <WifiOff className="w-3.5 h-3.5" />}
              <span>{backendLive ? 'Backend live (:8000)' : 'Offline demo'}</span>
            </div>

            <button
              onClick={() => setDarkMode((d) => !d)}
              className="p-2 rounded-md border border-slate-200 dark:border-slate-800 hover:bg-slate-100 dark:hover:bg-slate-900"
              aria-label="Toggle color theme"
            >
              {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>

            <button
              onClick={exportSinglePagePdf}
              disabled={exporting}
              className="flex items-center gap-2 px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold disabled:opacity-60"
            >
              <Download className="w-4 h-4" />
              <span>{exporting ? 'Exporting...' : 'PDF'}</span>
            </button>
          </div>
        </div>
      </header>

      <div className="flex">
        {/* Left Navigation Sidebar */}
        {!exporting && (
          <aside className="hidden lg:block w-64 shrink-0 border-r border-slate-200 dark:border-slate-800 sticky top-14 h-[calc(100vh-3.5rem)] overflow-y-auto p-4 bg-white dark:bg-slate-950">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 px-2 mb-3">
              Contents
            </div>
            <nav className="space-y-1">
              {NAV_ITEMS.map((item) => (
                <button
                  key={item.id}
                  onClick={() => jumpTo(item.id)}
                  className={`w-full text-left px-2.5 py-1.5 rounded-md text-xs font-medium transition-colors truncate ${
                    activeSection === item.id
                      ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-l-2 border-emerald-500'
                      : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-900'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </nav>
            <div className="mt-8 pt-4 border-t border-slate-200 dark:border-slate-800 px-2 space-y-1 text-xs text-slate-500 dark:text-slate-400">
              <div className="font-semibold text-slate-700 dark:text-slate-300">Services</div>
              <div className="font-mono">:8000 Go ADK Gateway</div>
              <div className="font-mono">:8001 Python Hybrid RAG</div>
              <div className="font-mono">:8002 Go MCP Server</div>
              <div className="font-mono">:8003 Python Evals / OTel</div>
            </div>
          </aside>
        )}

        {/* Main Content */}
        <main ref={exportRef} className="flex-1 min-w-0 max-w-5xl mx-auto px-6 py-10 space-y-14">
          {/* Overview */}
          <section id="overview" className="scroll-mt-20 space-y-4">
            <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded text-xs font-mono bg-slate-200/70 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
              gemini-3.5-flash • gemini-3.1-pro-preview • gemma-4 • google-genai • adk/v2
            </div>
            <h1 className="hero-heading text-4xl sm:text-5xl font-semibold tracking-tight leading-tight max-w-[680px]">
              GenAI engineering for
              <br />
              backend and systems engineers
            </h1>
            <p className="text-base text-zinc-600 dark:text-zinc-400 max-w-[680px]">
              Skip the hype. If you already know HTTP, gRPC, SQL indexes, mutexes, and Linux processes, you already understand 80% of production AI systems. This guide maps those primitives to Google models, hybrid RAG, MCP servers, and multi-agent graphs backed by real Go and Python code in this repo.
            </p>
            <PolyglotArchitectureSVG />
          </section>

          {/* OS Mapping */}
          <section id="os-mapping" className="scroll-mt-20 space-y-4">
            <div>
              <h2 className="text-2xl font-semibold">OS primitives mapped to GenAI</h2>
              <p className="text-sm theme-muted text-slate-600 dark:text-slate-400">
                Useful mental model before touching a single prompt or SDK call.
              </p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
              {EUREKA_MAPPINGS.map((m) => (
                <div
                  key={m.os}
                  className="theme-card rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-1.5"
                >
                  <div className="text-xs font-mono text-slate-500 dark:text-slate-400">{m.os}</div>
                  <div className="text-sm font-semibold text-emerald-600 dark:text-emerald-400">{m.ai}</div>
                  <p className="text-xs theme-muted text-slate-600 dark:text-slate-300">{m.role}</p>
                </div>
              ))}
            </div>
          </section>

          {/* Evolution Timeline */}
          <section id="timeline" className="scroll-mt-20 space-y-4">
            <h2 className="text-2xl font-semibold">How we got from raw tokens to agent harnesses</h2>
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
              {EVOLUTION_TIMELINE.map((t) => (
                <div
                  key={t.step}
                  className="theme-card rounded-md border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 space-y-1"
                >
                  <div className="text-xs font-mono text-emerald-600 dark:text-emerald-400">{t.step}</div>
                  <div className="text-xs font-semibold">{t.label}</div>
                  <div className="text-xs theme-muted text-slate-500 dark:text-slate-400">{t.detail}</div>
                </div>
              ))}
            </div>
          </section>

          {/* Curriculum Modules */}
          <section className="space-y-10">
            <HybridRagPipelineSVG />
            {CONCEPTS.map((c) => (
              <article
                id={c.id}
                key={c.id}
                className="scroll-mt-20 theme-card rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-5"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div>
                    <span className="text-xs font-mono text-emerald-600 dark:text-emerald-400">MODULE {c.number}</span>
                    <h3 className="text-xl font-semibold">{c.title}</h3>
                    <p className="text-sm theme-muted text-slate-600 dark:text-slate-400">{c.subtitle}</p>
                  </div>
                  <span className="text-xs font-mono px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">
                    {c.osAnalogy}
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {Object.entries(c.wh).map(([k, v]) => (
                    <div key={k} className="rounded-md border border-slate-200 dark:border-slate-800 p-3 space-y-1">
                      <div className="text-xs font-semibold uppercase tracking-wide text-emerald-600 dark:text-emerald-400">
                        {k}
                      </div>
                      <p className="text-sm theme-muted text-slate-700 dark:text-slate-300">{v}</p>
                    </div>
                  ))}
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm border-collapse">
                    <thead>
                      <tr className="border-b border-slate-200 dark:border-slate-800 text-xs uppercase text-slate-500">
                        <th className="py-2 pr-4">Dimension</th>
                        <th className="py-2 pr-4">Local / Open Source</th>
                        <th className="py-2">Google Cloud / Managed</th>
                      </tr>
                    </thead>
                    <tbody>
                      {c.comparison.map((row) => (
                        <tr key={row.dimension} className="border-b border-slate-100 dark:border-slate-800/60">
                          <td className="py-2 pr-4 font-medium">{row.dimension}</td>
                          <td className="py-2 pr-4 theme-muted text-slate-600 dark:text-slate-300">{row.openSource}</td>
                          <td className="py-2 theme-muted text-slate-600 dark:text-slate-300">{row.googleCloud}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="rounded-lg border border-slate-200 dark:border-slate-800 overflow-hidden">
                  <div className="flex items-center justify-between px-4 py-2 bg-slate-100 dark:bg-slate-800/70 text-xs font-mono">
                    <span>
                      {c.codeRef.file} :: {c.codeRef.symbol}
                    </span>
                    <button
                      onClick={() => handleCopy(c.id, c.codeRef.snippet)}
                      className="flex items-center gap-1 hover:text-emerald-500"
                    >
                      {copiedId === c.id ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                      <span>{copiedId === c.id ? 'Copied' : 'Copy'}</span>
                    </button>
                  </div>
                  <pre className="p-4 text-xs font-mono overflow-x-auto bg-slate-950 text-slate-100">
                    <code>{c.codeRef.snippet}</code>
                  </pre>
                  <div className="px-4 py-2 text-xs theme-muted text-slate-600 dark:text-slate-400 border-t border-slate-200 dark:border-slate-800">
                    {c.codeRef.explanation}
                  </div>
                </div>
              </article>
            ))}
          </section>

          {/* Industry Blueprints */}
          <section id="blueprints" className="scroll-mt-20 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <h2 className="text-2xl font-semibold">Production blueprints by domain</h2>
              {!exporting && (
                <div className="flex flex-wrap gap-2">
                  {INDUSTRY_BLUEPRINTS.map((bp) => (
                    <button
                      key={bp.id}
                      onClick={() => {
                        setActiveIndustry(bp.id);
                        setSandboxTrace([]);
                      }}
                      className={`px-3 py-1 rounded-md text-xs font-medium border ${
                        activeIndustry === bp.id
                          ? 'bg-emerald-600 text-white border-emerald-600'
                          : 'border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                      }`}
                    >
                      {bp.name}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-4">
              {visibleBlueprints.map((bp) => (
                <div
                  key={bp.id}
                  className="theme-card rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h3 className="text-lg font-semibold">{bp.name}</h3>
                      <div className="text-xs font-mono text-slate-500">service: {bp.service}</div>
                    </div>
                    <button
                      onClick={() => runSandbox(bp.id)}
                      className="flex items-center gap-2 px-3 py-1.5 rounded-md bg-slate-900 dark:bg-emerald-600 text-white text-xs font-semibold"
                    >
                      <Activity className="w-3.5 h-3.5" />
                      <span>Run trace</span>
                    </button>
                  </div>
                  <p className="text-sm"><strong>Failure mode:</strong> {bp.scenario}</p>
                  <p className="text-sm"><strong>Guardrail:</strong> {bp.guardrail}</p>
                  {sandboxTrace.length > 0 && activeIndustry === bp.id && (
                    <pre className="p-4 rounded-md bg-slate-950 text-emerald-300 text-xs font-mono overflow-x-auto">
                      {sandboxTrace.join('\n')}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          </section>
          {/* Local Ollama + smollm2:135m + Go */}
          <section id="ollama-local" className="scroll-mt-20 space-y-4">
            <h2 className="text-2xl font-semibold">Run a tiny local model in Go (Ollama + smollm2:135m)</h2>
            <p className="text-sm theme-muted text-zinc-600 dark:text-zinc-400 max-w-[680px]">
              Before paying for a cloud API call, you can test routing, classification, and JSON parsing locally with zero cost using Ollama and <code className="font-mono">smollm2:135m</code> (~135M parameters).
            </p>
            <div className="theme-card rounded-xl border border-zinc-200 dark:border-[#272727] bg-white dark:bg-[#181818] p-5 space-y-3">
              <div className="text-xs font-mono uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
                ollama-go-guide/main.go
              </div>
              <pre className="p-4 rounded-lg bg-zinc-950 text-zinc-100 text-xs font-mono overflow-x-auto">
                <code>{`ollama pull smollm2:135m
cd ollama-go-guide
OLLAMA_MODEL=smollm2:135m go run . "Classify severity: payments-ledger p99 latency spiked to 600ms"`}</code>
              </pre>
              <p className="text-xs theme-muted text-zinc-600 dark:text-zinc-400">
                Same Go <code className="font-mono">net/http</code> pattern as cloud Gemini: POST JSON to <code className="font-mono">http://localhost:11434/api/chat</code>, keep data on your machine for PII scrubbing and fast routing, and escalate complex incidents to <code className="font-mono">gemini-2.5-pro</code>.
              </p>
            </div>
          </section>

          {/* Engineering Callouts & Research Papers */}
          <section id="references" className="scroll-mt-20 space-y-6">
            <h2 className="text-2xl font-semibold">Operational callouts &amp; primary sources</h2>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="rounded-lg border border-sky-500/40 bg-sky-500/10 p-4 space-y-1">
                <div className="text-xs font-mono font-semibold uppercase text-sky-600 dark:text-sky-400">Info</div>
                <p className="text-sm text-zinc-800 dark:text-zinc-200">
                  Run Gemma 3 locally or on edge nodes for intent classification and PII scrubbing before escalating to Gemini 2.5 Pro.
                </p>
              </div>
              <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-4 space-y-1">
                <div className="text-xs font-mono font-semibold uppercase text-amber-600 dark:text-amber-400">Caveat</div>
                <p className="text-sm text-zinc-800 dark:text-zinc-200">
                  Vector similarity alone misses exact error codes, pod names, and MRN identifiers. Always pair dense vectors with BM25 via RRF.
                </p>
              </div>
              <div className="rounded-lg border border-orange-500/40 bg-orange-500/10 p-4 space-y-1">
                <div className="text-xs font-mono font-semibold uppercase text-orange-600 dark:text-orange-400">Warning</div>
                <p className="text-sm text-zinc-800 dark:text-zinc-200">
                  LLM-as-a-Judge scores drift when judge prompts change. Pin the judge model version and combine with deterministic pytest/Go assertions.
                </p>
              </div>
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 space-y-1">
                <div className="text-xs font-mono font-semibold uppercase text-rose-600 dark:text-rose-400">Danger</div>
                <p className="text-sm text-zinc-800 dark:text-zinc-200">
                  Never rely on prompt-only safety rules for mutating actions. Enforce HMAC policy tokens, idempotency keys, and HITL gates in Go/Python code.
                </p>
              </div>
            </div>

            <div className="theme-card rounded-xl border border-zinc-200 dark:border-[#272727] bg-white dark:bg-[#181818] p-6 space-y-3">
              <div className="text-sm font-semibold">Research papers &amp; official specifications</div>
              <ul className="grid grid-cols-1 md:grid-cols-2 gap-2 text-sm">
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://arxiv.org/abs/1706.03762" target="_blank" rel="noreferrer">
                    Attention Is All You Need (Transformers, 2017)
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://arxiv.org/abs/2005.11401" target="_blank" rel="noreferrer">
                    Retrieval-Augmented Generation for Knowledge-Intensive NLP (2020)
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf" target="_blank" rel="noreferrer">
                    Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning (2009)
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://arxiv.org/abs/2210.03629" target="_blank" rel="noreferrer">
                    ReAct: Synergizing Reasoning and Acting in Language Models (2022)
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://ai.google.dev/gemini-api/docs" target="_blank" rel="noreferrer">
                    Google GenAI SDK &amp; Gemini 2.5 Documentation
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://ai.google.dev/gemma" target="_blank" rel="noreferrer">
                    Google Gemma Open Models
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://modelcontextprotocol.io/specification" target="_blank" rel="noreferrer">
                    Model Context Protocol (MCP) Specification
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://google.github.io/adk-docs/" target="_blank" rel="noreferrer">
                    Google Agent Development Kit (ADK) Docs
                  </a>
                </li>
                <li>
                  <a className="text-emerald-600 dark:text-emerald-400 hover:underline" href="https://opentelemetry.io/docs/" target="_blank" rel="noreferrer">
                    OpenTelemetry Distributed Tracing Specification
                  </a>
                </li>
              </ul>
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
