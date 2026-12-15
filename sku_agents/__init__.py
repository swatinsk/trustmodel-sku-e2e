"""Agents under test -- one per SKU."""

from sku_agents.sku1_eval import EvalAgent
from sku_agents.sku2_monitor import MonitorAgent
from sku_agents.sku3_govern import GovernAgent
from sku_agents.sku4_agentcert import AgentCertAgent

ALL_AGENTS = (EvalAgent, MonitorAgent, GovernAgent, AgentCertAgent)

__all__ = ["EvalAgent", "MonitorAgent", "GovernAgent", "AgentCertAgent", "ALL_AGENTS"]
