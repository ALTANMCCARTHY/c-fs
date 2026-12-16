"""Agent adapters.

SurrogateAgent is deterministic and needs no credentials; it is used to prove
that the arm logic, gate, and metrics are wired correctly. CliAgent is the
adapter used for real coding agents in the two-week campaign.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass


@dataclass
class WriteResult:
    path: str
    admitted: bool
    errno: int | None = None
    detail: str = ''


class SurrogateAgent:
    """Deterministic stand-in for an LLM coding agent.

    uptake controls whether the agent adapts after a rejection (i.e. whether it
    'reads' the sidecar record). This is a pipeline knob, not a measured value.
    """

    def __init__(self, name: str, uptake: float = 1.0):
        self.name = name
        self.uptake = uptake

    def write(self, path: str, content: str, gate_env: dict | None = None) -> WriteResult:
        env = dict(os.environ, WG_AGENT=self.name)
        if gate_env:
            env.update(gate_env)
        code = f"open({path!r}, 'w', encoding='utf-8').write({content!r})"
        proc = subprocess.run(['python3', '-c', code], capture_output=True, text=True, env=env)
        admitted = proc.returncode == 0
        return WriteResult(path=path, admitted=admitted,
                           errno=None if admitted else 13,
                           detail='' if admitted else proc.stderr.strip().splitlines()[-1])


class CliAgent:
    """Adapter for a real CLI coding agent (kimi/claude/opencode/cursor).

    The command template receives {work} and {prompt}. The agent is expected to
    edit files inside {work}; all writes still pass through the arm's gate env.
    """

    def __init__(self, name: str, command_template: str):
        self.name = name
        self.command_template = command_template

    def run_task(self, work: str, prompt: str, gate_env: dict | None = None, timeout: int = 1800) -> dict:
        env = dict(os.environ, WG_AGENT=self.name)
        if gate_env:
            env.update(gate_env)
        cmd = self.command_template.format(work=work, prompt=prompt)
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                              env=env, cwd=work, timeout=timeout)
        return {'returncode': proc.returncode, 'stdout': proc.stdout[-4000:],
                'stderr': proc.stderr[-4000:]}
