import React, { useEffect, useState } from "react";
import * as api from "./api";
import type { CheckCommand, Requirement, SpecItem } from "./types";

interface SpecEditorProps {
  initial: SpecItem;
  isNew: boolean;
  onSave: (spec: SpecItem) => Promise<void>;
  onCancel: () => void;
}

export function SpecEditor({ initial, isNew, onSave, onCancel }: SpecEditorProps) {
  const [spec, setSpec] = useState<SpecItem>(initial);
  const [markdown, setMarkdown] = useState<string>("");
  const [viewMode, setViewMode] = useState<"form" | "markdown">("form");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (viewMode === "form") {
      api.specToMarkdown(spec).then(setMarkdown).catch(() => {});
    }
  }, [spec, viewMode]);

  const handleSwitchMode = async (next: "form" | "markdown") => {
    if (next === viewMode) return;
    if (next === "markdown") {
      const md = await api.specToMarkdown(spec);
      setMarkdown(md);
    } else {
      const parsed = await api.markdownToSpec(markdown, spec.id || "spec");
      setSpec({ ...parsed, enabled: spec.enabled });
    }
    setViewMode(next);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSaving(true);
    try {
      let toSave = spec;
      if (viewMode === "markdown") {
        const parsed = await api.markdownToSpec(markdown, spec.id || "spec");
        toSave = { ...parsed, enabled: spec.enabled };
      }
      if (!toSave.id.trim()) {
        setError("Spec ID is required.");
        setSaving(false);
        return;
      }
      await onSave(toSave);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save spec");
    } finally {
      setSaving(false);
    }
  };

  const updateReq = (idx: number, patch: Partial<Requirement>) => {
    setSpec((prev) => ({
      ...prev,
      requirements: prev.requirements.map((r, i) => (i === idx ? { ...r, ...patch } : r)),
    }));
  };

  const addReq = () => {
    setSpec((prev) => ({
      ...prev,
      requirements: [
        ...prev.requirements,
        { id: `REQ-${prev.requirements.length + 1}`, level: "MUST", text: "", verify: "" },
      ],
    }));
  };

  const removeReq = (idx: number) => {
    setSpec((prev) => ({
      ...prev,
      requirements: prev.requirements.filter((_, i) => i !== idx),
    }));
  };

  const updateCheck = (idx: number, patch: Partial<CheckCommand>) => {
    setSpec((prev) => ({
      ...prev,
      checks: prev.checks.map((c, i) => (i === idx ? { ...c, ...patch } : c)),
    }));
  };

  const addCheck = () => {
    setSpec((prev) => ({
      ...prev,
      checks: [...prev.checks, { name: `check-${prev.checks.length + 1}`, command: "", timeout: 60 }],
    }));
  };

  const removeCheck = (idx: number) => {
    setSpec((prev) => ({
      ...prev,
      checks: prev.checks.filter((_, i) => i !== idx),
    }));
  };

  return (
    <form className="spec-editor" onSubmit={handleSave}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <strong>{isNew ? "New Spec" : `Edit: ${initial.id}`}</strong>
        <div style={{ display: "flex", gap: 6 }}>
          <button
            type="button"
            className={`btn ${viewMode === "form" ? "btn-primary" : ""}`}
            onClick={() => handleSwitchMode("form")}
          >
            Form
          </button>
          <button
            type="button"
            className={`btn ${viewMode === "markdown" ? "btn-primary" : ""}`}
            onClick={() => handleSwitchMode("markdown")}
          >
            Markdown
          </button>
        </div>
      </div>

      {viewMode === "markdown" ? (
        <textarea
          className="textarea"
          style={{ minHeight: 380, fontFamily: "var(--font-mono)", fontSize: 12 }}
          value={markdown}
          onChange={(e) => setMarkdown(e.target.value)}
        />
      ) : (
        <div className="editor-fields">
          <div className="field-row">
            <label>
              <span>ID</span>
              <input
                className="input"
                value={spec.id}
                disabled={!isNew}
                onChange={(e) => setSpec({ ...spec, id: e.target.value.toLowerCase().replace(/[^a-z0-9_-]/g, "-") })}
                required
              />
            </label>
            <label>
              <span>Version</span>
              <input
                className="input"
                value={spec.version}
                onChange={(e) => setSpec({ ...spec, version: e.target.value })}
              />
            </label>
          </div>

          <label>
            <span>Title</span>
            <input
              className="input"
              value={spec.title}
              onChange={(e) => setSpec({ ...spec, title: e.target.value })}
              required
            />
          </label>

          <label>
            <span>Description</span>
            <input
              className="input"
              value={spec.description}
              onChange={(e) => setSpec({ ...spec, description: e.target.value })}
            />
          </label>

          <div className="field-row">
            <label>
              <span>Mode</span>
              <select
                className="select"
                value={spec.mode}
                onChange={(e) => setSpec({ ...spec, mode: e.target.value as SpecItem["mode"] })}
              >
                <option value="always">always (always_on)</option>
                <option value="glob">glob (file pattern)</option>
                <option value="on_demand">on_demand (model_decision)</option>
              </select>
            </label>
            <label>
              <span>Priority</span>
              <input
                className="input"
                type="number"
                value={spec.priority}
                onChange={(e) => setSpec({ ...spec, priority: Number(e.target.value) || 0 })}
              />
            </label>
          </div>

          {spec.mode === "glob" && (
            <label>
              <span>Globs (comma-separated)</span>
              <input
                className="input"
                placeholder="*.py, **/*.py"
                value={spec.globs}
                onChange={(e) => setSpec({ ...spec, globs: e.target.value })}
              />
            </label>
          )}

          <div className="subsection">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong>Requirements ({spec.requirements.length})</strong>
              <button type="button" className="btn" onClick={addReq}>+ Add Req</button>
            </div>
            {spec.requirements.map((req, idx) => (
              <div key={idx} className="subcard">
                <div className="field-row">
                  <input
                    className="input"
                    placeholder="ID (e.g. SEC-1)"
                    value={req.id}
                    onChange={(e) => updateReq(idx, { id: e.target.value })}
                  />
                  <select
                    className="select"
                    value={req.level}
                    onChange={(e) => updateReq(idx, { level: e.target.value as Requirement["level"] })}
                  >
                    <option value="MUST">MUST</option>
                    <option value="SHOULD">SHOULD</option>
                    <option value="MUST NOT">MUST NOT</option>
                  </select>
                  <button type="button" className="btn btn-danger" onClick={() => removeReq(idx)}>×</button>
                </div>
                <textarea
                  className="textarea"
                  placeholder="Requirement text..."
                  value={req.text}
                  onChange={(e) => updateReq(idx, { text: e.target.value })}
                />
                <input
                  className="input"
                  placeholder="How to verify..."
                  value={req.verify}
                  onChange={(e) => updateReq(idx, { verify: e.target.value })}
                />
              </div>
            ))}
          </div>

          <div className="subsection">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong>Checks ({spec.checks.length})</strong>
              <button type="button" className="btn" onClick={addCheck}>+ Add Check</button>
            </div>
            {spec.checks.map((chk, idx) => (
              <div key={idx} className="subcard">
                <div className="field-row">
                  <input
                    className="input"
                    placeholder="Check name"
                    value={chk.name}
                    onChange={(e) => updateCheck(idx, { name: e.target.value })}
                  />
                  <input
                    className="input"
                    type="number"
                    style={{ width: 80 }}
                    value={chk.timeout}
                    onChange={(e) => updateCheck(idx, { timeout: Number(e.target.value) || 60 })}
                  />
                  <button type="button" className="btn btn-danger" onClick={() => removeCheck(idx)}>×</button>
                </div>
                <input
                  className="input"
                  placeholder="Shell command (requires approval before running)"
                  value={chk.command}
                  onChange={(e) => updateCheck(idx, { command: e.target.value })}
                />
                <input
                  className="input"
                  placeholder="Covers requirement IDs (comma-separated, e.g. REQ-1, REQ-2)"
                  value={(chk.covers || []).join(", ")}
                  onChange={(e) =>
                    updateCheck(idx, {
                      covers: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                    })
                  }
                />
              </div>
            ))}
          </div>
        </div>
      )}

      {error && <div style={{ color: "var(--danger)", fontSize: 12 }}>{error}</div>}
      <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn-primary" disabled={saving}>
          {saving ? "Saving..." : "Save Spec"}
        </button>
      </div>
    </form>
  );
}
