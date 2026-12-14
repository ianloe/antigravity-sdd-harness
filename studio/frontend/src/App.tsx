import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as api from "./api";
import bannerUrl from "./assets/spec-studio-banner.jpg";
import { SpecEditor } from "./SpecEditor";
import type { AppPreviewStatus, AttachmentItem, ChecksEvaluation, ModelOption, Project, Session, SpecAnalysis, SpecItem, StreamEvent, Turn, TurnDiff } from "./types";

type PreviewTab = "activity" | "changes" | "checks" | "app";

interface PendingAttachment extends AttachmentItem {
  previewUrl?: string;
}

function AuthImage({
  projectId,
  filename,
  alt,
  className,
}: {
  projectId: string;
  filename: string;
  alt: string;
  className?: string;
}) {
  const [src, setSrc] = useState<string>("");
  useEffect(() => {
    let active = true;
    let objUrl = "";
    api
      .fetchUploadBlobUrl(projectId, filename)
      .then((u) => {
        if (active) {
          objUrl = u;
          setSrc(u);
        } else {
          URL.revokeObjectURL(u);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
      if (objUrl) URL.revokeObjectURL(objUrl);
    };
  }, [projectId, filename]);

  if (!src) return <span className="muted" style={{ fontSize: 11 }}>{alt}</span>;
  return <img src={src} alt={alt} className={className} />;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("Failed to read file"));
    reader.readAsDataURL(file);
  });
}

export function App() {
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    const saved = localStorage.getItem("spec_studio_theme");
    return saved === "light" ? "light" : "dark";
  });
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
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string>("default");
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [workspaceDirs, setWorkspaceDirs] = useState<string[]>([]);
  const [newProjectName, setNewProjectName] = useState("");
  const [newProjectWorkdir, setNewProjectWorkdir] = useState("");
  const [projectError, setProjectError] = useState("");
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string>("");
  const [turns, setTurns] = useState<Turn[]>([]);

  const [promptText, setPromptText] = useState("");
  const [pendingAttachments, setPendingAttachments] = useState<PendingAttachment[]>([]);
  const [uploadingFiles, setUploadingFiles] = useState(false);
  const [composerDragOver, setComposerDragOver] = useState(false);
  const promptFileInputRef = useRef<HTMLInputElement>(null);
  const [planFirst, setPlanFirst] = useState(false);
  const [running, setRunning] = useState(false);
  const [livePrompt, setLivePrompt] = useState<string>("");
  const [liveAttachments, setLiveAttachments] = useState<PendingAttachment[]>([]);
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
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("spec_studio_theme", theme);
  }, [theme]);

  useEffect(() => {
    api.checkAuth().then(setAuthed);
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [h, sp, md, pj, ss, au, ck, ap] = await Promise.all([
        api.fetchHealth(),
        api.fetchSpecs(),
        api.fetchModels(),
        api.fetchProjects(),
        api.fetchSessions(activeProjectId),
        api.fetchAgyAuthStatus(),
        api.fetchLatestChecks(),
        api.fetchAppStatus(),
      ]);
      setHealth(h);
      setSpecs(sp.specs);
      setSpecAnalysis(sp.analysis);
      setModels(md);
      setProjects(pj);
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
  }, [activeProjectId, activeSessionId, selectedModel]);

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

  const activeProject = useMemo(
    () => projects.find((p) => p.id === activeProjectId) || { id: "default", name: "Workspace Root", workdir: "." },
    [projects, activeProjectId],
  );

  const handleSelectProject = async (projectId: string) => {
    setActiveProjectId(projectId);
    setTurns([]);
    setLiveEvents([]);
    setLiveText("");
    setSelectedDiffTurnId("");
    setPendingAttachments((prev) => {
      prev.forEach((a) => {
        if (a.previewUrl) URL.revokeObjectURL(a.previewUrl);
      });
      return [];
    });
    const ss = await api.fetchSessions(projectId);
    setSessions(ss);
    setActiveSessionId(ss.length > 0 ? ss[0].id : "");
  };

  const openProjectModal = async () => {
    setProjectError("");
    setProjectModalOpen(true);
    try {
      const dirs = await api.fetchWorkspaceDirs();
      setWorkspaceDirs(dirs);
    } catch {
      setWorkspaceDirs(["."]);
    }
  };

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    setProjectError("");
    if (!newProjectName.trim()) {
      setProjectError("Project name is required");
      return;
    }
    try {
      const created = await api.createProject(newProjectName.trim(), newProjectWorkdir.trim() || ".");
      setProjects((prev) => [...prev, created]);
      setNewProjectName("");
      setNewProjectWorkdir("");
      setProjectModalOpen(false);
      await handleSelectProject(created.id);
    } catch (err) {
      setProjectError(err instanceof Error ? err.message : "Failed to create project");
    }
  };

  const handleDeleteProject = async (projectId: string) => {
    await api.deleteProject(projectId);
    setProjects((prev) => prev.filter((p) => p.id !== projectId));
    if (activeProjectId === projectId) {
      await handleSelectProject("default");
    }
  };

  const handleAttachFiles = async (fileList: FileList | File[] | null) => {
    if (!fileList) return;
    const filesArr = Array.from(fileList);
    if (filesArr.length === 0) return;
    setUploadingFiles(true);
    try {
      const payloadFiles = await Promise.all(
        filesArr.map(async (f) => ({
          name: f.name || `pasted-${Date.now()}.png`,
          content_type: f.type || "application/octet-stream",
          data_base64: await readFileAsBase64(f),
        })),
      );
      const uploaded = await api.uploadProjectFiles(activeProjectId, payloadFiles);
      const withPreviews: PendingAttachment[] = uploaded.map((u, idx) => ({
        ...u,
        previewUrl: u.is_image && filesArr[idx] ? URL.createObjectURL(filesArr[idx]) : undefined,
      }));
      setPendingAttachments((prev) => [...prev, ...withPreviews]);
    } finally {
      setUploadingFiles(false);
    }
  };

  const removePendingAttachment = (idx: number) => {
    setPendingAttachments((prev) => {
      const target = prev[idx];
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((_, i) => i !== idx);
    });
  };

  const handleNewSession = async () => {
    const s = await api.createSession("New Session", selectedModel || undefined, activeProjectId);
    setSessions((prev) => [s, ...prev]);
    setActiveSessionId(s.id);
    setTurns([]);
    setLiveEvents([]);
    setLiveText("");
  };

  const handleRenameSession = async () => {
    const cur = sessions.find((s) => s.id === activeSessionId);
    if (!cur) return;
    const nextTitle = window.prompt("Rename session:", cur.title);
    if (!nextTitle || !nextTitle.trim() || nextTitle.trim() === cur.title) return;
    const updated = await api.updateSession(cur.id, { title: nextTitle.trim() });
    setSessions((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
  };

  const handleDeleteSession = async () => {
    const cur = sessions.find((s) => s.id === activeSessionId);
    if (!cur || running) return;
    if (!window.confirm(`Delete session "${cur.title}" and its chat history?`)) return;
    await api.deleteSession(cur.id);
    const remaining = sessions.filter((s) => s.id !== cur.id);
    if (remaining.length > 0) {
      setSessions(remaining);
      setActiveSessionId(remaining[0].id);
    } else {
      const fresh = await api.fetchSessions(activeProjectId);
      setSessions(fresh);
      setActiveSessionId(fresh.length > 0 ? fresh[0].id : "");
    }
    setTurns([]);
    setLiveEvents([]);
    setLiveText("");
  };

  const runPromptText = async (
    text: string,
    mode: "default" | "plan",
    attachmentsToSend: PendingAttachment[] = [],
  ) => {
    if (!activeSessionId || !text.trim() || running) return;
    setRunning(true);
    setLivePrompt(text);
    setLiveAttachments(attachmentsToSend);
    setLiveText("");
    setLiveEvents([]);
    setPendingApproval(null);
    setActiveTab("activity");

    const cleanAttachments: AttachmentItem[] = attachmentsToSend.map(
      ({ name, rel_path, content_type, size, is_image }) => ({
        name,
        rel_path,
        content_type,
        size,
        is_image,
      }),
    );

    try {
      await api.streamPrompt(
        activeSessionId,
        {
          prompt: text,
          model: selectedModel || undefined,
          mode,
          attachments: cleanAttachments,
        },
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
          await api.acceptSteeringChanges(activeProjectId);
          setRunning(false);
          await runPromptText(text, mode, attachmentsToSend);
          return;
        }
      }
      throw err;
    } finally {
      setRunning(false);
      setLivePrompt("");
      setLiveAttachments([]);
      setLiveText("");
      setPendingApproval(null);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if ((!promptText.trim() && pendingAttachments.length === 0) || uploadingFiles) return;
    const text = promptText.trim() || "Please inspect the attached file(s).";
    const attached = pendingAttachments;
    setPromptText("");
    setPendingAttachments([]);
    await runPromptText(text, planFirst ? "plan" : "default", attached);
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
          <div style={{ display: "flex", alignItems: "center", gap: 6, marginLeft: 8 }}>
            <span className="muted" style={{ fontSize: 12 }}>Project:</span>
            <select
              className="select"
              style={{ padding: "3px 8px", fontSize: 12 }}
              value={activeProjectId}
              onChange={(e) => handleSelectProject(e.target.value)}
              aria-label="Project selector"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.workdir === "." ? "/workspace" : `/workspace/${p.workdir}`})
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-sm"
              onClick={openProjectModal}
              title="Create or manage projects and working directories"
            >
              + Project
            </button>
          </div>
        </div>
        <div className="topbar-right">
          <button
            type="button"
            className="btn"
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            title="Toggle light/dark mode"
            aria-label="Toggle light/dark mode"
          >
            {theme === "dark" ? "☀ Light" : "🌙 Dark"}
          </button>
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
              <button
                type="button"
                className="btn"
                style={{ padding: "3px 8px", fontSize: 12 }}
                onClick={() => void handleRenameSession()}
                disabled={!activeSessionId || running}
                title="Rename current session"
              >
                Rename
              </button>
              <button
                type="button"
                className="btn btn-danger"
                style={{ padding: "3px 8px", fontSize: 12 }}
                onClick={() => void handleDeleteSession()}
                disabled={!activeSessionId || running}
                title="Delete current session"
              >
                Delete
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

          <div className="chip-row" aria-label="Active specs" style={{ alignItems: "center" }}>
            <button
              type="button"
              className="btn btn-sm"
              style={{ padding: "2px 8px", fontSize: 11, display: "inline-flex", alignItems: "center", gap: 4 }}
              onClick={openProjectModal}
              title="Change project or working directory"
            >
              <span>📁 {activeProject.workdir === "." ? "/workspace" : `/workspace/${activeProject.workdir}`}</span>
              <span style={{ color: "var(--accent)" }}>Change Dir</span>
            </button>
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
                <div className="msg-user">
                  <div>{t.prompt}</div>
                  {t.attachments && t.attachments.length > 0 && (
                    <div className="attachment-msg-grid">
                      {t.attachments.map((att, idx) => (
                        <div key={`${att.rel_path}-${idx}`} className="attachment-msg-card">
                          {att.is_image ? (
                            <AuthImage
                              projectId={activeProjectId}
                              filename={att.name}
                              alt={att.name}
                              className="attachment-msg-img"
                            />
                          ) : (
                            <span>📎</span>
                          )}
                          <span>{att.rel_path}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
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
                <div className="msg-user">
                  <div>{livePrompt}</div>
                  {liveAttachments.length > 0 && (
                    <div className="attachment-msg-grid">
                      {liveAttachments.map((att, idx) => (
                        <div key={`${att.rel_path}-${idx}`} className="attachment-msg-card">
                          {att.is_image && att.previewUrl ? (
                            <img src={att.previewUrl} alt={att.name} className="attachment-msg-img" />
                          ) : (
                            <span>📎</span>
                          )}
                          <span>{att.rel_path}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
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

          <form
            className={`composer ${composerDragOver ? "drag-over" : ""}`}
            onSubmit={handleSend}
            onDragOver={(e) => {
              e.preventDefault();
              setComposerDragOver(true);
            }}
            onDragLeave={() => setComposerDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setComposerDragOver(false);
              void handleAttachFiles(e.dataTransfer.files);
            }}
          >
            <input
              ref={promptFileInputRef}
              type="file"
              multiple
              style={{ display: "none" }}
              onChange={(e) => {
                void handleAttachFiles(e.target.files);
                e.target.value = "";
              }}
            />
            {pendingAttachments.length > 0 && (
              <div className="attachment-strip" aria-label="Attached files">
                {pendingAttachments.map((att, idx) => (
                  <div key={`${att.rel_path}-${idx}`} className="attachment-chip">
                    {att.is_image && att.previewUrl ? (
                      <img src={att.previewUrl} alt={att.name} className="attachment-thumb" />
                    ) : (
                      <span>📎</span>
                    )}
                    <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={att.rel_path}>
                      {att.name} ({formatBytes(att.size)})
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      style={{ padding: "0 5px", lineHeight: "16px" }}
                      onClick={() => removePendingAttachment(idx)}
                      aria-label={`Remove ${att.name}`}
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            )}
            <div className="composer-controls">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => promptFileInputRef.current?.click()}
                disabled={running || uploadingFiles}
                title="Upload file or image (e.g. logo) into project uploads/"
              >
                {uploadingFiles ? "Uploading..." : "+ Attach File"}
              </button>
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
                placeholder="Type your prompt, or drag/paste files & images (e.g. logo.png)..."
                value={promptText}
                onChange={(e) => setPromptText(e.target.value)}
                onPaste={(e) => {
                  const files = Array.from(e.clipboardData.files || []);
                  if (files.length > 0) {
                    e.preventDefault();
                    void handleAttachFiles(files);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend(e);
                  }
                }}
              />
              <button
                type="submit"
                className="btn btn-primary"
                disabled={running || uploadingFiles || (!promptText.trim() && pendingAttachments.length === 0)}
              >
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
                  onClick={async () => setChecksEval(await api.runChecksNow(activeProjectId))}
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
                              setChecksEval(await api.runChecksNow(activeProjectId));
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
                          const st = await api.startAppPreview(appCommand, appRootDir, activeProjectId);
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

      {projectModalOpen && (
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
          <div className="login-card" style={{ maxWidth: 540, width: "92vw" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong>Projects &amp; Working Directories</strong>
              <button type="button" className="btn btn-sm" onClick={() => setProjectModalOpen(false)}>
                Close
              </button>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 180, overflowY: "auto" }}>
              {projects.map((p) => (
                <div
                  key={p.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    padding: "6px 8px",
                    borderRadius: 6,
                    border: `1px solid ${p.id === activeProjectId ? "var(--accent)" : "var(--border)"}`,
                    background: "var(--bg-elev)",
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: 13 }}>{p.name}</div>
                    <div className="muted" style={{ fontSize: 11 }}>
                      {p.workdir === "." ? "/workspace" : `/workspace/${p.workdir}`}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 6 }}>
                    {p.id !== activeProjectId && (
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={async () => {
                          setProjectModalOpen(false);
                          await handleSelectProject(p.id);
                        }}
                      >
                        Switch
                      </button>
                    )}
                    {p.id !== "default" && (
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() => void handleDeleteProject(p.id)}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>

            <form onSubmit={handleCreateProject} style={{ display: "flex", flexDirection: "column", gap: 8, borderTop: "1px solid var(--border)", paddingTop: 10 }}>
              <strong style={{ fontSize: 13 }}>New Project</strong>
              <input
                className="input"
                placeholder="Project name (e.g. Landing Page)"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                required
              />
              <input
                className="input"
                placeholder="Working directory inside /workspace (e.g. landing-page or .)"
                value={newProjectWorkdir}
                onChange={(e) => setNewProjectWorkdir(e.target.value)}
              />
              {workspaceDirs.length > 0 && (
                <div>
                  <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>
                    Existing folders in /workspace (click to select):
                  </div>
                  <div className="dir-chip-list">
                    {workspaceDirs.map((d) => (
                      <button
                        key={d}
                        type="button"
                        className="btn btn-sm"
                        style={{ fontSize: 11, padding: "2px 8px" }}
                        onClick={() => setNewProjectWorkdir(d)}
                      >
                        {d === "." ? "/workspace (root)" : d}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {projectError && <div style={{ color: "var(--danger)", fontSize: 12 }}>{projectError}</div>}
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <button type="button" className="btn" onClick={() => setProjectModalOpen(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Create &amp; Switch
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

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
