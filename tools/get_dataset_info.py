from typing import Annotated

import niquests
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult

from helpers import attribution, datagouv_api_client, env_config
from helpers.logging import log_tool
from helpers.mcp_tool_defaults import READ_ONLY_EXTERNAL_API_TOOL


def register_get_dataset_info_tool(mcp: MCPServer) -> None:
    @mcp.tool(
        title="Get dataset info",
        annotations=READ_ONLY_EXTERNAL_API_TOOL,
    )
    @log_tool
    async def get_dataset_info(
        dataset_id: str,
    ) -> Annotated[CallToolResult, attribution.Source]:
        """
        Get detailed metadata about a specific dataset.

        Returns title, description, organization, tags, resource count,
        creation/update dates, and license information.
        """
        try:
            # Get full dataset data from API v1 via helper
            data = await datagouv_api_client.get_dataset_details(dataset_id)

            content_parts = [f"Dataset Information: {data.get('title', 'Unknown')}", ""]

            if data.get("id"):
                content_parts.append(f"ID: {data.get('id')}")
            if data.get("slug"):
                content_parts.append(f"Slug: {data.get('slug')}")
                content_parts.append(
                    f"URL: {env_config.get_base_url('site')}datasets/{data.get('slug')}/"
                )

            if data.get("description_short"):
                content_parts.append("")
                content_parts.append(f"Description: {data.get('description_short')}")

            description = data.get("description")
            description_short = data.get("description_short")
            if description and description != description_short:
                content_parts.append("")
                content_parts.append(f"Full description: {description[:500]}...")

            if data.get("organization"):
                org = data.get("organization", {})
                if isinstance(org, dict):
                    content_parts.append("")
                    content_parts.append(
                        f"Organization: {attribution.format_organization(org)}"
                    )
                    if org.get("id"):
                        content_parts.append(f"  Organization ID: {org.get('id')}")

            tags: list[str] = data.get("tags") or []
            if tags:
                content_parts.append("")
                content_parts.append(f"Tags: {', '.join(tags[:10])}")

            # Resources info
            resources = data.get("resources", [])
            content_parts.append("")
            content_parts.append(f"Resources: {len(resources)} file(s)")

            # Dates
            if data.get("created_at"):
                content_parts.append("")
                content_parts.append(f"Created: {data.get('created_at')}")
            if data.get("last_update"):
                content_parts.append(f"Last updated: {data.get('last_update')}")

            # License
            if data.get("license"):
                content_parts.append("")
                license_label = await attribution.get_license_label(data["license"])
                content_parts.append(f"License: {license_label}")

            # Frequency
            if data.get("frequency"):
                content_parts.append(f"Update frequency: {data.get('frequency')}")

            return await attribution.sourced_result(content_parts, data)

        except niquests.HTTPError as e:
            status = e.response.status_code if e.response is not None else None
            if status == 404:
                return await attribution.sourced_result(
                    [f"Error: Dataset with ID '{dataset_id}' not found."]
                )
            if status is not None:
                return await attribution.sourced_result(
                    [f"Error: HTTP {status} - {e!s}"]
                )
            return await attribution.sourced_result([f"Error: {e!s}"])
        except Exception as e:  # noqa: BLE001
            return await attribution.sourced_result([f"Error: {e!s}"])
