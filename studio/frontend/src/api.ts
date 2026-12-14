import type { AppPreviewStatus, AttachmentItem, ChecksEvaluation, ModelOption, Project, Session, SpecAnalysis, SpecItem, StreamEvent, Turn, TurnDiff } from "./types";

const TOKEN_KEY = "spec_studio_bearer_token";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401) {
    setToken(null);
    throw new Error("UNAUTHORIZED");
  }
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export async function login(password: string): Promise<string> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  if (!res.ok) {
    throw new Error("Invalid password");
  }
  const data = (await res.json()) as { token: string };
  setToken(data.token);
  return data.token;
}

export async function logout(): Promise<void> {
  try {
    await apiFetch("/api/auth/logout", { method: "POST" });
  } catch {
    // ignore network errors on sign-out
  } finally {
    setToken(null);
  }
}

export async function checkAuth(): Promise<boolean> {
  if (!getToken()) return false;
  try {
    await apiFetch<{ authenticated: boolean }>("/api/auth/me");
    return true;
  } catch {
    return false;
  }
}

export async function fetchHealth(): Promise<{ status: string; backend: string; agent_reachable: boolean }> {
  return apiFetch("/api/health");
}

export async function setBackendMode(mode: "fake" | "live"): Promise<{ backend: string }> {
  return apiFetch(`/api/settings/backend?mode=${mode}`, { method: "POST" });
}

export async function fetchAgyAuthStatus(): Promise<{ signed_in: boolean; detail: string }> {
  return apiFetch("/api/agy/auth/status");
}

export async function startAgyLogin(): Promise<{ url: string }> {
  return apiFetch("/api/agy/auth/login/start", { method: "POST" });
}

export async function completeAgyLogin(code: string): Promise<{ signed_in: boolean; detail: string }> {
  return apiFetch("/api/agy/auth/login/complete", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function fetchTurnDiff(turnId: string): Promise<TurnDiff> {
  return apiFetch(`/api/turns/${encodeURIComponent(turnId)}/diff`);
}

export async function revertTurn(turnId: string): Promise<{ reverted: boolean; revert_commit_sha?: string; error?: string }> {
  return apiFetch(`/api/turns/${encodeURIComponent(turnId)}/revert`, { method: "POST" });
}

export async function fetchLatestChecks(): Promise<ChecksEvaluation> {
  return apiFetch("/api/checks/latest");
}

export async function approveCheck(specId: string, checkName: string, command: string): Promise<void> {
  await apiFetch("/api/checks/approve", {
    method: "POST",
    body: JSON.stringify({ spec_id: specId, check_name: checkName, command }),
  });
}

export async function runChecksNow(projectId = "default"): Promise<ChecksEvaluation> {
  return apiFetch(`/api/checks/run?project_id=${encodeURIComponent(projectId)}`, { method: "POST" });
}

export async function fetchAppStatus(): Promise<AppPreviewStatus> {
  return apiFetch("/api/app/status");
}

export async function startAppPreview(command: string, rootDir = "", projectId = "default"): Promise<AppPreviewStatus> {
  return apiFetch("/api/app/start", {
    method: "POST",
    body: JSON.stringify({ command, root_dir: rootDir, project_id: projectId }),
  });
}

export async function stopAppPreview(): Promise<AppPreviewStatus> {
  return apiFetch("/api/app/stop", { method: "POST" });
}

export async function fetchModels(): Promise<ModelOption[]> {
  const data = await apiFetch<{ models: ModelOption[] }>("/api/models");
  return data.models;
}

export async function fetchSpecs(): Promise<{ specs: SpecItem[]; analysis: SpecAnalysis }> {
  return apiFetch<{ specs: SpecItem[]; analysis: SpecAnalysis }>("/api/specs");
}

export async function saveSpec(spec: SpecItem): Promise<{ spec: SpecItem; analysis: SpecAnalysis }> {
  return apiFetch("/api/specs", {
    method: "POST",
    body: JSON.stringify(spec),
  });
}

export async function deleteSpec(specId: string): Promise<{ deleted: boolean; analysis: SpecAnalysis }> {
  return apiFetch(`/api/specs/${encodeURIComponent(specId)}`, { method: "DELETE" });
}

export async function duplicateSpec(specId: string): Promise<{ spec: SpecItem; analysis: SpecAnalysis }> {
  return apiFetch(`/api/specs/${encodeURIComponent(specId)}/duplicate`, { method: "POST" });
}

export async function exportSpecMarkdown(specId: string): Promise<string> {
  const token = getToken();
  const res = await fetch(`/api/specs/${encodeURIComponent(specId)}/export`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error(`Export failed: ${res.status}`);
  return await res.text();
}

export async function importSpecs(
  files: Array<{ filename: string; content: string }>,
  confirmOverwrite = false,
): Promise<{ specs: SpecItem[]; analysis: SpecAnalysis }> {
  return apiFetch("/api/specs/import", {
    method: "POST",
    body: JSON.stringify({ files, confirm_overwrite: confirmOverwrite }),
  });
}

export async function specToMarkdown(spec: SpecItem): Promise<string> {
  const data = await apiFetch<{ markdown: string }>("/api/specs/to-markdown", {
    method: "POST",
    body: JSON.stringify(spec),
  });
  return data.markdown;
}

export async function markdownToSpec(markdown: string, fallbackId = "spec"): Promise<SpecItem> {
  const data = await apiFetch<{ spec: SpecItem }>("/api/specs/from-markdown", {
    method: "POST",
    body: JSON.stringify({ markdown, fallback_id: fallbackId }),
  });
  return data.spec;
}

export async function toggleSpec(specId: string, enabled: boolean): Promise<{ spec: SpecItem; analysis: SpecAnalysis }> {
  return apiFetch<{ spec: SpecItem; analysis: SpecAnalysis }>(
    `/api/specs/${encodeURIComponent(specId)}/toggle?enabled=${enabled}`,
    { method: "POST" },
  );
}

export async function fetchProjects(): Promise<Project[]> {
  const data = await apiFetch<{ projects: Project[] }>("/api/projects");
  return data.projects;
}

export async function createProject(name: string, workdir: string): Promise<Project> {
  const data = await apiFetch<{ project: Project }>("/api/projects", {
    method: "POST",
    body: JSON.stringify({ name, workdir }),
  });
  return data.project;
}

export async function deleteProject(projectId: string): Promise<void> {
  await apiFetch(`/api/projects/${encodeURIComponent(projectId)}`, { method: "DELETE" });
}

export async function fetchWorkspaceDirs(): Promise<string[]> {
  const data = await apiFetch<{ dirs: string[] }>("/api/workspace/dirs");
  return data.dirs;
}

export async function uploadProjectFiles(
  projectId: string,
  files: Array<{ name: string; content_type: string; data_base64: string }>,
): Promise<AttachmentItem[]> {
  const data = await apiFetch<{ files: AttachmentItem[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/uploads`,
    {
      method: "POST",
      body: JSON.stringify({ files }),
    },
  );
  return data.files;
}

export async function fetchUploadBlobUrl(projectId: string, filename: string): Promise<string> {
  const token = getToken();
  const res = await fetch(
    `/api/projects/${encodeURIComponent(projectId)}/uploads/${encodeURIComponent(filename)}`,
    { headers: token ? { Authorization: `Bearer ${token}` } : {} },
  );
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function fetchSessions(projectId?: string): Promise<Session[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  const data = await apiFetch<{ sessions: Session[] }>(`/api/sessions${qs}`);
  return data.sessions;
}

export async function createSession(title = "New Session", model?: string, projectId = "default"): Promise<Session> {
  const data = await apiFetch<{ session: Session }>("/api/sessions", {
    method: "POST",
    body: JSON.stringify({ title, model, project_id: projectId }),
  });
  return data.session;
}

export async function updateSession(
  sessionId: string,
  payload: { title?: string; project_id?: string },
): Promise<Session> {
  const data = await apiFetch<{ session: Session }>(`/api/sessions/${encodeURIComponent(sessionId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  return data.session;
}

export async function deleteSession(sessionId: string): Promise<void> {
  await apiFetch(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
}

export async function fetchTurns(sessionId: string): Promise<{ session: Session; turns: Turn[] }> {
  return apiFetch(`/api/sessions/${encodeURIComponent(sessionId)}/turns`);
}

export async function cancelTurn(sessionId: string): Promise<void> {
  await apiFetch(`/api/sessions/${encodeURIComponent(sessionId)}/cancel`, { method: "POST" });
}

export async function submitApproval(approvalId: string, decision: "auto_approve" | "deny", reason = ""): Promise<void> {
  await apiFetch(`/api/approvals/${encodeURIComponent(approvalId)}`, {
    method: "POST",
    body: JSON.stringify({ decision, reason }),
  });
}

export async function acceptSteeringChanges(projectId = "default"): Promise<{ accepted: boolean; files: string[] }> {
  return apiFetch(`/api/steering/accept?project_id=${encodeURIComponent(projectId)}`, { method: "POST" });
}

export async function streamPrompt(
  sessionId: string,
  payload: { prompt: string; model?: string; mode: "default" | "accept-edits" | "auto" | "plan"; attachments?: AttachmentItem[] },
  onEvent: (evt: StreamEvent) => void,
): Promise<void> {
  const token = getToken();
  const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/prompt`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(payload),
  });
  if (res.status === 401) {
    setToken(null);
    throw new Error("UNAUTHORIZED");
  }
  if (!res.ok || !res.body) {
    throw new Error(await res.text());
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      for (const line of part.split("\n")) {
        if (line.startsWith("data: ")) {
          const jsonStr = line.slice(6).trim();
          if (jsonStr) {
            onEvent(JSON.parse(jsonStr) as StreamEvent);
          }
        }
      }
    }
  }
}
