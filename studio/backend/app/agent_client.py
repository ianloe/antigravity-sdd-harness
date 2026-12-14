import asyncio
import json
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

import httpx


def parse_stream_line(raw_line: str) -> dict[str, Any] | None:
    """Parse a single NDJSON line from agy --output-format stream-json."""
    line = raw_line.strip()
    if not line:
        return None
    try:
        data = json.loads(line)
        if isinstance(data, dict):
            return data
        return {"event": "stderr", "line": line}
    except json.JSONDecodeError:
        return {"event": "stderr", "line": line}


def evaluate_turn_result(result_payload: dict[str, Any] | None, returncode: int | None = None) -> dict[str, Any]:
    """Treat a turn as successful ONLY if result.status == 'SUCCESS'."""
    if not result_payload:
        return {
            "status": "ERROR",
            "response": "",
            "error": f"Agent exited without a result event (returncode={returncode})",
        }
    status = result_payload.get("status", "ERROR")
    if status != "SUCCESS":
        return {
            **result_payload,
            "status": status,
            "error": result_payload.get("error") or f"Turn ended with status {status}",
        }
    return result_payload


class AgentBackend(ABC):
    @abstractmethod
    async def list_models(self) -> list[dict[str, str]]:
        raise NotImplementedError

    @abstractmethod
    async def run_turn(
        self,
        prompt: str,
        conversation_id: str | None,
        model: str | None,
        mode: str,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
        cancel_event: asyncio.Event,
        workdir: str = ".",
    ) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def submit_approval(
        self, approval_id: str, decision: str, reason: str = ""
    ) -> bool:
        raise NotImplementedError


class FakeBackend(AgentBackend):
    """Replays realistic recorded stream-json events from the Phase 0 spike."""

    def __init__(self) -> None:
        self._pending_approvals: dict[str, asyncio.Future[dict[str, str]]] = {}

    async def list_models(self) -> list[dict[str, str]]:
        return [
            {"slug": "gemini-4-hydrogen-medium", "label": "Gemini 4 Hydrogen (Medium)"},
            {"slug": "gemini-4-hydrogen-high", "label": "Gemini 4 Hydrogen (High)"},
            {"slug": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
            {"slug": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
        ]

    async def submit_approval(
        self, approval_id: str, decision: str, reason: str = ""
    ) -> bool:
        fut = self._pending_approvals.get(approval_id)
        if fut and not fut.done():
            fut.set_result({"decision": decision, "reason": reason})
            return True
        return False

    async def run_turn(
        self,
        prompt: str,
        conversation_id: str | None,
        model: str | None,
        mode: str,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
        cancel_event: asyncio.Event,
        workdir: str = ".",
    ) -> dict[str, Any]:
        cid = conversation_id or str(uuid.uuid4())
        lower = prompt.lower()
        cwd_display = "/workspace" if not workdir or workdir == "." else f"/workspace/{workdir}"

        init_evt = {
            "event": "init",
            "conversation_id": cid,
            "init": {
                "cwd": cwd_display,
                "tools": ["view_file", "write_to_file", "replace_file_content", "run_command"],
                "permission_mode": "plan" if mode == "plan" else "request-review",
                "model": model or "gemini-4-hydrogen-medium",
            },
        }
        await on_event(init_evt)
        await asyncio.sleep(0.08)

        await on_event(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": cid,
                    "step_index": 0,
                    "state": "DONE",
                    "step_type": "user_input",
                },
            }
        )
        await asyncio.sleep(0.08)

        if cancel_event.is_set():
            res = {
                "event": "result",
                "result": {
                    "conversation_id": cid,
                    "status": "CANCELED",
                    "response": "",
                    "error": "Canceled by user",
                    "duration_seconds": 0.2,
                    "num_turns": 1,
                },
            }
            await on_event(res)
            return res["result"]

        # Optional simulated approval flow when prompt mentions "approve" or "install"
        if "approve" in lower or "install" in lower:
            approval_id = str(uuid.uuid4())
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[dict[str, str]] = loop.create_future()
            self._pending_approvals[approval_id] = fut

            await on_event(
                {
                    "event": "approval_request",
                    "approval": {
                        "approval_id": approval_id,
                        "tool_name": "run_command",
                        "args": {"CommandLine": "pip install fastapi"},
                        "reason": "Package installation requires approval",
                    },
                }
            )
            try:
                decision_data = await asyncio.wait_for(fut, timeout=60.0)
            except asyncio.TimeoutError:
                decision_data = {"decision": "deny", "reason": "Approval timed out"}
            finally:
                self._pending_approvals.pop(approval_id, None)

            if decision_data["decision"] == "deny":
                await on_event(
                    {
                        "event": "step_update",
                        "step_update": {
                            "conversation_id": cid,
                            "step_index": 1,
                            "state": "ERROR",
                            "step_type": "tool",
                            "tool_name": "run_command",
                            "tool_info": {
                                "name": "run_command",
                                "parameters": {"CommandLine": "pip install fastapi"},
                                "error": {
                                    "type": "TOOL_ERROR",
                                    "message": f"tool call denied by pre-tool hook: {decision_data.get('reason') or 'Denied in Spec Studio'}",
                                },
                            },
                        },
                    }
                )
            else:
                await on_event(
                    {
                        "event": "step_update",
                        "step_update": {
                            "conversation_id": cid,
                            "step_index": 1,
                            "state": "DONE",
                            "step_type": "tool",
                            "tool_name": "run_command",
                            "duration_seconds": 0.3,
                            "tool_info": {
                                "name": "run_command",
                                "parameters": {"CommandLine": "pip install fastapi"},
                                "output": "Command exited with code 0.\nSuccessfully installed fastapi\n",
                            },
                        },
                    }
                )
        elif "soft-deny" in lower:
            await on_event(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": cid,
                        "step_index": 1,
                        "state": "ERROR",
                        "step_type": "tool",
                        "tool_name": "run_command",
                        "tool_info": {
                            "name": "run_command",
                            "parameters": {"CommandLine": "echo test"},
                            "error": {
                                "type": "TOOL_ERROR",
                                "message": "permission check failed: user denied permission to run command",
                            },
                        },
                    },
                }
            )
            await on_event(
                {
                    "event": "stderr",
                    "line": 'jetski: no output produced — a tool required the "command" permission that headless mode cannot prompt for, so it was auto-denied.',
                }
            )
        else:
            await on_event(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": cid,
                        "step_index": 1,
                        "state": "ACTIVE",
                        "step_type": "tool",
                        "tool_name": "run_command",
                        "tool_info": {
                            "name": "run_command",
                            "parameters": {"CommandLine": "echo FAKE_BACKEND_OK"},
                        },
                    },
                }
            )
            await asyncio.sleep(0.15)
            await on_event(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": cid,
                        "step_index": 1,
                        "state": "DONE",
                        "step_type": "tool",
                        "tool_name": "run_command",
                        "duration_seconds": 0.15,
                        "tool_info": {
                            "name": "run_command",
                            "parameters": {"CommandLine": "echo FAKE_BACKEND_OK"},
                            "output": "Command exited with code 0.\n\nCommand output:\nFAKE_BACKEND_OK\n",
                        },
                    },
                }
            )

        if mode == "plan":
            reply = (
                f"## Implementation Plan (FakeBackend)\n\n"
                f"Analyzed prompt: `{prompt}`\n\n"
                f"1. Inspect workspace and active specs (`[SEC-1]`, `[TEST-1]`).\n"
                f"2. Implement changes cleanly without hardcoded secrets.\n"
                f"3. Run verification checks.\n\n"
                f"Approve this plan to execute."
            )
        else:
            reply = (
                f"[FakeBackend] Completed turn for: `{prompt}`\n\n"
                f"Followed active specs (`[SEC-1]`, `[TEST-1]`). Tool `run_command` executed."
            )

        # Stream text deltas
        words = reply.split(" ")
        for i in range(0, len(words), 3):
            if cancel_event.is_set():
                res = {
                    "event": "result",
                    "result": {
                        "conversation_id": cid,
                        "status": "CANCELED",
                        "response": "",
                        "error": "Canceled by user",
                        "duration_seconds": 0.5,
                        "num_turns": 1,
                    },
                }
                await on_event(res)
                return res["result"]
            chunk = " ".join(words[i : i + 3]) + (" " if i + 3 < len(words) else "")
            await on_event(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": cid,
                        "step_index": 2,
                        "state": "ACTIVE",
                        "step_type": "agent_response",
                        "text_delta": chunk,
                    },
                }
            )
            await asyncio.sleep(0.05)

        await on_event(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": cid,
                    "step_index": 2,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "text_delta": "\n",
                    "duration_seconds": 0.4,
                    "usage": {
                        "input_tokens": 1200,
                        "output_tokens": 85,
                        "thinking_tokens": 20,
                        "cache_read_tokens": 800,
                        "total_tokens": 1285,
                    },
                },
            }
        )

        result_payload = {
            "conversation_id": cid,
            "status": "SUCCESS",
            "response": reply + "\n",
            "duration_seconds": 0.85,
            "num_turns": 1,
            "usage": {
                "input_tokens": 1200,
                "output_tokens": 85,
                "thinking_tokens": 20,
                "cache_read_tokens": 800,
                "total_tokens": 1285,
            },
        }
        await on_event({"event": "result", "result": result_payload})
        return result_payload


class LiveAgentBackend(AgentBackend):
    """Streams events from the isolated `agent` container runner API."""

    def __init__(self, runner_url: str, runner_token: str) -> None:
        self.runner_url = runner_url.rstrip("/")
        self.runner_token = runner_token

    def _headers(self) -> dict[str, str]:
        return {"X-Runner-Token": self.runner_token}

    async def list_models(self) -> list[dict[str, str]]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{self.runner_url}/models", headers=self._headers())
            r.raise_for_status()
            return r.json().get("models", [])

    async def submit_approval(
        self, approval_id: str, decision: str, reason: str = ""
    ) -> bool:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(
                f"{self.runner_url}/hooks/decision/{approval_id}",
                headers=self._headers(),
                json={"decision": decision, "reason": reason},
            )
            return r.status_code == 200

    async def run_turn(
        self,
        prompt: str,
        conversation_id: str | None,
        model: str | None,
        mode: str,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
        cancel_event: asyncio.Event,
        workdir: str = ".",
    ) -> dict[str, Any]:
        last_result: dict[str, Any] | None = None
        exit_rc: int | None = None

        async def watch_cancel() -> None:
            await cancel_event.wait()
            try:
                async with httpx.AsyncClient(timeout=5.0) as c:
                    await c.post(f"{self.runner_url}/cancel", headers=self._headers())
            except Exception:
                pass

        cancel_task = asyncio.create_task(watch_cancel())
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(330.0, connect=10.0)) as client:
                async with client.stream(
                    "POST",
                    f"{self.runner_url}/run",
                    headers=self._headers(),
                    json={
                        "prompt": prompt,
                        "conversation_id": conversation_id,
                        "model": model,
                        "mode": mode,
                        "timeout_seconds": 300,
                        "workdir": workdir,
                    },
                ) as resp:
                    if resp.status_code != 200:
                        text = (await resp.aread()).decode("utf-8", errors="replace")
                        raise RuntimeError(f"Runner error {resp.status_code}: {text}")

                    async for line in resp.aiter_lines():
                        evt = parse_stream_line(line)
                        if not evt:
                            continue
                        if evt.get("event") == "process_exit":
                            exit_rc = evt.get("returncode")
                            continue
                        if evt.get("event") == "result":
                            last_result = evt.get("result")
                        await on_event(evt)
        finally:
            cancel_task.cancel()

        return evaluate_turn_result(last_result, exit_rc)
