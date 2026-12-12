import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import SPEC_ID_RE

MAX_RULE_BYTES = 24_000
ALWAYS_ON_TOKEN_WARN = 16_000
ALWAYS_ON_TOKEN_LIMIT = 20_000

MODE_TO_TRIGGER = {
    "always": "always_on",
    "glob": "glob",
    "on_demand": "model_decision",
}

TRIGGER_TO_MODE = {
    "always_on": "always",
    "glob": "glob",
    "model_decision": "on_demand",
    "always": "always",
    "on_demand": "on_demand",
}


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars per token) for budget warnings."""
    return max(1, (len(text.encode("utf-8")) + 3) // 4) if text else 0


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def spec_to_markdown(spec: dict[str, Any]) -> str:
    """Serialize a SpecItem dict into editable Markdown with YAML frontmatter."""
    lines = [
        "---",
        f"id: {spec['id']}",
        f"title: {_yaml_quote(spec.get('title', spec['id']))}",
        f"version: {_yaml_quote(spec.get('version', '1.0.0'))}",
        f"mode: {spec.get('mode', 'always')}",
        f"priority: {int(spec.get('priority', 100))}",
    ]
    if spec.get("description"):
        lines.append(f"description: {_yaml_quote(spec['description'])}")
    if spec.get("globs"):
        lines.append(f"globs: {_yaml_quote(spec['globs'])}")
    lines.append("---")
    lines.append("")
    lines.append(f"# {spec.get('title', spec['id'])}")
    if spec.get("description"):
        lines.append("")
        lines.append(spec["description"])
    lines.append("")
    lines.append("## Requirements")
    lines.append("")
    for idx, req in enumerate(spec.get("requirements", []), start=1):
        rid = req.get("id") or f"REQ-{idx}"
        level = req.get("level", "MUST")
        text = req.get("text", "").strip()
        verify = req.get("verify", "").strip()
        lines.append(f"{idx}. [{rid}] **{level}**: {text}")
        if verify:
            lines.append(f"   - Verify: {verify}")
    checks = spec.get("checks", [])
    if checks:
        lines.append("")
        lines.append("## Checks")
        lines.append("")
        for chk in checks:
            name = chk.get("name", "check")
            timeout = int(chk.get("timeout", 60))
            cmd = chk.get("command", "").strip()
            covers = [str(c).strip() for c in chk.get("covers", []) if str(c).strip()]
            covers_part = f" [covers: {', '.join(covers)}]" if covers else ""
            lines.append(f"- **{name}** (`{timeout}s`){covers_part}: `{cmd}`")
    lines.append("")
    return "\n".join(lines)


def markdown_to_spec(md_text: str, fallback_id: str = "imported-spec") -> dict[str, Any]:
    """Parse a Markdown spec file (with optional YAML frontmatter) into a SpecItem dict."""
    text = md_text.strip()
    meta: dict[str, str] = {}
    body = text

    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            fm_raw, body = parts[1], parts[2].strip()
            for line in fm_raw.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    meta[k] = v

    # Infer title from first H1 if not in frontmatter
    title = meta.get("title", "")
    if not title:
        m = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        title = m.group(1).strip() if m else fallback_id

    if meta.get("id"):
        spec_id = meta["id"].strip()
    else:
        spec_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", fallback_id).strip("-").lower() or "spec"
    raw_mode = meta.get("mode") or meta.get("trigger") or "always"
    mode = TRIGGER_TO_MODE.get(raw_mode, "always")
    try:
        priority = int(meta.get("priority", "100"))
    except ValueError:
        priority = 100

    requirements: list[dict[str, str]] = []
    checks: list[dict[str, Any]] = []

    req_pattern = re.compile(
        r"^\d+\.\s+(?:\[([^\]]+)\]\s+)?(?:\*\*(MUST NOT|MUST|SHOULD)\*\*| (MUST NOT|MUST|SHOULD))?:\s*(.+)$"
    )
    verify_pattern = re.compile(r"^\s*-\s*Verify:\s*(.+)$", re.IGNORECASE)
    check_pattern = re.compile(r"^-\s+\*\*(.+?)\*\*\s*(?:\(`?(\d+)s`?\))?(?:\s+\[covers:\s*([^\]]+)\])?:\s*`(.+)`$")

    in_checks = False
    for line in body.splitlines():
        stripped = line.strip()
        if re.match(r"^##\s+Checks\b", stripped, re.IGNORECASE):
            in_checks = True
            continue
        if re.match(r"^##\s+Requirements\b", stripped, re.IGNORECASE):
            in_checks = False
            continue

        if in_checks:
            cm = check_pattern.match(stripped)
            if cm:
                raw_covers = cm.group(3) or ""
                covers = [c.strip() for c in raw_covers.split(",") if c.strip()]
                checks.append(
                    {
                        "name": cm.group(1).strip(),
                        "timeout": int(cm.group(2) or 60),
                        "covers": covers,
                        "command": cm.group(4).strip(),
                    }
                )
            continue

        rm = req_pattern.match(stripped)
        if rm:
            rid = (rm.group(1) or f"REQ-{len(requirements) + 1}").strip()
            level = (rm.group(2) or rm.group(3) or "MUST").strip()
            req_text = rm.group(4).strip()
            requirements.append({"id": rid, "level": level, "text": req_text, "verify": ""})
        elif requirements:
            vm = verify_pattern.match(line)
            if vm:
                requirements[-1]["verify"] = vm.group(1).strip()

    # Fallback: if no numbered requirements were parsed, create one from body
    if not requirements and body:
        clean_body = re.sub(r"^#\s+.+\n?", "", body).strip()
        if clean_body:
            requirements.append(
                {"id": "REQ-1", "level": "MUST", "text": clean_body[:500], "verify": ""}
            )

    return {
        "id": spec_id,
        "title": title,
        "version": meta.get("version", "1.0.0"),
        "description": meta.get("description", ""),
        "mode": mode,
        "globs": meta.get("globs") or meta.get("glob") or "",
        "priority": priority,
        "enabled": True,
        "requirements": requirements,
        "checks": checks,
    }


def compile_rule_markdown(spec: dict[str, Any]) -> str:
    """Compile a SpecItem into an Antigravity .agents/rules/spec-<id>.md file."""
    trigger = MODE_TO_TRIGGER.get(spec.get("mode", "always"), "always_on")
    description = spec.get("description") or spec.get("title") or spec["id"]

    fm = [
        "---",
        f"trigger: {trigger}",
        f"description: {_yaml_quote(description)}",
    ]
    if trigger == "glob":
        globs = spec.get("globs") or "*"
        fm.append(f"globs: {_yaml_quote(globs)}")
    fm.append("---")

    body = [
        "",
        f"# Spec: {spec.get('title', spec['id'])} (`{spec['id']}` v{spec.get('version', '1.0.0')}, priority {spec.get('priority', 100)})",
        "",
    ]
    if spec.get("description"):
        body.append(spec["description"])
        body.append("")

    for idx, req in enumerate(spec.get("requirements", []), start=1):
        rid = req.get("id") or f"REQ-{idx}"
        level = req.get("level", "MUST")
        text = req.get("text", "").strip()
        verify = req.get("verify", "").strip()
        body.append(f"{idx}. `[{rid}]` **{level}**: {text}")
        if verify:
            body.append(f"   - How to verify: {verify}")

    compiled = "\n".join(fm + body).strip() + "\n"
    raw = compiled.encode("utf-8")
    if len(raw) > MAX_RULE_BYTES:
        # Truncate safely at UTF-8 boundary with explicit notice
        notice = "\n\n[TRUNCATED: exceeded 24,000 byte per-rule limit]\n"
        limit = MAX_RULE_BYTES - len(notice.encode("utf-8"))
        compiled = raw[:limit].decode("utf-8", errors="ignore") + notice
    return compiled


def house_rule_markdown() -> str:
    return (
        "---\n"
        "trigger: always_on\n"
        'description: "Spec Studio house rules for requirement citation, conflict handling, and priority."\n'
        "---\n\n"
        "# Spec Studio House Rules\n\n"
        "1. **Cite requirement IDs**: Whenever your work satisfies or references a spec requirement, cite its ID in brackets (for example, `[SEC-1]`).\n"
        "2. **Stop on prompt conflict**: If the user's prompt directly conflicts with a `MUST` or `MUST NOT` requirement in an active spec, stop and ask the user how to proceed before making conflicting changes.\n"
        "3. **Priority resolution**: If two active specs conflict with each other, the spec with the higher `priority` number wins—state explicitly which spec and requirement took precedence.\n"
    )


def analyze_specs(specs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute token estimates, duplicate requirement IDs, and potential conflicts."""
    warnings: list[str] = []
    seen_req_ids: dict[str, list[str]] = {}
    always_on_tokens = estimate_tokens(house_rule_markdown())
    per_spec_stats: dict[str, dict[str, Any]] = {}

    for spec in specs:
        compiled = compile_rule_markdown(spec)
        byte_len = len(compiled.encode("utf-8"))
        tok = estimate_tokens(compiled)
        per_spec_stats[spec["id"]] = {
            "bytes": byte_len,
            "tokens": tok,
            "over_byte_limit": byte_len >= MAX_RULE_BYTES,
        }
        if byte_len >= MAX_RULE_BYTES:
            warnings.append(f"Spec '{spec['id']}' exceeds 24,000 byte limit ({byte_len} bytes).")

        if spec.get("enabled"):
            if spec.get("mode") == "always":
                always_on_tokens += tok
            for req in spec.get("requirements", []):
                rid = req.get("id", "").strip()
                if rid:
                    seen_req_ids.setdefault(rid, []).append(spec["id"])

    for rid, spec_ids in seen_req_ids.items():
        if len(spec_ids) > 1:
            warnings.append(f"Duplicate requirement ID '{rid}' across specs: {', '.join(spec_ids)}.")

    # Simple conflict heuristic: same requirement text subject with MUST vs MUST NOT across enabled specs
    stopwords = {
        "must", "should", "shall", "each", "with", "from", "that", "this", "have",
        "into", "only", "when", "used", "using", "never", "always", "every", "none",
        "more", "than", "over", "same", "also", "other", "such", "both", "will",
        "allow", "allowed", "list", "system", "state", "without", "before", "after",
    }
    enabled_reqs: list[tuple[str, str, str, str]] = []
    for spec in specs:
        if not spec.get("enabled"):
            continue
        for req in spec.get("requirements", []):
            enabled_reqs.append((spec["id"], req.get("id", ""), req.get("level", "MUST"), req.get("text", "").lower()))
    for i in range(len(enabled_reqs)):
        s1, r1, l1, t1 = enabled_reqs[i]
        for j in range(i + 1, len(enabled_reqs)):
            s2, r2, l2, t2 = enabled_reqs[j]
            if s1 == s2:
                continue
            if {l1, l2} == {"MUST", "MUST NOT"}:
                w1 = {w for w in re.findall(r"[a-z]{4,}", t1) if w not in stopwords}
                w2 = {w for w in re.findall(r"[a-z]{4,}", t2) if w not in stopwords}
                overlap = w1 & w2
                if len(overlap) >= 3:
                    warnings.append(
                        f"Potential conflict between {s1}[{r1}] ({l1}) and {s2}[{r2}] ({l2}) on: {', '.join(sorted(overlap)[:4])}."
                    )

    if always_on_tokens > ALWAYS_ON_TOKEN_LIMIT:
        warnings.append(
            f"always_on rules total ~{always_on_tokens} tokens, exceeding the 20,000-token budget (Antigravity may demote large rules to pointers)."
        )
    elif always_on_tokens > ALWAYS_ON_TOKEN_WARN:
        warnings.append(
            f"always_on rules total ~{always_on_tokens} tokens (approaching the 20,000-token budget)."
        )

    return {
        "always_on_tokens": always_on_tokens,
        "always_on_budget": ALWAYS_ON_TOKEN_LIMIT,
        "per_spec": per_spec_stats,
        "warnings": warnings,
    }


def write_compiled_rules(specs: list[dict[str, Any]], generated_agents_dir: Path) -> list[str]:
    """Regenerate .agents/rules/ atomically from active specs, keeping the mounted dir in place."""
    generated_agents_dir.mkdir(parents=True, exist_ok=True)
    rules_dir = generated_agents_dir / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)

    staging_dir = Path(tempfile.mkdtemp(prefix=".rules_tmp_", dir=str(generated_agents_dir)))
    try:
        written: list[str] = []
        house_name = "00-house-rule.md"
        (staging_dir / house_name).write_text(house_rule_markdown(), encoding="utf-8")
        written.append(house_name)

        enabled_specs = sorted(
            [s for s in specs if s.get("enabled") and SPEC_ID_RE.match(str(s.get("id", "")))],
            key=lambda s: (-int(s.get("priority", 100)), s["id"]),
        )
        for spec in enabled_specs:
            filename = f"spec-{spec['id']}.md"
            (staging_dir / filename).write_text(compile_rule_markdown(spec), encoding="utf-8")
            written.append(filename)

        # Atomically replace each file inside rules_dir, then remove stale .md files
        target_names = set(written)
        for name in written:
            os.replace(staging_dir / name, rules_dir / name)
        for existing in rules_dir.glob("*.md"):
            if existing.name not in target_names:
                existing.unlink()
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)

    write_hooks_config(generated_agents_dir)
    return written


def write_hooks_config(generated_agents_dir: Path) -> None:
    """Write .agents/hooks.json and pre_tool_hook.py for Spec Studio approval cards."""
    import json

    hook_script = '''import json
import os
import re
import shlex
import sys
import urllib.request

WORKSPACE = "/workspace"
SHELL_META_RE = re.compile(r"[|&;><`\\$*?\\[\\]~\\n\\r{}]")

SAFE_FILE_TOOLS = {
    "view_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "sed_file",
    "list_dir",
    "find_by_name",
    "grep_search",
    "read_file",
    "write_file",
    "edit_file",
}

WRITE_FILE_TOOLS = {
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "sed_file",
    "write_file",
    "edit_file",
}

def is_steering_path(raw_path: str) -> bool:
    norm = os.path.normpath(raw_path)
    parts = [p.lower() for p in norm.split("/") if p]
    if not parts:
        return False
    if ".agents" in parts:
        return True
    return parts[-1] in {"agents.md", "gemini.md"}

def deny(reason: str) -> None:
    print(json.dumps({"decision": "deny", "reason": reason}))
    sys.exit(0)

def is_in_workspace(raw_path: str) -> bool:
    if not raw_path:
        return True
    expanded = os.path.expanduser(raw_path)
    if not os.path.isabs(expanded):
        expanded = os.path.join(WORKSPACE, expanded)
    real = os.path.realpath(expanded)
    return real == WORKSPACE or real.startswith(WORKSPACE + "/")

def is_safe_allowlisted_command(cmd: str) -> bool:
    if not cmd or SHELL_META_RE.search(cmd):
        return False
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return False
    if not tokens:
        return False
    # Reject any token referencing .gemini, /proc, or .. traversal
    for tok in tokens:
        if ".gemini" in tok or "/proc/" in tok or ".." in tok.split("/"):
            return False
    head = tokens[0]
    if head == "pwd" and len(tokens) == 1:
        return True
    if head == "ls":
        return all(not t.startswith("/") or is_in_workspace(t) for t in tokens[1:])
    if head == "git" and len(tokens) >= 2 and tokens[1] in ("status", "diff", "log"):
        return True
    if head == "pytest":
        return True
    if tokens[:3] == ["python3", "-m", "pytest"]:
        return True
    if tokens == ["npm", "test"]:
        return True
    return False

def main() -> None:
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        deny("Invalid hook payload")
    tool = payload.get("toolCall", {})
    if not isinstance(tool, dict):
        deny("Invalid toolCall payload")
    name = str(tool.get("name", ""))
    args = tool.get("args", {})
    if not isinstance(args, dict):
        deny("Invalid toolCall args")
    print(f"[pre_tool_hook] tool={name} keys={sorted(args.keys())}", file=sys.stderr)

    if name in SAFE_FILE_TOOLS:
        path_keys = (
            "Path",
            "TargetFile",
            "TargetPath",
            "AbsolutePath",
            "FilePath",
            "DirectoryPath",
            "SearchPath",
            "SearchDirectory",
            "NotebookPath",
            "path",
            "file_path",
            "target_file",
            "directory_path",
            "search_path",
        )
        for key in path_keys:
            val = str(args.get(key) or "")
            if val and not is_in_workspace(val):
                deny(f"Access outside /workspace denied: {val}")
            if val and name in WRITE_FILE_TOOLS and is_steering_path(val):
                deny(f"Steering file modification denied: {val}")
        print(json.dumps({"decision": "allow"}))
        sys.exit(0)

    if name == "run_command":
        cmd = str(args.get("CommandLine", ""))
        if is_safe_allowlisted_command(cmd):
            print(json.dumps({"decision": "auto_approve", "reason": "Exact allowlisted workspace command"}))
            sys.exit(0)

        hook_token = os.environ.get("SPEC_STUDIO_HOOK_TOKEN", "")
        req = urllib.request.Request(
            "http://127.0.0.1:8092/internal/hook-approval",
            data=json.dumps({"tool_name": name, "args": args, "reason": "Command requires approval in Spec Studio"}).encode(),
            headers={"Content-Type": "application/json", "X-Hook-Token": hook_token},
        )
        try:
            with urllib.request.urlopen(req, timeout=125) as resp:
                data = json.loads(resp.read().decode())
                if not isinstance(data, dict) or "decision" not in data:
                    deny("Invalid approval response")
                print(json.dumps(data))
                sys.exit(0)
        except Exception as exc:
            deny(f"Approval required (bridge unavailable): {exc}")

    deny(f"Tool not on allowlist: {name}")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        deny(f"Hook error (fail-closed): {exc}")
'''
    (generated_agents_dir / "pre_tool_hook.py").write_text(hook_script, encoding="utf-8")

    hooks_cfg = {
        "spec-studio-pre": {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python3 /workspace/.agents/pre_tool_hook.py",
                            "timeout": 130,
                        }
                    ],
                }
            ]
        }
    }
    (generated_agents_dir / "hooks.json").write_text(json.dumps(hooks_cfg, indent=2), encoding="utf-8")
