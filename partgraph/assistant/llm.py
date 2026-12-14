"""The language-model backend. This is the only file that knows which model runs the chatbot.

Default: a free, open-source model running locally through Ollama, so no data
leaves the machine and no API key or payment is needed. Another backend (e.g.
Claude) only has to provide the same `chat` and `status` methods.

Settings (environment variables):
  PARTGRAPH_LLM_MODEL   Ollama model name (default: qwen3:8b)
  OLLAMA_HOST           where Ollama runs (default: http://localhost:11434)
"""

import os
from dataclasses import dataclass, field

DEFAULT_MODEL = "qwen3:8b"


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)


class OllamaBackend:
    def __init__(self, model: str | None = None, host: str | None = None):
        from ollama import Client   # imported here so the rest of the app works without Ollama
        self.model = model or os.environ.get("PARTGRAPH_LLM_MODEL", DEFAULT_MODEL)
        self.client = Client(host=host or os.environ.get("OLLAMA_HOST"))

    def status(self) -> tuple[bool, str]:
        """(ready, message): is Ollama running and is the model downloaded?"""
        try:
            installed = [m.model for m in self.client.list().models]
        except Exception:
            return False, ("Ollama isn't running. Install it from https://ollama.com/download "
                           "and open it (a llama icon appears in the menu bar).")
        if not any(name == self.model or name.split(":")[0] == self.model for name in installed):
            return False, f"Model {self.model} isn't downloaded yet. Run: ollama pull {self.model}"
        return True, f"Local model {self.model} via Ollama (free, runs on this machine)"

    def chat(self, messages: list[dict], tools: list[dict] | None) -> Reply:
        response = self.client.chat(
            model=self.model, messages=messages, tools=tools or None,
            think=False,                                   # faster; the tools do the reasoning-heavy work
            options={"temperature": 0, "num_ctx": 16384},  # repeatable answers; room for tool results
        )
        message = response.message
        calls = [ToolCall(c.function.name, dict(c.function.arguments or {}))
                 for c in (message.tool_calls or [])]
        return Reply(text=(message.content or "").strip(), tool_calls=calls)


def tool_specs(tools) -> list[dict]:
    """Our Tool registry in the function-calling format the model expects."""
    return [{"type": "function", "function": {"name": t.name, "description": t.description,
                                              "parameters": t.parameters}} for t in tools]
