"""Capability graph: a queryable in-memory view over a validated RegistryBundle."""
from __future__ import annotations
from dataclasses import dataclass, field
from .registry import RegistryBundle


@dataclass
class CapabilityGraph:
    bundle: RegistryBundle
    agent_skills: dict[str, list[str]] = field(default_factory=dict)
    agent_tools: dict[str, list[str]] = field(default_factory=dict)
    agent_policies: dict[str, list[str]] = field(default_factory=dict)
    skill_agents: dict[str, list[str]] = field(default_factory=dict)
    tool_agents: dict[str, list[str]] = field(default_factory=dict)
    workflow_agents: dict[str, list[str]] = field(default_factory=dict)

    def agent_ids(self) -> list[str]:
        return sorted(self.bundle.agents)

    def skill_ids(self) -> list[str]:
        return sorted(self.bundle.skills)

    def tool_ids(self) -> list[str]:
        return sorted(self.bundle.tools)

    def workflow_ids(self) -> list[str]:
        return sorted(self.bundle.workflows)

    def policy_ids(self) -> list[str]:
        return sorted(self.bundle.policies)

    def command_ids(self) -> list[str]:
        return sorted(self.bundle.commands)

    def agents_by_skill(self, skill_id: str) -> list[str]:
        return sorted(self.skill_agents.get(skill_id, []))

    def agents_by_tool(self, tool_id: str) -> list[str]:
        return sorted(self.tool_agents.get(tool_id, []))

    def inspect_agent(self, agent_id: str) -> dict:
        resource = self.bundle.agents.get(agent_id)
        if resource is None:
            raise KeyError(f"Unknown agent '{agent_id}'")
        return {
            "id": agent_id,
            "data": resource.data,
            "readme_preview": resource.readme_text.strip().splitlines()[:1],
        }

    def inspect_skill(self, skill_id: str) -> dict:
        resource = self.bundle.skills.get(skill_id)
        if resource is None:
            raise KeyError(f"Unknown skill '{skill_id}'")
        return {"id": skill_id, "used_by_agents": self.agents_by_skill(skill_id), "path": str(resource.path)}

    def inspect_workflow(self, workflow_id: str) -> dict:
        resource = self.bundle.workflows.get(workflow_id)
        if resource is None:
            raise KeyError(f"Unknown workflow '{workflow_id}'")
        return {"id": workflow_id, "data": resource.data}

    def inspect_tool(self, tool_id: str) -> dict:
        if tool_id not in self.bundle.tools:
            raise KeyError(f"Unknown tool '{tool_id}'")
        return {"id": tool_id, "data": self.bundle.tools[tool_id], "used_by_agents": self.agents_by_tool(tool_id)}


def build_capability_graph(bundle: RegistryBundle) -> CapabilityGraph:
    graph = CapabilityGraph(bundle=bundle)
    for agent_id, resource in bundle.agents.items():
        skills = resource.data.get("skills") or []
        tools_block = resource.data.get("tools") or {}
        tools = (tools_block.get("required") or []) + (tools_block.get("optional") or [])
        policies = resource.data.get("policies") or []
        graph.agent_skills[agent_id] = skills
        graph.agent_tools[agent_id] = tools
        graph.agent_policies[agent_id] = policies
        for skill_id in skills:
            graph.skill_agents.setdefault(skill_id, []).append(agent_id)
        for tool_id in tools:
            graph.tool_agents.setdefault(tool_id, []).append(agent_id)
    for workflow_id, resource in bundle.workflows.items():
        graph.workflow_agents[workflow_id] = resource.data.get("agents") or []
    return graph
