"""Unit tests for source attribution (mocked HTTP, no live API)."""

import re
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent
from niquests_mock import MockRouter

from helpers import attribution
from tools import register_tools

LICENSES = [{"id": "lov2", "title": "Licence Ouverte / Open Licence version 2.0"}]
LICENSES_URL = re.compile(r".*/api/1/datasets/licenses/")

CERTIFIED_ORG = {"name": "Insee", "badges": [{"kind": "certified"}]}
DATASET = {
    "id": "ds-id",
    "title": "Population",
    "page": "https://www.data.gouv.fr/datasets/population",
    "organization": CERTIFIED_ORG,
    "license": "lov2",
    "resources": [{"id": "res-id", "title": "population.csv"}],
}


@pytest.fixture(autouse=True)
def _reset_licenses_cache():
    attribution._licenses_cache = None
    attribution._cache_timestamp = 0


@pytest.fixture
def mcp(niquests_mock: MockRouter) -> MCPServer:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    niquests_mock.get(re.compile(r".*/api/2/datasets/resources/res-id/")).respond(
        json={"resource": {"id": "res-id"}, "dataset_id": "ds-id"}
    )
    niquests_mock.get(re.compile(r".*/api/1/datasets/ds-id/")).respond(json=DATASET)
    app = MCPServer()
    register_tools(app)
    return app


async def _call(mcp: MCPServer, name: str, args: dict) -> tuple[str, dict[str, Any]]:
    """Call a tool, check `result` repeats the text, return text and source."""
    result = await mcp.call_tool(name, args)
    assert isinstance(result, CallToolResult)
    assert isinstance(result.content[0], TextContent)
    assert result.structured_content is not None
    text = result.content[0].text
    assert result.structured_content.pop("result") == text
    return text, result.structured_content


# --- Helpers ---


async def test_license_label_falls_back_to_id_on_api_error(
    niquests_mock: MockRouter,
) -> None:
    niquests_mock.get(LICENSES_URL).respond(status_code=500)
    assert await attribution.get_license_label("lov2") == "lov2"


async def test_license_labels_are_cached(niquests_mock: MockRouter) -> None:
    route = niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    assert await attribution.get_license_label("lov2") == LICENSES[0]["title"]
    assert await attribution.get_license_label("unknown") == "unknown"
    assert route.call_count == 1


@pytest.mark.parametrize(
    "payload, publisher, publisher_type, footer_publisher",
    [
        ({"organization": CERTIFIED_ORG}, "Insee", "organization",
         "Insee (certified organization)"),
        ({"organization": {"name": "Ma commune"}}, "Ma commune", "organization",
         "Ma commune"),
        ({"owner": {"first_name": "Jane", "last_name": "Doe"}}, "Jane Doe", "user",
         "Jane Doe (user)"),
        ({}, None, None, "Unknown publisher"),
    ],
)  # fmt: skip
async def test_publisher(
    payload: dict, publisher, publisher_type, footer_publisher: str
) -> None:
    source = await attribution.build_source(payload)
    assert (source.publisher, source.publisher_type) == (publisher, publisher_type)
    assert f"Source: {footer_publisher}" in attribution.source_footer(source)[2]


# --- Tools ---


async def test_query_resource_data(mcp: MCPServer, niquests_mock: MockRouter) -> None:
    niquests_mock.get(re.compile(r".*/resources/res-id/data/")).respond(
        json={"data": [{"commune": "Paris"}], "meta": {"total": 1}, "links": {}}
    )
    text, source = await _call(mcp, "query_resource_data", {"resource_id": "res-id"})
    assert "commune: Paris" in text
    assert (
        "Source: Insee (certified organization) - "
        "https://www.data.gouv.fr/datasets/population" in text
    )
    assert "License: Licence Ouverte / Open Licence version 2.0" in text
    assert source == {
        "publisher": "Insee",
        "publisher_type": "organization",
        "certified": True,
        "url": "https://www.data.gouv.fr/datasets/population",
        "license_id": "lov2",
        "license_title": "Licence Ouverte / Open Licence version 2.0",
    }


async def test_query_resource_data_no_rows(
    mcp: MCPServer, niquests_mock: MockRouter
) -> None:
    niquests_mock.get(re.compile(r".*/resources/res-id/data/")).respond(
        json={"data": [], "meta": {"total": 0}, "links": {}}
    )
    text, source = await _call(mcp, "query_resource_data", {"resource_id": "res-id"})
    assert "No rows available" in text
    assert source["publisher"] == "Insee"


async def test_source_is_empty_on_error(
    mcp: MCPServer, niquests_mock: MockRouter
) -> None:
    niquests_mock.get(re.compile(r".*/api/1/datasets/missing/")).respond(
        status_code=500
    )
    text, source = await _call(mcp, "list_dataset_resources", {"dataset_id": "missing"})
    assert text.startswith("Error:")
    assert "Source:" not in text
    assert source == attribution.Source().model_dump(exclude={"result"})


async def test_get_dataset_info_shows_license_label(mcp: MCPServer) -> None:
    text, _ = await _call(mcp, "get_dataset_info", {"dataset_id": "ds-id"})
    assert "License: Licence Ouverte / Open Licence version 2.0" in text
    assert "License: lov2" not in text


async def test_get_dataservice_info_links_to_dataservice_page(
    mcp: MCPServer, niquests_mock: MockRouter
) -> None:
    niquests_mock.get(re.compile(r".*/api/1/dataservices/api-id/")).respond(
        json={
            "id": "api-id",
            "self_web_url": "https://www.data.gouv.fr/dataservices/api-adresse",
            "organization": CERTIFIED_ORG,
        }
    )
    text, source = await _call(
        mcp, "get_dataservice_info", {"dataservice_id": "api-id"}
    )
    assert source["url"] == "https://www.data.gouv.fr/dataservices/api-adresse"
    assert source["license_id"] is None
    assert "License: Not specified" in text
