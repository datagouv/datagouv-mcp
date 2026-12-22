from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult

from helpers import attribution, datagouv_api_client
from helpers.logging import log_tool
from helpers.mcp_tool_defaults import READ_ONLY_EXTERNAL_API_TOOL


def register_list_dataset_resources_tool(mcp: MCPServer) -> None:
    @mcp.tool(
        title="List dataset resources",
        annotations=READ_ONLY_EXTERNAL_API_TOOL,
    )
    @log_tool
    async def list_dataset_resources(
        dataset_id: str,
    ) -> Annotated[CallToolResult, attribution.Source]:
        """
        List all resources (files) in a dataset with their metadata.

        Returns resource ID, title, format, size, and URL for each file.
        Next step: use query_resource_data for CSV/XLSX files via the Tabular API,
        or fetch the resource URL directly for other formats (JSON, JSONL) or large datasets.
        Ends with the data source (publisher, dataset link) and license.
        """
        try:
            dataset = await datagouv_api_client.get_dataset_details(dataset_id)
            resources = dataset.get("resources", [])

            if not dataset.get("id"):
                return await attribution.sourced_result(
                    [f"Error: Dataset with ID '{dataset_id}' not found."]
                )

            dataset_title = dataset.get("title", "Unknown")

            content_parts = [
                f"Resources in dataset: {dataset_title}",
                f"Dataset ID: {dataset_id}",
                f"Total resources: {len(resources)}\n",
            ]

            if not resources:
                content_parts.append("This dataset has no resources.")
                return await attribution.sourced_result(content_parts)

            for i, resource in enumerate(resources, 1):
                resource_id = resource.get("id")
                if not resource_id:
                    continue
                resource_title = resource.get("title") or resource.get("name")
                content_parts.append(f"{i}. {resource_title or 'Untitled'}")
                content_parts.append(f"   Resource ID: {resource_id}")

                if resource.get("format"):
                    content_parts.append(f"   Format: {resource.get('format')}")
                if resource.get("filesize"):
                    size = resource.get("filesize")
                    if isinstance(size, int):
                        # Format size in human-readable format
                        if size < 1024:
                            size_str = f"{size} B"
                        elif size < 1024 * 1024:
                            size_str = f"{size / 1024:.1f} KB"
                        elif size < 1024 * 1024 * 1024:
                            size_str = f"{size / (1024 * 1024):.1f} MB"
                        else:
                            size_str = f"{size / (1024 * 1024 * 1024):.1f} GB"
                        content_parts.append(f"   Size: {size_str}")
                if resource.get("mime"):
                    content_parts.append(f"   MIME type: {resource.get('mime')}")
                if resource.get("type"):
                    content_parts.append(f"   Type: {resource.get('type')}")
                if resource.get("url"):
                    content_parts.append(f"   URL: {resource.get('url')}")

                content_parts.append("")

            return await attribution.sourced_result(content_parts, dataset)

        except Exception as e:  # noqa: BLE001
            return await attribution.sourced_result([f"Error: {e!s}"])
