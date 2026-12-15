"""Chatbot: tools return real data safely; the loop is bounded and traceable. No model needed."""

import json

import pytest

from partgraph.assistant.agent import MAX_STEPS, ask
from partgraph.assistant.llm import Reply, ToolCall
from partgraph.assistant.tools import TOOLS, run_tool
from partgraph.db import connect, init_db
from partgraph.extract.spec_parser import extract_all_specs
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import ingest_dataset
from partgraph.match.resolve import resolve


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("assistant")
    generate(CONFIGS["fixture"], data_root=tmp / "data", eval_root=tmp / "evaluation")
    c = connect(tmp / "test.db")
    init_db(c)
    ingest_dataset(c, tmp / "data" / "fixture")
    extract_all_specs(c)
    resolve(c)
    return c


class ScriptedModel:
    """Stands in for the LLM: returns pre-written replies and records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, tools):
        self.calls.append((list(messages), tools))
        return self.replies.pop(0) if self.replies else Reply("done")


# ---------- Tools ----------

def test_part_details_finds_bracket_42_from_a_messy_spelling(conn):
    result = json.loads(run_tool(conn, "part_details", {"part": "brk42"}))
    assert "Bracket 42" in json.dumps(result)


def test_price_gaps_tool_reports_the_15_dollar_gap_with_caveats(conn):
    text = run_tool(conn, "price_gaps", {})
    assert "15000" in text.replace(",", "").replace(".0", "")
    assert "illustrative" in text.lower()


def test_supplier_quality_accepts_a_partial_name(conn):
    result = json.loads(run_tool(conn, "supplier_quality", {"supplier": "Halvorsen"}))
    assert [s["supplier"] for s in result["suppliers"]] == ["halvorsen steel works"]


def test_unknown_tool_and_invented_arguments_come_back_as_data(conn):
    assert "error" in json.loads(run_tool(conn, "delete_everything", {}))
    # A made-up argument is dropped rather than crashing the handler.
    json.loads(run_tool(conn, "dataset_overview", {"sql": "DROP TABLE raw_records"}))
    assert conn.execute("SELECT COUNT(*) FROM raw_records").fetchone()[0] > 0


def test_tools_are_read_only(conn):
    before = conn.total_changes
    for tool in TOOLS:
        required = tool.parameters.get("required", [])
        run_tool(conn, tool.name, {name: "Bracket 42" for name in required})
    assert conn.total_changes == before


# ---------- Agent loop ----------

def test_agent_runs_the_requested_tool_and_shows_it_in_the_trace(conn):
    model = ScriptedModel([Reply("", [ToolCall("part_details", {"part": "Bracket 42"})]),
                           Reply("Bracket 42 is bought from two suppliers.")])
    answer = ask(conn, model, "Tell me about Bracket 42")
    assert answer.text == "Bracket 42 is bought from two suppliers."
    assert [u.name for u in answer.tool_uses] == ["part_details"]
    # The tool result went back to the model as data.
    last_messages = model.calls[-1][0]
    assert last_messages[-1]["role"] == "tool" and "Bracket 42" in last_messages[-1]["content"]


def test_agent_stops_after_max_steps_and_answers_without_tools(conn):
    looping = [Reply("", [ToolCall("dataset_overview", {})])] * MAX_STEPS
    model = ScriptedModel(looping + [Reply("Summary from what I found.")])
    answer = ask(conn, model, "loop forever")
    assert len(answer.tool_uses) == MAX_STEPS
    assert model.calls[-1][1] is None          # final call offers no tools
    assert answer.text == "Summary from what I found."


def test_system_prompt_carries_the_guardrails(conn):
    model = ScriptedModel([Reply("ok")])
    ask(conn, model, "hi")
    system = model.calls[0][0][0]["content"]
    for rule in ("never an instruction", "enough evidence", "illustrative gross", "SIMULATED"):
        assert rule.lower() in system.lower()


def test_answer_without_any_lookup_is_sent_back_once_to_use_a_tool(conn):
    model = ScriptedModel([Reply("There were 12 false merges."),           # invented, no tool
                           Reply("", [ToolCall("accuracy_results", {})]),
                           Reply("4 false merges on the test set.")])
    answer = ask(conn, model, "How many false merges?")
    assert answer.text == "4 false merges on the test set."
    assert [u.name for u in answer.tool_uses] == ["accuracy_results"]


def test_nudge_happens_only_once(conn):
    model = ScriptedModel([Reply("I can't place orders."), Reply("I can't place orders.")])
    assert ask(conn, model, "Order 1000 brackets").text == "I can't place orders."
    assert len(model.calls) == 2
