from staydoma_mcp.policy import MCPPolicy
from tests.support import PROPERTY, property_row


def test_empty_property_policy(settings):
    assert MCPPolicy(settings).allows(PROPERTY)
    policy = MCPPolicy(settings.model_copy(update={"allowed_property_ids": frozenset()}))
    assert not policy.allows(PROPERTY)
    assert policy.filter_properties([property_row()]) == []
