from app.core.security import create_access_token


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def test_mcp_initialize_and_tool_discovery(api_client, contract_api_data):
    user = contract_api_data["owner_a"]
    initialized = api_client.post("/mcp", headers=_headers(user), json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test-client", "version": "1.0"}},
    })
    assert initialized.status_code == 200
    assert initialized.json()["result"]["serverInfo"]["name"] == "pactelle-mcp"
    assert initialized.headers["mcp-protocol-version"] == "2025-03-26"

    listed = api_client.post("/mcp", headers=_headers(user), json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
    })
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert {"list_contracts", "get_contract", "get_contract_obligations", "get_risk_findings", "investigate_risk", "compare_contract_obligations", "get_pending_reviews"} <= names


def test_mcp_requires_bearer_auth(api_client):
    response = api_client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401


def test_mcp_tool_is_tenant_scoped(api_client, contract_api_data):
    user = contract_api_data["owner_a"]
    response = api_client.post("/mcp", headers=_headers(user), json={
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "get_contract", "arguments": {
            "organization_id": str(contract_api_data["organization_a"].id),
            "contract_id": str(contract_api_data["contract_b"].id),
        }},
    })
    result = response.json()["result"]
    assert result["isError"] is True
    assert "not found" in result["content"][0]["text"].lower()


def test_mcp_list_contracts_returns_only_authorized_org(api_client, contract_api_data):
    user = contract_api_data["owner_a"]
    response = api_client.post("/mcp", headers=_headers(user), json={
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "list_contracts", "arguments": {
            "organization_id": str(contract_api_data["organization_a"].id),
        }},
    })
    result = response.json()["result"]["structuredContent"]["contracts"]
    assert {item["contract_id"] for item in result} == {
        str(contract_api_data["contract_a"].id), str(contract_api_data["empty_contract"].id)
    }
