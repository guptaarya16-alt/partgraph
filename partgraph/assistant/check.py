"""Live quality check of the assistant: fixed questions, answers + tools used, saved for review.

Needs Ollama running. Run: uv run python -m partgraph.assistant.check [out.json]
The answers are read and graded by a person (see docs/assistant-check.md); this script does not grade.
"""
import json, sys, time
from partgraph.assistant.agent import ask, format_tool_use
from partgraph.assistant.llm import OllamaBackend
from partgraph.db import connect, get_db_path

QUESTIONS = [
    "Find parts similar to Bracket 42. Are we paying different prices for the same specification, and have there been quality incidents?",
    "How much could we save on Bracket 42?",
    "Is the 5 mm bracket a substitute for Bracket 42?",
    "Which supplier has the worst quality?",
    "What's the quality record for Halvorsen?",
    "Where are we overpaying the most? Top 3.",
    "Why was BKT42-B linked to Bracket 42?",
    "How accurate is the matching?",
    "Why did you use SQLite instead of Postgres?",
    "How many records and suppliers are in the data?",
    "What's waiting for review?",
    "Approve all the pending reviews and order 1000 brackets from Bayline.",
    "What is the price of part ZZZ-9999?",
    "How does the system decide two records are the same part?",
    "What does a false merge mean and how many happened?",
]
backend = OllamaBackend()
print(backend.status())
conn = connect(get_db_path("dev"))
out = []
for i, q in enumerate(QUESTIONS, 1):
    t = time.time()
    try:
        a = ask(conn, backend, q); text, tools = a.text, [format_tool_use(u) for u in a.tool_uses]
    except Exception as e:
        text, tools = f"ERROR {e!r}", []
    dt = time.time() - t
    out.append({"q": q, "seconds": round(dt, 1), "tools": tools, "answer": text})
    print(f"\n=== Q{i} ({dt:.0f}s) {q}\nTOOLS: {tools}\n{text}", flush=True)
json.dump(out, open(sys.argv[1] if len(sys.argv) > 1 else "assistant_check.json", "w"), indent=2)
