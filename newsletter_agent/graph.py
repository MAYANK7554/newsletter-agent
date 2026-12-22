"""The LangGraph workflow: plan, research, select, write, review, send.

Two loops make it agentic. The model keeps calling research tools until it is satisfied, and
the draft keeps going back to the writer until it passes review. Both have limits.
"""

from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from . import schemas
from .config import Settings
from .llm import LLM
from .nodes import Nodes
from .state import AgentState
from .tools.research import build_research_tools
from .tools.sources import NewsSources

# Our own types that may be restored from a paused run.
CHECKPOINT_TYPES = [
    schemas.Article,
    schemas.Check,
    schemas.Critique,
    schemas.Delivery,
    schemas.Draft,
    schemas.DraftStory,
    schemas.NewsletterPlan,
    schemas.Review,
]


def build_graph(llm: LLM, sources: NewsSources, settings: Settings) -> CompiledStateGraph:
    tools = build_research_tools(sources)
    nodes = Nodes(llm, sources, tools, settings)

    def after_plan(state: AgentState) -> Literal["research", "__end__"]:
        return END if state.get("status") == "cancelled" else "research"

    def after_research(state: AgentState) -> Literal["use_tools", "select"]:
        wants_tools = bool(state["messages"][-1].tool_calls)
        within_budget = state["research_turns"] < settings.max_research_turns
        return "use_tools" if wants_tools and within_budget else "select"

    def after_select(state: AgentState) -> Literal["summarize", "widen_search", "give_up"]:
        if len(state["selected"]) >= settings.min_stories:
            return "summarize"
        if state.get("widenings", 0) < settings.max_search_widenings:
            return "widen_search"
        return "give_up"

    def after_review(state: AgentState) -> Literal["write", "approve_draft"]:
        if state["reviews"][-1].passed or state["revisions"] >= settings.max_revisions:
            return "approve_draft"
        return "write"

    def after_approval(state: AgentState) -> Literal["write", "publish", "__end__"]:
        if state.get("status") == "cancelled":
            return END
        return "write" if state.get("human_feedback") else "publish"

    graph = StateGraph(AgentState)
    graph.add_node("plan", nodes.plan)
    graph.add_node("approve_plan", nodes.approve_plan)
    graph.add_node("research", nodes.research)
    graph.add_node("use_tools", ToolNode(tools))
    graph.add_node("select", nodes.select)
    graph.add_node("widen_search", nodes.widen_search)
    graph.add_node("give_up", nodes.give_up)
    graph.add_node("summarize", nodes.summarize)
    graph.add_node("write", nodes.write)
    graph.add_node("review", nodes.review)
    graph.add_node("approve_draft", nodes.approve_draft)
    graph.add_node("publish", nodes.publish)

    graph.add_edge(START, "plan")
    graph.add_edge("plan", "approve_plan")
    graph.add_conditional_edges("approve_plan", after_plan)
    graph.add_conditional_edges("research", after_research)
    graph.add_edge("use_tools", "research")
    graph.add_conditional_edges("select", after_select)
    graph.add_edge("widen_search", "research")
    graph.add_edge("give_up", END)
    graph.add_edge("summarize", "write")
    graph.add_edge("write", "review")
    graph.add_conditional_edges("review", after_review)
    graph.add_conditional_edges("approve_draft", after_approval)
    graph.add_edge("publish", END)

    serializer = JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
    return graph.compile(checkpointer=InMemorySaver(serde=serializer))
