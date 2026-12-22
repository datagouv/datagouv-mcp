"""Unit tests for source attribution (mocked HTTP, no live API)."""

import re

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent
from niquests_mock import MockRouter

from helpers import attribution
from tools import register_tools

LICENSES = [
    {"id": "lov2", "title": "Licence Ouverte / Open Licence version 2.0"},
    {"id": "odc-odbl", "title": "Open Data Commons Open Database License (ODbL)"},
]
LICENSES_URL = re.compile(r".*/api/1/datasets/licenses/")

CERTIFIED_ORG = {
    "id": "org-id",
    "name": "Insee",
    "badges": [{"kind": "public-service"}, {"kind": "certified"}],
}
DATASET = {
    "id": "ds-id",
    "title": "Population",
    "slug": "population",
    "page": "https://www.data.gouv.fr/datasets/population",
    "organization": CERTIFIED_ORG,
    "owner": None,
    "license": "lov2",
    "resources": [{"id": "res-id", "title": "population.csv", "format": "csv"}],
}


@pytest.fixture(autouse=True)
def _reset_licenses_cache():
    attribution._licenses_cache = None
    attribution._cache_timestamp = 0
    yield
    attribution._licenses_cache = None
    attribution._cache_timestamp = 0


@pytest.fixture
def mcp() -> FastMCP:
    app = FastMCP()
    register_tools(app)
    return app


async def _call(mcp: FastMCP, name: str, args: dict) -> str:
    result = await mcp.call_tool(name, args)
    if isinstance(result, CallToolResult):
        content = result.content
    else:
        content = result[0] if isinstance(result, tuple) else result
    assert isinstance(content, list)
    first = content[0]
    assert isinstance(first, TextContent)
    return first.text


# --- License labels ---


async def test_license_label_known_id(niquests_mock: MockRouter) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    label = await attribution.get_license_label("lov2")
    assert label == "Licence Ouverte / Open Licence version 2.0"


async def test_license_label_unknown_id_falls_back_to_id(
    niquests_mock: MockRouter,
) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    assert await attribution.get_license_label("other-at") == "other-at"


async def test_license_label_api_error_falls_back_to_id(
    niquests_mock: MockRouter,
) -> None:
    niquests_mock.get(LICENSES_URL).respond(status_code=500)
    assert await attribution.get_license_label("lov2") == "lov2"


async def test_license_labels_are_cached(niquests_mock: MockRouter) -> None:
    route = niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    await attribution.get_license_label("lov2")
    await attribution.get_license_label("odc-odbl")
    assert route.call_count == 1


# --- Publisher ---


def test_publisher_certified_organization() -> None:
    assert (
        attribution.get_publisher({"organization": CERTIFIED_ORG})
        == "Insee (certified organization)"
    )


def test_publisher_organization_not_certified() -> None:
    payload = {"organization": {"name": "Ma commune", "badges": []}}
    assert attribution.get_publisher(payload) == "Ma commune"


def test_publisher_user() -> None:
    payload = {
        "organization": None,
        "owner": {"first_name": "Jane", "last_name": "Doe"},
    }
    assert attribution.get_publisher(payload) == "Jane Doe (user)"


def test_publisher_unknown() -> None:
    assert attribution.get_publisher({"organization": None, "owner": None}) is None


# --- Footer ---


async def test_source_footer(niquests_mock: MockRouter) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    footer = "\n".join(await attribution.build_source_footer(DATASET))
    assert (
        "Source: Insee (certified organization) - "
        "https://www.data.gouv.fr/datasets/population" in footer
    )
    assert "License: Licence Ouverte / Open Licence version 2.0" in footer
    assert attribution.CREDIT_REQUEST in footer


async def test_source_footer_url_falls_back_to_slug(
    niquests_mock: MockRouter,
) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    dataset = {**DATASET, "page": None, "license": None}
    footer = "\n".join(await attribution.build_source_footer(dataset))
    assert "datasets/population/" in footer
    assert "License: Not specified" in footer


# --- Tools ---


def _mock_resource_and_dataset(niquests_mock: MockRouter) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    niquests_mock.get(re.compile(r".*/api/2/datasets/resources/res-id/")).respond(
        json={
            "resource": {"id": "res-id", "title": "population.csv"},
            "dataset_id": "ds-id",
        }
    )
    niquests_mock.get(re.compile(r".*/api/1/datasets/ds-id/")).respond(json=DATASET)


async def test_query_resource_data_has_source_footer(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    _mock_resource_and_dataset(niquests_mock)
    niquests_mock.get(re.compile(r".*/resources/res-id/data/")).respond(
        json={
            "data": [{"commune": "Paris", "population": 2100000}],
            "meta": {"total": 1, "page": 1, "page_size": 20},
            "links": {},
        }
    )
    text = await _call(mcp, "query_resource_data", {"resource_id": "res-id"})
    assert "commune: Paris" in text
    assert "Source: Insee (certified organization)" in text
    assert "License: Licence Ouverte / Open Licence version 2.0" in text


async def test_query_resource_data_has_structured_source(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    _mock_resource_and_dataset(niquests_mock)
    niquests_mock.get(re.compile(r".*/resources/res-id/data/")).respond(
        json={"data": [], "meta": {"total": 0}, "links": {}}
    )
    result = await mcp.call_tool("query_resource_data", {"resource_id": "res-id"})
    assert isinstance(result, CallToolResult)
    assert result.structuredContent == {
        "publisher": "Insee",
        "publisher_type": "organization",
        "certified": True,
        "url": "https://www.data.gouv.fr/datasets/population",
        "license_id": "lov2",
        "license_title": "Licence Ouverte / Open Licence version 2.0",
    }


async def test_structured_source_is_empty_on_error(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    niquests_mock.get(re.compile(r".*/api/1/datasets/ds-id/")).respond(status_code=500)
    result = await mcp.call_tool("list_dataset_resources", {"dataset_id": "ds-id"})
    assert isinstance(result, CallToolResult)
    assert result.structuredContent == attribution.Source().model_dump()
    assert result.structuredContent["publisher"] is None


async def test_user_publisher_in_structured_source(niquests_mock: MockRouter) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    dataset = {
        **DATASET,
        "organization": None,
        "owner": {"first_name": "Jane", "last_name": "Doe"},
    }
    source = await attribution.build_source(dataset)
    assert source.publisher == "Jane Doe"
    assert source.publisher_type == "user"
    assert source.certified is False


async def test_query_resource_data_no_rows_has_source_footer(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    _mock_resource_and_dataset(niquests_mock)
    niquests_mock.get(re.compile(r".*/resources/res-id/data/")).respond(
        json={"data": [], "meta": {"total": 0}, "links": {}}
    )
    text = await _call(mcp, "query_resource_data", {"resource_id": "res-id"})
    assert "No rows available" in text
    assert "Source: Insee (certified organization)" in text


async def test_list_dataset_resources_has_source_footer(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    _mock_resource_and_dataset(niquests_mock)
    text = await _call(mcp, "list_dataset_resources", {"dataset_id": "ds-id"})
    assert "population.csv" in text
    assert "Source: Insee (certified organization)" in text


async def test_get_dataset_info_shows_license_label(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    _mock_resource_and_dataset(niquests_mock)
    text = await _call(mcp, "get_dataset_info", {"dataset_id": "ds-id"})
    assert "Organization: Insee (certified organization)" in text
    assert "License: Licence Ouverte / Open Licence version 2.0" in text
    assert "License: lov2" not in text


async def test_get_dataservice_info_has_structured_source(
    mcp: FastMCP, niquests_mock: MockRouter
) -> None:
    niquests_mock.get(LICENSES_URL).respond(json=LICENSES)
    niquests_mock.get(re.compile(r".*/api/1/dataservices/api-id/")).respond(
        json={
            "id": "api-id",
            "title": "API Adresse",
            "page": None,
            "self_web_url": "https://www.data.gouv.fr/dataservices/api-adresse",
            "organization": CERTIFIED_ORG,
            "license": None,
        }
    )
    result = await mcp.call_tool("get_dataservice_info", {"dataservice_id": "api-id"})
    assert isinstance(result, CallToolResult)
    assert result.structuredContent == {
        "publisher": "Insee",
        "publisher_type": "organization",
        "certified": True,
        "url": "https://www.data.gouv.fr/dataservices/api-adresse",
        "license_id": None,
        "license_title": None,
    }


def test_server_instructions_ask_to_cite_source() -> None:
    import main

    assert main.mcp.instructions
    assert "license" in main.mcp.instructions
