import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as api from "./api";
import bannerUrl from "./assets/spec-studio-banner.jpg";
import { SpecEditor } from "./SpecEditor";
import type { AppPreviewStatus, ChecksEvaluation, ModelOption, Session, SpecAnalysis, SpecItem, StreamEvent, Turn, TurnDiff } from "./types";

type PreviewTab = "activity" | "changes" | "checks" | "app";

export function App() {
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState("");

  const [health, setHealth] = useState<{ backend: string; agent_reachable: boolean } | null>(null);
  const [specs, setSpecs] = useState<SpecItem[]>([]);
  const [specAnalysis, setSpecAnalysis] = useState<SpecAnalysis | null>(null);
  const [specSearch, setSpecSearch] = useState("");
  const [selectedDomain, setSelectedDomain] = useState<string>("All");
  const [collapsedDomains, setCollapsedDomains] = useState<Record<string, boolean>>({
    Architecture: true,
    Engineering: true,
    Security: true,
    Design: true,
    Data: true,
    Quality: true,
    Operations: true,
    "AI and agents": true,
  });
  const [editingSpec, setEditingSpec] = useState<{ spec: SpecItem; isNew: boolean } | null>(null);
  const [draggingFiles, setDraggingFiles] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string>("");
  const [turns, setTurns] = useState<Turn[]>([]);

  const [promptText, setPromptText] = useState("");
  const [planFirst, setPlanFirst] = useState(false);
  const [running, setRunning] = useState(false);
  const [livePrompt, setLivePrompt] = useState<string>("");
  const [liveText, setLiveText] = useState<string>("");
  const [liveEvents, setLiveEvents] = useState<StreamEvent[]>([]);
  const [pendingApproval, setPendingApproval] = useState<StreamEvent["approval"] | null>(null);

  const [activeTab, setActiveTab] = useState<PreviewTab>("activity");
  const [agyAuth, setAgyAuth] = useState<{ signed_in: boolean; detail: string } | null>(null);
  const [loginModalUrl, setLoginModalUrl] = useState<string>("");
  const [loginCode, setLoginCode] = useState<string>("");
  const [selectedDiffTurnId, setSelectedDiffTurnId] = useState<string>("");
  const [turnDiff, setTurnDiff] = useState<TurnDiff | null>(null);
  const [revertMsg, setRevertMsg] = useState<string>("");
  const [checksEval, setChecksEval] = useState<ChecksEvaluation | null>(null);
  const [appStatus, setAppStatus] = useState<AppPreviewStatus | null>(null);
  const [appRootDir, setAppRootDir] = useState("dist");
  const [appCommand, setAppCommand] = useState("");
  const [appError, setAppError] = useState("");
  const [iframeKey, setIframeKey] = useState(0);

  // Resizable panel widths (percentages)
  const [leftPct, setLeftPct] = useState(25);
  const [rightPct, setRightPct] = useState(32);
  const gridRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.checkAuth().then(setAuthed);
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [h, sp, md, ss, au, ck, ap] = await Promise.all([
        api.fetchHealth(),
        api.fetchSpecs(),
        api.fetchModels(),
        api.fetchSessions(),
        api.fetchAgyAuthStatus(),
        api.fetchLatestChecks(),
        api.fetchAppStatus(),
      ]);
      setHealth(h);
      setSpecs(sp.specs);
      setSpecAnalysis(sp.analysis);
      setModels(md);
      setAgyAuth(au);
      setChecksEval(ck);
      setAppStatus(ap);
      if (md.length > 0 && !selectedModel) {
        setSelectedModel(md[0].slug);
      }
      setSessions(ss);
      if (ss.length > 0 && !activeSessionId) {
        setActiveSessionId(ss[0].id);
      }
    } catch (e) {
      if (e instanceof Error && e.message === "UNAUTHORIZED") {
        setAuthed(false);
      }
    }
  }, [activeSessionId, selectedModel]);

  useEffect(() => {
    if (authed) {
      loadWorkspaceData();
    }
  }, [authed, loadWorkspaceData]);

  useEffect(() => {
    if (!authed || !activeSessionId) return;
    api
      .fetchTurns(activeSessionId)
      .then((res) => {
        setTurns(res.turns);
        const withCommit = [...res.turns].reverse().find((t) => t.commit_sha);
        setSelectedDiffTurnId(withCommit ? withCommit.id : "");
      })
      .catch(() => {});
  }, [authed, activeSessionId]);

  useEffect(() => {
    if (!authed || !selectedDiffTurnId) {
      setTurnDiff(null);
      return;
    }
    api.fetchTurnDiff(selectedDiffTurnId).then(setTurnDiff).catch(() => setTurnDiff(null));
  }, [authed, selectedDiffTurnId, turns]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError("");
    try {
      await api.login(password);
      setPassword("");
      setAuthed(true);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Login failed");
    }
  };

  const handleLogout = async () => {
    await api.logout();
    setAuthed(false);
  };

  const handleToggleSpec = async (spec: SpecItem) => {
    const res = await api.toggleSpec(spec.id, !spec.enabled);
    setSpecs((prev) => prev.map((s) => (s.id === spec.id ? res.spec : s)));
    setSpecAnalysis(res.analysis);
  };

  const handleSaveSpec = async (spec: SpecItem) => {
    await api.saveSpec(spec);
    const refreshed = await api.fetchSpecs();
    setSpecs(refreshed.specs);
    setSpecAnalysis(refreshed.analysis);
    setEditingSpec(null);
  };

  const handleDeleteSpec = async (specId: string) => {
    const res = await api.deleteSpec(specId);
    setSpecs((prev) => prev.filter((s) => s.id !== specId));
    setSpecAnalysis(res.analysis);
  };

  const handleDuplicateSpec = async (specId: string) => {
    await api.duplicateSpec(specId);
    const refreshed = await api.fetchSpecs();
    setSpecs(refreshed.specs);
    setSpecAnalysis(refreshed.analysis);
  };

  const handleExportSpec = async (specId: string) => {
    const md = await api.exportSpecMarkdown(specId);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${specId}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleImportFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files: Array<{ filename: string; content: string }> = [];
    for (const f of Array.from(fileList)) {
      if (f.name.endsWith(".md")) {
        files.push({ filename: f.name, content: await f.text() });
      }
    }
    if (files.length === 0) return;
    try {
      const res = await api.importSpecs(files);
      setSpecs(res.specs);
      setSpecAnalysis(res.analysis);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.includes("overwrite existing specs") && window.confirm(`${msg}\n\nProceed with overwrite?`)) {
        const res = await api.importSpecs(files, true);
        setSpecs(res.specs);
        setSpecAnalysis(res.analysis);
      } else {
        throw err;
      }
    }
  };

  const handleNewSession = async () => {
    const s = await api.createSession("New Session", selectedModel || undefined);
    setSessions((prev) => [s, ...prev]);
    setActiveSessionId(s.id);
    setTurns([]);
    setLiveEvents([]);
    setLiveText("");
  };

  const runPromptText = async (text: string, mode: "default" | "plan") => {
    if (!activeSessionId || !text.trim() || running) return;
    setRunning(true);
    setLivePrompt(text);
    setLiveText("");
    setLiveEvents([]);
    setPendingApproval(null);
    setActiveTab("activity");

    try {
      await api.streamPrompt(
        activeSessionId,
        { prompt: text, model: selectedModel || undefined, mode },
        (evt) => {
          setLiveEvents((prev) => [...prev, evt]);
          if (evt.event === "step_update" && evt.step_update?.step_type === "agent_response") {
            if (evt.step_update.text_delta) {
              setLiveText((prev) => prev + evt.step_update!.text_delta);
            }
          } else if (evt.event === "approval_request" && evt.approval) {
            setPendingApproval(evt.approval);
          } else if (evt.event === "checks_update" && (evt as unknown as { checks?: ChecksEvaluation }).checks) {
            setChecksEval((evt as unknown as { checks: ChecksEvaluation }).checks);
          }
        },
      );
      const res = await api.fetchTurns(activeSessionId);
      setTurns(res.turns);
      const withCommit = [...res.turns].reverse().find((t) => t.commit_sha);
      if (withCommit) setSelectedDiffTurnId(withCommit.id);
      setSessions((prev) =>
        prev.map((s) => (s.id === activeSessionId ? res.session : s)),
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.includes("Steering files")) {
        let preview = msg;
        try {
          const parsed = JSON.parse(msg);
          const detail = parsed?.detail;
          if (detail?.changes) {
            preview = `${detail.message}\n\n` + detail.changes.map((c: { path: string; status: string; diff: string }) => `[${c.status}] ${c.path}\n${c.diff}`).join("\n\n");
          }
        } catch { /* use raw msg */ }
        if (window.confirm(`${preview}\n\nAccept these steering file changes and retry?`)) {
          await api.acceptSteeringChanges();
          setRunning(false);
          await runPromptText(text, mode);
          return;
        }
      }
      throw err;
    } finally {
      setRunning(false);
      setLivePrompt("");
      setLiveText("");
      setPendingApproval(null);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!promptText.trim()) return;
    const text = promptText;
    setPromptText("");
    await runPromptText(text, planFirst ? "plan" : "default");
  };

  const handleApproval = async (decision: "auto_approve" | "deny") => {
    if (!pendingApproval) return;
    const id = pendingApproval.approval_id;
    setPendingApproval(null);
    await api.submitApproval(id, decision, decision === "deny" ? "Denied by user in Spec Studio" : "Approved in Spec Studio");
  };

  const startResize = (side: "left" | "right") => (e: React.MouseEvent) => {
    e.preventDefault();
    const onMove = (ev: MouseEvent) => {
      if (!gridRef.current) return;
      const rect = gridRef.current.getBoundingClientRect();
      const xPct = ((ev.clientX - rect.left) / rect.width) * 100;
      if (side === "left") {
        setLeftPct(Math.max(15, Math.min(45, xPct)));
      } else {
        setRightPct(Math.max(18, Math.min(50, 100 - xPct)));
      }
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const activeSpecs = useMemo(() => specs.filter((s) => s.enabled), [specs]);

  const getSpecDomain = useCallback((s: SpecItem): string => {
    const m = s.description.match(/^\[([^·\]]+)/);
    return m ? m[1].trim() : "Core Starters";
  }, []);

  const domainCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const s of specs) {
      const d = getSpecDomain(s);
      counts[d] = (counts[d] || 0) + 1;
    }
    return counts;
  }, [specs, getSpecDomain]);

  const filteredSpecs = useMemo(() => {
    const q = specSearch.trim().toLowerCase();
    return specs.filter((s) => {
      if (selectedDomain === "Active" && !s.enabled) return false;
      if (selectedDomain !== "All" && selectedDomain !== "Active" && getSpecDomain(s) !== selectedDomain) {
        return false;
      }
      if (!q) return true;
      return (
        s.id.toLowerCase().includes(q) ||
        s.title.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.requirements.some((r) => r.id.toLowerCase().includes(q) || r.text.toLowerCase().includes(q))
      );
    });
  }, [specs, specSearch, selectedDomain, getSpecDomain]);

  const groupedSpecs = useMemo(() => {
    const order = [
      "Core Starters",
      "Architecture",
      "Engineering",
      "Security",
      "Design",
      "Data",
      "Quality",
      "Operations",
      "AI and agents",
    ];
    const map = new Map<string, SpecItem[]>();
    for (const s of filteredSpecs) {
      const d = getSpecDomain(s);
      const list = map.get(d) || [];
      list.push(s);
      map.set(d, list);
    }
    const entries = Array.from(map.entries());
    entries.sort((a, b) => {
      const ia = order.indexOf(a[0]);
      const ib = order.indexOf(b[0]);
      return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib) || a[0].localeCompare(b[0]);
    });
    return entries;
  }, [filteredSpecs, getSpecDomain]);

  const timelineEvents = useMemo(() => {
    if (running || liveEvents.length > 0) return liveEvents;
    if (turns.length > 0) return turns[turns.length - 1].events;
    return [];
  }, [running, liveEvents, turns]);

  const lastTurn = turns.length > 0 ? turns[turns.length - 1] : null;

  if (authed === null) {
    return <div className="login-shell">Loading Spec Studio...</div>;
  }

  if (!authed) {
    return (
      <div className="login-shell">
        <form className="login-card" onSubmit={handleLogin}>
          <img
            src={bannerUrl}
            alt="Google Antigravity Spec Studio"
            style={{ width: "100%", borderRadius: 6, display: "block" }}
          />
          <h1>Spec Studio Sign In</h1>
          <p className="muted" style={{ margin: 0 }}>
            Enter the password configured in <code>.env</code> (<code>STUDIO_PASSWORD</code>).
          </p>
          <input
            className="input"
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoFocus
            required
          />
          {loginError && <div style={{ color: "var(--danger)", fontSize: 13 }}>{loginError}</div>}
          <button type="submit" className="btn btn-primary">
            Sign In
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <img
            src={bannerUrl}
            alt="Google Antigravity Spec Studio"
            style={{ height: 28, borderRadius: 4, display: "block" }}
          />
          <span className={`badge ${health?.agent_reachable ? "ok" : "err"}`}>
            Agent: {health?.agent_reachable ? "connected" : "unreachable"}
          </span>
          <span className={`badge ${agyAuth?.signed_in ? "ok" : "warn"}`}>
            agy: {agyAuth?.signed_in ? "signed in" : "not signed in"}
          </span>
          {!agyAuth?.signed_in && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={async () => {
                const res = await api.startAgyLogin();
                setLoginModalUrl(res.url);
              }}
            >
              Sign in agy
            </button>
          )}
        </div>
        <div className="topbar-right">
          <button type="button" className="btn" onClick={handleLogout}>
            Sign Out
          </button>
        </div>
      </header>

      <div className="workspace-grid" ref={gridRef}>
        {/* LEFT PANEL: SPECS */}
        <section className="panel" style={{ width: `${leftPct}%` }} aria-label="Specs panel">
          <div className="panel-header">
            <span>Specs ({activeSpecs.length}/{specs.length} active)</span>
            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() =>
                setEditingSpec({
                  isNew: true,
                  spec: {
                    id: "",
                    title: "",
                    version: "1.0.0",
                    description: "",
                    mode: "always",
                    globs: "",
                    priority: 50,
                    enabled: true,
                    requirements: [{ id: "REQ-1", level: "MUST", text: "", verify: "" }],
                    checks: [],
                  },
                })
              }
            >
              + New
            </button>
          </div>
          <div className="panel-body">
            {editingSpec ? (
              <SpecEditor
                initial={editingSpec.spec}
                isNew={editingSpec.isNew}
                onSave={handleSaveSpec}
                onCancel={() => setEditingSpec(null)}
              />
            ) : (
              <>
                <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
                  <input
                    className="input"
                    style={{ flex: 1, padding: "5px 8px", fontSize: 12 }}
                    placeholder="Search specs..."
                    value={specSearch}
                    onChange={(e) => setSpecSearch(e.target.value)}
                  />
                </div>

                <div
                  className={`dropzone ${draggingFiles ? "dragging" : ""}`}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDraggingFiles(true);
                  }}
                  onDragLeave={() => setDraggingFiles(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDraggingFiles(false);
                    handleImportFiles(e.dataTransfer.files);
                  }}
                  onClick={() => fileInputRef.current?.click()}
                >
                  Drop <code>.md</code> spec files here or click to upload
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".md"
                    multiple
                    hidden
                    onChange={(e) => handleImportFiles(e.target.files)}
                  />
                </div>

                {specAnalysis && (
                  <div className="muted" style={{ fontSize: 11, marginBottom: 8 }}>
                    always_on budget: ~{specAnalysis.always_on_tokens.toLocaleString()} /{" "}
                    {specAnalysis.always_on_budget.toLocaleString()} tokens
                  </div>
                )}

                {specAnalysis && specAnalysis.warnings.length > 0 && (
                  <div className="warning-banner" role="alert">
                    {specAnalysis.warnings.map((w, i) => (
                      <div key={i}>{w}</div>
                    ))}
                  </div>
                )}

                <div className="domain-pills" role="group" aria-label="Filter specs by domain">
                  <button
                    type="button"
                    className="domain-pill"
                    aria-pressed={selectedDomain === "All"}
                    onClick={() => setSelectedDomain("All")}
                  >
                    All ({specs.length})
                  </button>
                  <button
                    type="button"
                    className="domain-pill"
                    aria-pressed={selectedDomain === "Active"}
                    onClick={() => setSelectedDomain("Active")}
                  >
                    Active ({activeSpecs.length})
                  </button>
                  {Object.keys(domainCounts).map((dom) => (
                    <button
                      key={dom}
                      type="button"
                      className="domain-pill"
                      aria-pressed={selectedDomain === dom}
                      onClick={() => setSelectedDomain(dom)}
                    >
                      {dom} ({domainCounts[dom]})
                    </button>
                  ))}
                </div>

                {groupedSpecs.map(([domain, items]) => {
                  const isSearching = specSearch.trim().length > 0 || selectedDomain !== "All";
                  const isCollapsed = !isSearching && Boolean(collapsedDomains[domain]);
                  const activeInDom = items.filter((i) => i.enabled).length;
                  return (
                    <div key={domain} className="domain-group">
                      <button
                        type="button"
                        className="domain-header"
                        aria-expanded={!isCollapsed}
                        onClick={() =>
                          setCollapsedDomains((prev) => ({ ...prev, [domain]: !isCollapsed }))
                        }
                      >
                        <span>
                          {isCollapsed ? "▸" : "▾"} {domain} ({items.length})
                        </span>
                        <span className={`badge ${activeInDom > 0 ? "ok" : ""}`}>
                          {activeInDom} active
                        </span>
                      </button>

                      {!isCollapsed &&
                        items.map((spec) => {
                          const stats = specAnalysis?.per_spec[spec.id];
                          return (
                            <div key={spec.id} className="spec-card">
                              <div className="spec-card-top">
                                <span className="spec-title">{spec.title}</span>
                                <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                                  <input
                                    type="checkbox"
                                    checked={spec.enabled}
                                    onChange={() => handleToggleSpec(spec)}
                                  />
                                  <span className="muted" style={{ fontSize: 12 }}>
                                    {spec.enabled ? "On" : "Off"}
                                  </span>
                                </label>
                              </div>
                              <div className="spec-meta">
                                <span className="badge">{spec.id}</span>
                                <span className="badge">{spec.mode}</span>
                                <span className="badge">prio {spec.priority}</span>
                                <span>{spec.requirements.length} reqs</span>
                                {stats && <span>~{stats.tokens} tok</span>}
                              </div>
                              {spec.description && (
                                <div className="muted" style={{ fontSize: 12 }}>
                                  {spec.description}
                                </div>
                              )}
                              <div className="spec-actions">
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  onClick={() => setEditingSpec({ spec, isNew: false })}
                                >
                                  Edit
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  onClick={() => handleDuplicateSpec(spec.id)}
                                >
                                  Duplicate
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  onClick={() => handleExportSpec(spec.id)}
                                >
                                  Export
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm btn-danger"
                                  onClick={() => handleDeleteSpec(spec.id)}
                                >
                                  Delete
                                </button>
                              </div>
                            </div>
                          );
                        })}
                    </div>
                  );
                })}
              </>
            )}
          </div>
        </section>

        <div className="resizer" onMouseDown={startResize("left")} role="separator" aria-orientation="vertical" />

        {/* CENTRE PANEL: PROMPT */}
        <section className="panel" style={{ flex: 1 }} aria-label="Prompt panel">
          <div className="panel-header">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span>Session:</span>
              <select
                className="select"
                style={{ padding: "3px 8px", fontSize: 12 }}
                value={activeSessionId}
                onChange={(e) => setActiveSessionId(e.target.value)}
              >
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
              <button type="button" className="btn" style={{ padding: "3px 8px", fontSize: 12 }} onClick={handleNewSession}>
                + New
              </button>
            </div>
            <select
              className="select"
              style={{ padding: "3px 8px", fontSize: 12 }}
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              aria-label="Model selector"
            >
              {models.map((m) => (
                <option key={m.slug} value={m.slug}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          <div className="chip-row" aria-label="Active specs">
            {activeSpecs.length === 0 ? (
              <span className="muted" style={{ fontSize: 12 }}>No active specs</span>
            ) : (
              activeSpecs.map((s) => (
                <span key={s.id} className="chip">
                  {s.id} v{s.version}
                </span>
              ))
            )}
          </div>

          <div className="chat-messages">
            {turns.length === 0 && !running && (
              <div className="muted">
                Send a prompt below. Active specs are compiled into <code>.agents/rules/</code> before each turn.
              </div>
            )}

            {turns.map((t) => (
              <div key={t.id} className="turn-block">
                <div className="msg-user">{t.prompt}</div>
                <div className="msg-agent">
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6, fontSize: 11 }} className="muted">
                    <span>mode: {t.mode} • status: {t.status}</span>
                    <span>{t.active_specs.map((s) => s.id).join(", ")}</span>
                  </div>
                  {t.response || (t.error ? `Error: ${t.error}` : "(no text response)")}
                </div>
              </div>
            ))}

            {running && (
              <div className="turn-block">
                <div className="msg-user">{livePrompt}</div>
                {pendingApproval && (
                  <div className="approval-card" role="region" aria-label="Tool approval request">
                    <strong>Approval Required: {pendingApproval.tool_name}</strong>
                    {pendingApproval.reason && <div className="muted">{pendingApproval.reason}</div>}
                    <pre className="code-block">{JSON.stringify(pendingApproval.args, null, 2)}</pre>
                    <div className="approval-actions">
                      <button type="button" className="btn btn-primary" onClick={() => handleApproval("auto_approve")}>
                        Approve
                      </button>
                      <button type="button" className="btn btn-danger" onClick={() => handleApproval("deny")}>
                        Deny
                      </button>
                    </div>
                  </div>
                )}
                <div className="msg-agent">
                  {liveText || <span className="muted">Running...</span>}
                </div>
              </div>
            )}

            {!running && lastTurn?.mode === "plan" && lastTurn.status === "SUCCESS" && (
              <div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => runPromptText("Approved. Execute the implementation plan above.", "default")}
                >
                  Approve &amp; Run Plan
                </button>
              </div>
            )}
          </div>

          <form className="composer" onSubmit={handleSend}>
            <div className="composer-controls">
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={planFirst}
                  onChange={(e) => setPlanFirst(e.target.checked)}
                />
                <span>Plan first (<code>--mode plan</code>)</span>
              </label>
              {running && (
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => api.cancelTurn(activeSessionId)}
                >
                  Stop
                </button>
              )}
            </div>
            <div className="composer-input-row">
              <textarea
                className="textarea"
                placeholder="Type your prompt..."
                value={promptText}
                onChange={(e) => setPromptText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend(e);
                  }
                }}
              />
              <button type="submit" className="btn btn-primary" disabled={running || !promptText.trim()}>
                Send
              </button>
            </div>
          </form>
        </section>

        <div className="resizer" onMouseDown={startResize("right")} role="separator" aria-orientation="vertical" />

        {/* RIGHT PANEL: PREVIEW */}
        <section className="panel" style={{ width: `${rightPct}%` }} aria-label="Preview panel">
          <div className="tablist" role="tablist" aria-label="Preview tabs">
            {(["activity", "changes", "checks", "app"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                role="tab"
                id={`tab-${tab}`}
                className="tab-btn"
                aria-selected={activeTab === tab}
                onClick={() => setActiveTab(tab)}
              >
                {tab.charAt(0).toUpperCase() + tab.slice(1)}
              </button>
            ))}
          </div>

          <div className="panel-body">
            <div role="tabpanel" aria-labelledby="tab-activity" hidden={activeTab !== "activity"}>
              {timelineEvents.length === 0 ? (
                <div className="muted">No activity recorded yet.</div>
              ) : (
                timelineEvents.map((evt, idx) => {
                  if (evt.event === "step_update" && evt.step_update?.step_type === "tool") {
                    const su = evt.step_update;
                    const isErr = su.state === "ERROR" || Boolean(su.tool_info?.error);
                    return (
                      <div key={idx} className={`timeline-item ${isErr ? "error" : ""}`}>
                        <div>
                          <strong>Tool: {su.tool_name}</strong> ({su.state})
                        </div>
                        {su.tool_info?.parameters && (
                          <pre className="code-block">{JSON.stringify(su.tool_info.parameters, null, 2)}</pre>
                        )}
                        {su.tool_info?.output && <pre className="code-block">{su.tool_info.output}</pre>}
                        {su.tool_info?.error && (
                          <pre className="code-block">{su.tool_info.error.message}</pre>
                        )}
                      </div>
                    );
                  }
                  if (evt.event === "stderr" || evt.event === "git_error") {
                    return (
                      <div key={idx} className="timeline-item error">
                        <strong>{evt.event === "git_error" ? "Git Error" : "stderr (soft-denied / diagnostic)"}</strong>
                        <pre className="code-block">{evt.line || (evt as unknown as { error?: string }).error}</pre>
                      </div>
                    );
                  }
                  if (evt.event === "result" && evt.result) {
                    const r = evt.result;
                    return (
                      <div key={idx} className={`timeline-item ${r.status !== "SUCCESS" ? "error" : ""}`}>
                        <strong>Result: {r.status}</strong>
                        {r.duration_seconds !== undefined && (
                          <span className="muted"> • {r.duration_seconds.toFixed(2)}s</span>
                        )}
                        {r.denied_actions && r.denied_actions.length > 0 && (
                          <div style={{ color: "var(--danger)", marginTop: 4 }}>
                            Denied actions: {r.denied_actions.map((d) => d.display_name).join(", ")}
                          </div>
                        )}
                        {r.usage && (
                          <div className="muted" style={{ marginTop: 4 }}>
                            Tokens: in {r.usage.input_tokens ?? 0} / out {r.usage.output_tokens ?? 0}
                          </div>
                        )}
                      </div>
                    );
                  }
                  return null;
                })
              )}
            </div>

            <div role="tabpanel" aria-labelledby="tab-changes" hidden={activeTab !== "changes"}>
              <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 10 }}>
                <select
                  className="select"
                  style={{ flex: 1, fontSize: 12, padding: "4px 8px" }}
                  value={selectedDiffTurnId}
                  onChange={(e) => {
                    setSelectedDiffTurnId(e.target.value);
                    setRevertMsg("");
                  }}
                >
                  <option value="">Select turn with changes...</option>
                  {turns
                    .filter((t) => t.commit_sha)
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.commit_sha?.slice(0, 7)}{t.modified_tests ? " [tests/checks modified]" : ""} — {t.prompt.slice(0, 40)}
                      </option>
                    ))}
                </select>
                {selectedDiffTurnId && (
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    onClick={async () => {
                      const res = await api.revertTurn(selectedDiffTurnId);
                      setRevertMsg(
                        res.reverted
                          ? `Reverted in ${res.revert_commit_sha?.slice(0, 7)}`
                          : `Revert failed: ${res.error}`,
                      );
                    }}
                  >
                    Revert Turn
                  </button>
                )}
              </div>
              {revertMsg && <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>{revertMsg}</div>}
              {turnDiff?.error && (
                <div className="timeline-item error" style={{ marginBottom: 8 }}>
                  <strong>Git Error</strong>
                  <pre className="code-block">{turnDiff.error}</pre>
                </div>
              )}
              {!turnDiff || turnDiff.files.length === 0 ? (
                <div className="muted">No workspace file changes recorded for the selected turn.</div>
              ) : (
                <>
                  <div style={{ marginBottom: 10 }}>
                    <strong style={{ fontSize: 12 }}>Changed Files ({turnDiff.files.length})</strong>
                    {turnDiff.files.map((f, i) => (
                      <div key={i} style={{ fontSize: 12, marginTop: 4 }}>
                        <span className="badge" style={{ marginRight: 6 }}>{f.status}</span>
                        <code>{f.path}</code>
                      </div>
                    ))}
                  </div>
                  <pre className="code-block">{turnDiff.diff}</pre>
                </>
              )}
            </div>

            <div role="tabpanel" aria-labelledby="tab-checks" hidden={activeTab !== "checks"}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <strong style={{ fontSize: 13 }}>Checks &amp; Requirements</strong>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={async () => setChecksEval(await api.runChecksNow())}
                >
                  Run Checks
                </button>
              </div>

              {checksEval && checksEval.checks.length > 0 && (
                <div style={{ marginBottom: 12 }}>
                  <div className="muted" style={{ fontSize: 11, marginBottom: 6 }}>CHECK COMMANDS</div>
                  {checksEval.checks.map((c, i) => (
                    <div key={i} className={`timeline-item ${c.status === "failed" ? "error" : ""}`}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <span>
                          <strong>{c.spec_id}</strong> / {c.check_name}
                        </span>
                        <span className={`badge ${c.status === "passed" ? "ok" : c.status === "failed" ? "err" : "warn"}`}>
                          {c.status}
                        </span>
                      </div>
                      <pre className="code-block">{c.command}</pre>
                      {!c.approved && (
                        <div style={{ marginTop: 6 }}>
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            onClick={async () => {
                              await api.approveCheck(c.spec_id, c.check_name, c.command);
                              setChecksEval(await api.runChecksNow());
                            }}
                          >
                            Approve Exact Command
                          </button>
                        </div>
                      )}
                      {c.output && <pre className="code-block">{c.output}</pre>}
                    </div>
                  ))}
                </div>
              )}

              <div>
                <div className="muted" style={{ fontSize: 11, marginBottom: 6 }}>REQUIREMENTS</div>
                {!checksEval || checksEval.requirements.length === 0 ? (
                  <div className="muted">Click "Run Checks" or run a turn to evaluate active spec requirements.</div>
                ) : (
                  checksEval.requirements.map((r, i) => (
                    <div key={i} className={`timeline-item ${r.status === "failed" ? "error" : ""}`}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span>
                          <strong>[{r.requirement_id}]</strong> ({r.spec_id}) {r.level}
                        </span>
                        <span className={`badge ${r.status === "passed" ? "ok" : r.status === "failed" ? "err" : "warn"}`}>
                          {r.status}
                        </span>
                      </div>
                      <div style={{ marginTop: 4 }}>{r.text}</div>
                      {r.log && <pre className="code-block">{r.log}</pre>}
                    </div>
                  ))
                )}
              </div>
            </div>

            <div role="tabpanel" aria-labelledby="tab-app" hidden={activeTab !== "app"}>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input
                    className="input"
                    style={{ width: 120, fontSize: 12, padding: "5px 8px" }}
                    value={appRootDir}
                    onChange={(e) => setAppRootDir(e.target.value)}
                    placeholder="Build folder (e.g. dist)"
                  />
                  <input
                    className="input"
                    style={{ flex: 1, fontSize: 12, padding: "5px 8px" }}
                    value={appCommand}
                    onChange={(e) => setAppCommand(e.target.value)}
                    placeholder="Optional custom command (overrides build folder)"
                  />
                  {!appStatus?.running ? (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={async () => {
                        setAppError("");
                        try {
                          const st = await api.startAppPreview(appCommand, appRootDir);
                          setAppStatus(st);
                          setIframeKey((k) => k + 1);
                        } catch (err) {
                          setAppError(err instanceof Error ? err.message : "Failed to start preview");
                        }
                      }}
                    >
                      Start
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      onClick={async () => setAppStatus(await api.stopAppPreview())}
                    >
                      Stop
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={async () => {
                      setAppStatus(await api.fetchAppStatus());
                      setIframeKey((k) => k + 1);
                    }}
                  >
                    Refresh
                  </button>
                </div>

                <div className="muted" style={{ fontSize: 11 }}>
                  Status: {appStatus?.running ? `Running (PID ${appStatus.pid}) on port ${appStatus.port}` : "Stopped"}
                </div>
                {appError && <div style={{ color: "var(--danger)", fontSize: 12 }}>{appError}</div>}

                {appStatus?.running && (
                  <iframe
                    key={iframeKey}
                    title="Generated App Preview"
                    sandbox="allow-scripts allow-forms"
                    src={`http://${window.location.hostname}:${appStatus.port}`}
                    style={{
                      width: "100%",
                      height: 300,
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      background: "#fff",
                    }}
                  />
                )}

                <div>
                  <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>CONSOLE LOG</div>
                  <pre className="code-block" style={{ maxHeight: 180, overflowY: "auto" }}>
                    {appStatus?.logs.length ? appStatus.logs.join("\n") : "(no output)"}
                  </pre>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>

      {loginModalUrl && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.65)",
            display: "grid",
            placeItems: "center",
            zIndex: 50,
          }}
        >
          <div className="login-card" style={{ maxWidth: 480 }}>
            <strong>Sign in to Antigravity CLI</strong>
            <p className="muted" style={{ margin: 0, fontSize: 12 }}>
              Open the URL below, sign in with Google, then paste the authorization code:
            </p>
            <a href={loginModalUrl} target="_blank" rel="noreferrer" style={{ color: "var(--accent)", wordBreak: "break-all", fontSize: 12 }}>
              {loginModalUrl}
            </a>
            <input
              className="input"
              placeholder="Paste authorization code..."
              value={loginCode}
              onChange={(e) => setLoginCode(e.target.value)}
            />
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button type="button" className="btn" onClick={() => setLoginModalUrl("")}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={async () => {
                  const res = await api.completeAgyLogin(loginCode);
                  setAgyAuth(res);
                  if (res.signed_in) {
                    setLoginModalUrl("");
                    setLoginCode("");
                  }
                }}
              >
                Complete Sign-In
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
