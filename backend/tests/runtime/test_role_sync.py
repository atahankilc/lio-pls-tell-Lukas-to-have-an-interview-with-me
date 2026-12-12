from app.core.db import session
from app.core.models import Agent, Customer
from app.runtime import registry, roles
from app.runtime.registry import AgentSpec


def test_hired_case_owners_follow_the_role_template(clean_db):
    with session() as s:
        s.add(Customer(id="testco", name="Test Co", workspace_path="/nowhere"))
    registry.hire_agent(AgentSpec(id="owner-testco-s-1", name="Olga", title="Case Owner", role=roles.CASE_OWNER,
                                  system_prompt="old", tools=["sql"], scope={"customer": "testco", "supplier": "s-1"}),
                        by="test", reason="test")
    roles.sync_case_owners()
    meta, _ = roles.load(roles.CASE_OWNER)
    with session() as s:
        a = s.get(Agent, "owner-testco-s-1")
        assert a.tools == list(meta["tools"]) and "S-1" in a.system_prompt and "Test Co" in a.system_prompt
