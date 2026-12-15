"""PartGraph dashboard.

Run:  uv run streamlit run app.py

The page only calls the business functions (partgraph/business/functions.py) and,
for review decisions, match.resolve.record_decision + resolve. It holds no business
logic of its own, so nothing shown here can disagree with the tested code.
"""

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from partgraph.business.functions import (
    decision_history,
    find_similar_parts,
    get_part_360,
    pending_reviews,
    price_gaps,
    search_parts,
    supplier_quality_summary,
)
from partgraph.assistant.agent import ask, format_tool_use, history_turn
from partgraph.assistant.llm import OllamaBackend
from partgraph.db import connect, get_db_path
from partgraph.match.resolve import record_decision, resolve

METRICS_FILE = Path("evaluation/results/metrics.json")

st.set_page_config(page_title="PartGraph", layout="wide")


# ---------- Data access ----------

def db():
    return connect(get_db_path(st.session_state.get("dataset", "dev")))


@st.cache_data
def evaluation_metrics(mtime: float) -> dict | None:
    """Measured results from `python -m partgraph.evaluate` (cached until the file changes)."""
    return json.loads(METRICS_FILE.read_text()) if METRICS_FILE.exists() else None


def similar_pair_counts(conn) -> tuple[int, int]:
    """(similar-not-interchangeable pairs, possible-duplicate pairs), each pair counted once."""
    similar, duplicates = set(), set()
    for (pid,) in conn.execute("SELECT part_id FROM canonical_parts"):
        for s in find_similar_parts(conn, pid):
            pair = tuple(sorted((pid, s.part_id)))
            (similar if s.conflicts else duplicates).add(pair)
    return len(similar), len(duplicates)


def money(x: float) -> str:
    return f"${x:,.0f}"


# ---------- Sidebar ----------

with st.sidebar:
    st.header("PartGraph")
    st.selectbox("Dataset", ["dev", "fixture"], key="dataset",
                 help="dev: ~300 records incl. the Bracket 42 story. fixture: the small starter set.")
    st.caption("Independent proof of concept on **simulated data** for a fictional manufacturer "
               "(Acme Machinery). Not a real company's data.")

if not get_db_path(st.session_state["dataset"]).exists():
    st.error(f"No database yet. Run: `uv run python -m partgraph.pipeline {st.session_state['dataset']}`")
    st.stop()

conn = db()

# ---------- Header and top metrics ----------

st.title("PartGraph")
st.markdown("Linking engineering specs, purchase orders and quality reports that describe the same "
            "part, so buyers can see **price gaps** and **quality risks** with the evidence behind them.")
st.info("All figures come from **simulated data**. Opportunity figures are illustrative gross amounts, "
        "not realized savings.", icon="ℹ️")

gaps = price_gaps(conn)
reviews = pending_reviews(conn)
similar_count, duplicate_count = similar_pair_counts(conn)
metrics = evaluation_metrics(METRICS_FILE.stat().st_mtime if METRICS_FILE.exists() else 0)
hybrid_test = metrics["test"]["methods"][-1] if metrics else None

c1, c2, c3, c4 = st.columns(4)
c1.metric("Price-gap opportunities", f"{len(gaps)} parts",
          f"{money(sum(g.illustrative_gross_opportunity for g in gaps))} illustrative gross",
          delta_color="off")
c2.metric("Similar-part candidates", f"{similar_count} pairs",
          f"+ {duplicate_count} possible duplicates (unconfirmed)", delta_color="off")
c3.metric("Auto-link precision (measured)",
          f"{hybrid_test['precision']:.1%}" if hybrid_test else "not measured",
          f"recall {hybrid_test['recall']:.1%} on held-out test set" if hybrid_test
          else "run python -m partgraph.evaluate", delta_color="off")
c4.metric("Pending reviews", len(reviews), "matches waiting for a person", delta_color="off")

tab_opps, tab_part, tab_review, tab_eval, tab_chat = st.tabs(
    ["💰 Opportunities", "🔩 Part 360", "✅ Review queue", "📏 How accurate is it?", "💬 Ask PartGraph"])

# ---------- Opportunities ----------

with tab_opps:
    st.subheader("Same part, different prices")
    st.caption("Only purchases linked to the same canonical part are compared. Similar parts are "
               "never price-compared. Gaps under 5% are ignored as normal price noise.")
    rows = [{"Part": g.part_name, "PO": line["po_number"], "Supplier": line["supplier"],
             "Price paid": line["unit_price"],
             "Comparable price": g.lowest_price, "Comparable from": g.lowest_supplier,
             "Qty": line["qty"], "Gap / unit": line["gap_per_unit"],
             "Illustrative gross": line["gross"]}
            for g in gaps for line in g.lines]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True,
                     column_config={c: st.column_config.NumberColumn(format="$%.2f") for c in
                                    ("Price paid", "Comparable price", "Gap / unit", "Illustrative gross")})
    else:
        st.write("No price gaps found.")
    with st.expander("Assumptions behind these numbers"):
        for caveat in (gaps[0].caveats if gaps else []):
            st.markdown(f"- {caveat}")

    st.subheader("Supplier quality")
    st.caption("Rate = incidents confirmed by lot number ÷ lots received from that supplier. "
               "Reports that only name a supplier are shown separately; reports with no supplier "
               "are not counted against anyone. A report shows a problem was found, not who caused it.")
    quality = supplier_quality_summary(conn)
    st.dataframe(pd.DataFrame([{
        "Supplier": s.supplier, "Lots received": s.lots_received,
        "Incidents (lot-confirmed)": s.incidents_confirmed_by_lot,
        "Incidents per 100 lots": s.incidents_per_100_lots,
        "Named only (not in rate)": s.incidents_named_only,
        "Severity": ", ".join(f"{k}: {v}" for k, v in sorted(s.by_severity.items())),
    } for s in quality]), hide_index=True, use_container_width=True)

# ---------- Part 360 ----------

with tab_part:
    query = st.text_input("Search any spelling of a part number or name", value="Bracket 42",
                          help="Try: brk42, BKT42-B, Bracket 42 Rev B, housing")
    found = search_parts(conn, query) if query else []
    if not found:
        st.warning("No matching part.")
    else:
        choice = st.selectbox("Part", found, format_func=lambda p: f"{p.name}  ({p.part_key})")
        part = get_part_360(conn, choice.part_id)
        s = part.summary
        st.subheader(f"{s.name}")
        st.write(f"**Key** {s.part_key} · **Rev** {s.revision or '?'} · **Category** {s.category} · "
                 f"**Material** {s.material or 'unknown'}")
        st.write("**Spec:** " + (", ".join(f"{k.removesuffix('_mm').replace('_', ' ')} {v:g}"
                                           + ("" if k == "hole_count" else " mm")
                                           for k, v in part.spec.items()) or "no dimensions known"))
        if part.pending_reviews:
            st.warning(f"{part.pending_reviews} record(s) for this part are waiting in the review "
                       "queue and are not included below.")

        left, right = st.columns(2)
        with left:
            st.markdown("#### Purchases")
            if part.purchases:
                st.dataframe(pd.DataFrame([{"PO": p.po_number, "Written as": p.as_written,
                                            "Supplier": p.supplier, "Unit price": p.unit_price,
                                            "Qty": p.qty, "Lot": p.lot} for p in part.purchases]),
                             hide_index=True, use_container_width=True,
                             column_config={"Unit price": st.column_config.NumberColumn(format="$%.2f")})
            else:
                st.write("No purchases linked.")
            if part.price_gap:
                g = part.price_gap
                st.success(f"**Observed price gap.** Lowest price {money(g.lowest_price)} from "
                           f"{g.lowest_supplier} ({g.lowest_po}). Illustrative gross opportunity: "
                           f"**{money(g.illustrative_gross_opportunity)}**. Before freight, tooling, "
                           f"minimum orders, lead time and qualification costs.")
        with right:
            st.markdown("#### Quality incidents")
            if not part.incidents:
                st.write("No incidents linked.")
            for i in part.incidents:
                icon = {"lot": "🔴", "named": "🟠", "none": "⚪"}[i.attribution]
                st.markdown(f"{icon} **{i.report_id}** ({i.severity}): {i.defect}  \n"
                            f"Written as `{i.as_written}` · Supplier: **{i.supplier or 'unknown'}** "
                            f"· {i.attribution_detail}")

        st.markdown("#### Similar parts")
        if not part.similar:
            st.write("None found.")
        for sim in part.similar:
            if sim.conflicts:
                st.error(f"**{sim.name}**: SIMILAR, NOT INTERCHANGEABLE. Conflicts: "
                         f"{'; '.join(sim.conflicts)}. Agrees on: {', '.join(sim.agrees_on)}.")
            else:
                st.warning(f"**{sim.name}**: possible duplicate (unconfirmed). Agrees on: "
                           f"{', '.join(sim.agrees_on)}. Needs an engineer's check.")

        st.markdown("#### Source records and why they were linked")
        st.dataframe(pd.DataFrame([{
            "Source": r.source_type, "Record": r.source_ref, "Written as": r.as_written,
            "Score": r.score, "Decided by": r.decided_by, "Why": r.reason,
            "Reviewer note": r.reviewer_note, "File": r.source_file, "Loaded": r.loaded_at,
            "Fingerprint": r.content_hash} for r in part.sources]),
            hide_index=True, use_container_width=True)
        st.caption(" ".join(part.caveats))

# ---------- Review queue ----------

with tab_review:
    st.subheader("Matches that need a person")
    st.caption("Sent here when the evidence is in the middle, two candidates are nearly tied, or "
               "part numbers differ but everything else agrees. Your decision is saved and "
               "respected every time matching re-runs.")
    if not reviews:
        st.success("Nothing to review.")
    for item in reviews:
        with st.expander(f"{item.source_type.upper()} {item.source_ref}: `{item.as_written}` "
                         f"→ {item.candidate_name}?  (score {item.score:.2f})"):
            st.write(f"**Record says:** {item.details or '(no description)'}")
            st.write(f"**Why it's here:** {item.reason}")
            for cand in item.candidates[:2]:
                st.markdown(f"**Candidate {cand['part']}**, score {cand['score']:.2f}  \n"
                            f"✅ {'; '.join(cand['supporting']) or 'none'}  \n"
                            f"❌ {'; '.join(cand['conflicting']) or 'none'}")
            with st.form(f"review-{item.raw_id}"):
                note = st.text_input("Note (who confirmed it, and how)", key=f"note-{item.raw_id}")
                accept, reject = st.columns(2)
                accepted = accept.form_submit_button(f"Accept: same part as {item.candidate_name}")
                rejected = reject.form_submit_button("Reject: not the same part")
            if accepted or rejected:
                record_decision(conn, item.raw_id, item.candidate_part_id,
                                "accepted" if accepted else "rejected", note)
                resolve(conn)
                st.rerun()

    history = decision_history(conn)
    if history:
        st.markdown("#### Decision history")
        st.dataframe(pd.DataFrame([{"Record": d.source_ref, "Written as": d.as_written,
                                    "Part": d.part_name, "Decision": d.decision, "Note": d.note,
                                    "When": d.decided_at} for d in history]),
                     hide_index=True, use_container_width=True)

# ---------- Evaluation ----------

with tab_eval:
    st.subheader("Measured on a held-out synthetic test set")
    st.caption("Settings were chosen on a separate dev set; the test set has different parts and "
               "was only measured. Synthetic results show behavior under simulated mess, not "
               "real-world accuracy. Reproduce with `uv run python -m partgraph.evaluate`.")
    if not metrics:
        st.warning("No results yet. Run `uv run python -m partgraph.evaluate`.")
    else:
        st.dataframe(pd.DataFrame([{
            "Method": m["method"], "Precision": m["precision"], "Recall": m["recall"],
            "Auto-links": m["auto_links"], "False merges": m["false_merges"],
            "…on look-alike traps": m["false_merges_on_traps"], "Review queue": m["review"],
        } for m in metrics["test"]["methods"]]), hide_index=True, use_container_width=True,
            column_config={c: st.column_config.NumberColumn(format="percent")
                           for c in ("Precision", "Recall")})
        st.markdown("**Why precision first:** a wrong merge compares prices of different parts and "
                    "leads to a wrong buying decision; a missed link only means a missed opportunity, "
                    "and the review queue catches the uncertain middle.")
        st.markdown("#### Threshold trade-off (test set)")
        st.dataframe(pd.DataFrame(metrics["test"]["sweep"]), hide_index=True, use_container_width=True)
        st.markdown("Full write-up: `evaluation/results/report.md` and `docs/failure-analysis.md`.")


# ---------- Ask PartGraph (chatbot) ----------

@st.cache_resource
def llm_backend(host: str | None = os.environ.get("OLLAMA_HOST")):
    return OllamaBackend(host=host)


with tab_chat:
    st.subheader("Ask about the parts, the data, or how PartGraph works")
    st.caption("A local open-source model (free, nothing leaves this machine) answers by calling the "
               "same read-only functions this dashboard uses. It can't change data, approve matches "
               "or buy anything. Expand \"Sources used\" under an answer to see exactly what it looked up.")
    try:
        ready, status = llm_backend(os.environ.get("OLLAMA_HOST")).status()
    except Exception as exc:      # e.g. the ollama package is missing
        ready, status = False, f"Chat unavailable: {exc}"
    (st.caption if ready else st.warning)(status)

    chat_key = f"chat_{st.session_state['dataset']}"      # separate conversation per dataset
    chat = st.session_state.setdefault(chat_key, [])      # [(question, Answer)]
    for question, answer in chat:
        st.chat_message("user").write(question)
        with st.chat_message("assistant"):
            st.markdown(answer.text)
            if answer.tool_uses:
                with st.expander(f"Sources used ({len(answer.tool_uses)})"):
                    for use in answer.tool_uses:
                        st.code(format_tool_use(use), language=None)

    question = st.chat_input("e.g. Are we paying different prices for Bracket 42?", disabled=not ready)
    if question:
        history = [turn for q, a in chat[-3:] for turn in history_turn(q, a)]
        with st.spinner("Looking it up…"):
            try:
                answer = ask(conn, llm_backend(os.environ.get("OLLAMA_HOST")), question, history)
            except Exception as exc:
                st.error(f"The model call failed: {exc}")
                st.stop()
        chat.append((question, answer))
        st.rerun()
