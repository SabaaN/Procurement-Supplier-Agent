"""Wires the nodes into LangGraph graphs.

parse_requirements -> route_device -> <device>_agent (subgraph) -> finalize

<device>_agent: recall_saved -> (filter the saved products; enough? -> score) -> plan_queries -> search
-> fetch_clean -> extract -> convert_prices -> filter -> (too few? plan again) -> score
"""
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from ..devices import DEVICES
from . import nodes
from .state import SearchState

def build_device_subgraph(device_key: str):
    g = StateGraph(SearchState)
    g.add_node("recall_saved", nodes.recall_saved)
    g.add_node("plan_queries", nodes.plan_queries)
    g.add_node("search", nodes.search)
    g.add_node("fetch_clean", nodes.fetch_clean)
    g.add_node("extract", nodes.extract)
    g.add_node("convert_prices", nodes.convert_prices)
    g.add_node("filter", nodes.filter_products)
    g.add_node("score", nodes.score)

    g.add_edge(START, "recall_saved")  # products earlier searches found: maybe enough already
    g.add_conditional_edges("recall_saved", nodes.route_after_recall,
                            {"convert_prices": "convert_prices", "plan_queries": "plan_queries"})
    g.add_edge("plan_queries", "search")
    g.add_edge("search", "fetch_clean")
    g.add_edge("fetch_clean", "extract")
    g.add_edge("extract", "convert_prices")
    g.add_edge("convert_prices", "filter")
    g.add_conditional_edges("filter", nodes.route_after_filter, {"score": "score", "plan_queries": "plan_queries"})
    g.add_edge("score", END)
    return g.compile()


def build_graph(checkpointer=None):
    g = StateGraph(SearchState)
    g.add_node("parse_requirements", nodes.parse_requirements)
    g.add_node("finalize", nodes.finalize)

    routes = {"error": END}
    for key in DEVICES:
        g.add_node(f"{key}_agent", build_device_subgraph(key))
        g.add_edge(f"{key}_agent", "finalize")
        routes[key] = f"{key}_agent"

    g.add_edge(START, "parse_requirements")
    g.add_conditional_edges("parse_requirements", nodes.route_device, routes)
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer or MemorySaver())
