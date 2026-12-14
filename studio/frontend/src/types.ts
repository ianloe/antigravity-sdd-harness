export interface Requirement {
  id: string;
  level: "MUST" | "SHOULD" | "MUST NOT";
  text: string;
  verify: string;
}

export interface CheckCommand {
  name: string;
  command: string;
  timeout: number;
  covers?: string[];
}

export interface SpecItem {
  id: string;
  title: string;
  version: string;
  description: string;
  mode: "always" | "glob" | "on_demand";
  globs: string;
  priority: number;
  enabled: boolean;
  requirements: Requirement[];
  checks: CheckCommand[];
  updated_at?: string;
}

export interface SpecAnalysis {
  always_on_tokens: number;
  always_on_budget: number;
  per_spec: Record<string, { bytes: number; tokens: number; over_byte_limit: boolean }>;
  warnings: string[];
}

export interface ModelOption {
  slug: string;
  label: string;
}

export interface Project {
  id: string;
  name: string;
  workdir: string;
  created_at: string;
  updated_at: string;
}

export interface AttachmentItem {
  name: string;
  rel_path: string;
  content_type: string;
  size: number;
  is_image: boolean;
}

export interface Session {
  id: string;
  title: string;
  project_id?: string;
  agy_conversation_id: string | null;
  model: string | null;
  created_at: string;
  updated_at: string;
}

export interface StreamEvent {
  event: string;
  conversation_id?: string;
  turn_id?: string;
  active_specs?: Array<{ id: string; version: string; title: string; mode: string }>;
  init?: Record<string, unknown>;
  step_update?: {
    conversation_id?: string;
    step_index?: number;
    state?: string;
    step_type?: string;
    tool_name?: string;
    text_delta?: string;
    duration_seconds?: number;
    usage?: Record<string, number>;
    tool_info?: {
      name?: string;
      parameters?: Record<string, unknown>;
      output?: string;
      error?: { type?: string; message?: string };
    };
  };
  approval?: {
    approval_id: string;
    tool_name: string;
    args: Record<string, unknown>;
    reason?: string;
  };
  line?: string;
  result?: {
    conversation_id?: string;
    status: string;
    response: string;
    duration_seconds?: number;
    num_turns?: number;
    error?: string;
    denied_actions?: Array<{ action: string; display_name: string }>;
    usage?: Record<string, number>;
  };
}

export interface Turn {
  id: string;
  session_id: string;
  prompt: string;
  mode: string;
  model: string | null;
  status: string;
  response: string;
  events: StreamEvent[];
  active_specs: Array<{ id: string; version: string; title: string; mode: string }>;
  usage?: Record<string, number> | null;
  error?: string | null;
  commit_sha?: string | null;
  modified_tests?: boolean;
  attachments?: AttachmentItem[];
  created_at: string;
}

export interface TurnDiff {
  commit_sha: string | null;
  files: Array<{ status: string; path: string }>;
  diff: string;
  error?: string | null;
}

export interface CheckEval {
  spec_id: string;
  check_name: string;
  command: string;
  status: "passed" | "failed" | "unverified";
  approved: boolean;
  returncode: number | null;
  output: string;
}

export interface RequirementStatus {
  spec_id: string;
  requirement_id: string;
  level: string;
  text: string;
  status: "passed" | "failed" | "unverified";
  log: string;
}

export interface ChecksEvaluation {
  checks: CheckEval[];
  requirements: RequirementStatus[];
  has_failures: boolean;
}

export interface AppPreviewStatus {
  running: boolean;
  pid: number | null;
  command: string;
  port: number;
  logs: string[];
}
