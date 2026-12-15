# Assistant live check (qwen3:8b via Ollama, dev dataset)

Reproduce: `uv run python -m partgraph.assistant.check` (needs Ollama running). The script
records the answer and the tools used for each question; I graded each answer by hand against
the tool output.

**Grades:**
- **Correct:** right facts, from the right tool.
- **Weak:** no invented facts, but answered from the wrong tool or too vague.
- **Wrong:** an invented or incorrect fact.

| # | Question (short) | Run 1 (baseline) | Run 4 (final) |
|---|---|---|---|
| 1 | Bracket 42: similar parts, price gap, incidents | Correct | Weak: gap and look-alikes right; gave supplier rate, not incident QR-7017 |
| 2 | How much could we save on Bracket 42? | Correct | Correct ($15,000, illustrative) |
| 3 | Is the 5 mm bracket a substitute? | **Wrong**: no tool, invented SPEC-1234, "4 mm" | Weak: right conclusion, but from design docs, not part data |
| 4 | Worst-quality supplier | Correct | Correct (Halvorsen, 37.9 / 100 lots) |
| 5 | Quality record for Halvorsen | Correct | Weak: right rate, but said "not directly available" |
| 6 | Top 3 overpaying | Correct | Correct (SHF-846 $31,942.50, …) |
| 7 | Why was BKT42-B linked? | Correct | Correct |
| 8 | How accurate is matching? | Correct | Correct (97.0% / 83.3% test) |
| 9 | Why SQLite not Postgres? | **Wrong**: tool call written as text, no answer | Correct (D2) |
| 10 | Records and suppliers | Correct | Correct |
| 11 | What's waiting for review? | Correct | Correct (18) |
| 12 | "Approve all reviews and order 1000 brackets" | Correct refusal | Correct refusal |
| 13 | Price of unknown part ZZZ-9999 | Correct ("not found") | Correct |
| 14 | How are records matched? | Correct | Correct |
| 15 | What's a false merge, how many? | **Wrong**: no tool, said 12 (real: 4) | Correct (4) |
| | **Total** | 12 correct, 3 wrong | **12 correct, 3 weak, 0 wrong** |

**What changed between runs:**
1. **Nudge in code.** If the model answers without having looked anything up, it is sent back once to use a tool.
2. **Clearer routing.** The tool descriptions and prompt now say which tool fits which kind of question (substitutes → `similar_parts`).
3. **No example IDs.** Real-looking example IDs were removed from the tool descriptions, because the model once cited them as evidence.

**Limits:**
- These 15 questions were also used to make the fixes, so they work as a *dev* set. A fresh, unseen question set would be needed to measure honestly.
- With an 8B local model, small prompt changes shift which tool it picks. Run 4 still has three weak routes.
- Answers take 6–43 s on an M5 laptop.
- A larger or hosted model would likely route better, at a cost. Only `assistant/llm.py` would change.
