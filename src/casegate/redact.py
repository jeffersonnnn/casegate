"""Keep live keys out of everything casegate saves or sends to the judge (ADR 0009).

GitHub masks secrets in job logs, but not in artifacts or PR comments, and casegate writes
both from text it does not control: agent output and exception messages. So secret values
are looked up in the environment and replaced before anything is cached, scored or saved.
"""

from __future__ import annotations

import os
import re
from typing import Any

from casegate.models import JudgeConfig, Output, Suite

DEFAULT_KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
# Shorter values ("dev", "true") are not keys, and replacing them would damage real answers.
MIN_LENGTH = 8
# A message can be cut to a fixed length before it gets here, so the start of a key counts when
# the text ends inside it. 20 is longer than the public part of most keys, e.g. "sk-ant-api03-".
MIN_PREFIX = 20

_SECRET_ENV = re.compile(
    r"(?:^|_)(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)$", re.IGNORECASE
)
_SECRET_HEADER = re.compile(r"auth|key|token|secret|cookie", re.IGNORECASE)
_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def judge_key_env(cfg: JudgeConfig) -> str:
    return cfg.api_key_env or DEFAULT_KEY_ENV[cfg.provider]


class Redactor:
    """Replaces each known secret value with `[redacted:NAME]` and records the names it hit."""

    def __init__(self, secrets: dict[str, str]) -> None:
        # A stray line break is stripped: HTTP libraries escape it when they quote the header.
        cleaned = {name: value.strip() for name, value in secrets.items()}
        kept = [(name, v) for name, v in cleaned.items() if len(v) >= MIN_LENGTH]
        # Longest first, so a key that contains another key is replaced whole.
        self._secrets = sorted(kept, key=lambda item: (-len(item[1]), item[0]))
        self.found: set[str] = set()

    @classmethod
    def from_env(cls, suite: Suite) -> Redactor:
        """Every variable that is named like a secret, or that the suite file uses as one."""
        names = {name for name in os.environ if _SECRET_ENV.search(name)}
        names.add(judge_key_env(suite.judge))
        for header, value in suite.target.headers.items():
            if _SECRET_HEADER.search(header):
                names.update(_ENV_REF.findall(value))
        return cls({name: os.environ[name] for name in names if name in os.environ})

    def text(self, s: str) -> str:
        for name, secret in self._secrets:
            mark = f"[redacted:{name}]"
            if secret in s:
                s = s.replace(secret, mark)
                self.found.add(name)
            start = s.rfind(secret[:MIN_PREFIX])
            tail = s[start:].rstrip(")") if start != -1 else ""
            # Only at the end: every HS256 JWT starts with the same 20 characters.
            if len(tail) >= MIN_PREFIX and secret.startswith(tail):
                s = s[:start] + mark + s[start + len(tail) :]
                self.found.add(name)
        return s

    def value(self, v: Any) -> Any:
        """The same for JSON-like data: strings, dict keys and values, and list items."""
        if isinstance(v, str):
            return self.text(v)
        if isinstance(v, dict):
            return {self.value(k): self.value(item) for k, item in v.items()}
        if isinstance(v, list):
            return [self.value(item) for item in v]
        return v

    def output(self, output: Output) -> Output:
        # The JSON form is what the cache and the run file hold, so that is what is searched.
        clean = self.value(output.model_dump(mode="json"))
        return Output.model_validate(clean) if self.found else output
