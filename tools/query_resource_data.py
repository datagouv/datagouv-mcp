import logging
from typing import Annotated

import niquests
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult

from helpers import attribution, datagouv_api_client, tabular_api_client
from helpers.logging import MAIN_LOGGER_NAME, log_tool
from helpers.mcp_tool_defaults import READ_ONLY_EXTERNAL_API_TOOL

logger = logging.getLogger(MAIN_LOGGER_NAME)


def register_query_resource_data_tool(mcp: MCPServer) -> None:
    @mcp.tool(
        title="Query resource data",
        annotations=READ_ONLY_EXTERNAL_API_TOOL,
    )
    @log_tool
    async def query_resource_data(
        resource_id: str,
        page: int = 1,
        page_size: int = 20,
        filter_column: str | None = None,
        filter_value: str | None = None,
        filter_operator: str = "exact",
        sort_column: str | None = None,
        sort_direction: str = "asc",
    ) -> Annotated[CallToolResult, attribution.Source]:
        """
        Query tabular data from a resource via the Tabular API (no download needed).

        Works for CSV/XLSX files. Start with small page_size (20) to preview structure.
        Use filter_column/filter_value/filter_operator to filter, sort_column/sort_direction to sort.
        Filter operators: exact, contains, less, greater, strictly_less, strictly_greater.
        For large datasets requiring full analysis, paginate through pages or use
        get_resource_info to retrieve the raw file URL and fetch it directly.

        Ends with the data source (publisher, dataset link) and license:
        credit them when using the data.
        """
        try:
            filter_operator = filter_operator.lower()
            sort_direction = sort_direction.lower()

            operator_map = {
                "exact": "exact",
                "contains": "contains",
                "less": "less",
                "greater": "greater",
                "strictly_less": "strictly_less",
                "strictly_greater": "strictly_greater",
            }
            if (
                filter_column
                and filter_value is not None
                and filter_operator not in operator_map
            ):
                supported = ", ".join(sorted(operator_map.keys()))
                return await attribution.sourced_result(
                    [f"Error: invalid filter_operator. Supported values: {supported}."]
                )

            if sort_column and sort_direction not in {"asc", "desc"}:
                return await attribution.sourced_result(
                    ["Error: invalid sort_direction. Supported values: asc, desc."]
                )

            # Get resource metadata to display context
            try:
                resource_metadata = await datagouv_api_client.get_resource_metadata(
                    resource_id
                )
                resource_title = resource_metadata.get("title", "Unknown")
                dataset_id = resource_metadata.get("dataset_id")
            except Exception:  # noqa: BLE001
                resource_title = "Unknown"
                dataset_id = None

            # Get dataset details (title, publisher, license) if available
            dataset_title = "Unknown"
            dataset: dict | None = None
            if dataset_id:
                try:
                    dataset = await datagouv_api_client.get_dataset_details(
                        str(dataset_id)
                    )
                    dataset_title = dataset.get("title") or "Unknown"
                except Exception:  # noqa: BLE001
                    dataset = None

            content_parts = [
                f"Querying resource: {resource_title}",
                f"Resource ID: {resource_id}",
            ]
            if dataset_id:
                content_parts.append(f"Dataset: {dataset_title} (ID: {dataset_id})")
            content_parts.append("")

            # Show applied filters if any
            if filter_column and filter_value is not None:
                content_parts.append(
                    f"Filter: {filter_column} {filter_operator} {filter_value}"
                )
            if sort_column:
                content_parts.append(f"Sort: {sort_column} ({sort_direction})")
            if filter_column or sort_column:
                content_parts.append("")

            # Fetch data via the Tabular API (clamp page_size to valid range)
            page_size = max(1, min(page_size, 200))

            # Build filter and sort parameters for Tabular API
            api_params = {}

            # Add filter if provided
            if filter_column and filter_value is not None:
                operator = operator_map[filter_operator]
                param_key = f"{filter_column}__{operator}"
                api_params[param_key] = filter_value

            # Add sort if provided
            if sort_column:
                api_params[f"{sort_column}__sort"] = sort_direction

            logger.info(
                f"Querying Tabular API for resource: {resource_title} "
                f"(ID: {resource_id}), page: {page}, page_size: {page_size}, "
                f"filters: {api_params}"
            )

            try:
                tabular_data = await tabular_api_client.fetch_resource_data(
                    resource_id,
                    page=page,
                    page_size=page_size,
                    params=api_params if api_params else None,
                )
                rows = tabular_data.get("data", [])
                meta = tabular_data.get("meta", {})
                total_count = meta.get("total")
                page_info = meta.get("page")
                page_size_meta = meta.get("page_size")

                if not rows:
                    content_parts.append(
                        "⚠️  No rows available (resource may be empty or filtered)."
                    )
                    return await attribution.sourced_result(content_parts, dataset)

                if total_count is not None:
                    content_parts.append(f"Total rows (Tabular API): {total_count}")
                    # Calculate total pages
                    if page_size_meta and page_size_meta > 0:
                        total_pages = (
                            total_count + page_size_meta - 1
                        ) // page_size_meta
                        content_parts.append(
                            f"Total pages: {total_pages} (page size: {page_size_meta})"
                        )
                content_parts.append(
                    f"Retrieved: {len(rows)} row(s) from page {page_info or page}"
                )

                # Show column names
                if rows:
                    columns = [str(k) if k is not None else "" for k in rows[0]]
                    content_parts.append(f"Columns: {', '.join(columns)}")

                # Show all retrieved data
                content_parts.append("")
                if len(rows) == 1:
                    content_parts.append("Data (1 row):")
                else:
                    content_parts.append(f"Data ({len(rows)} rows):")
                for i, row in enumerate(rows, 1):
                    content_parts.append(f"  Row {i}:")
                    for key, value in row.items():
                        val_str = str(value) if value is not None else ""
                        if len(val_str) > 100:
                            val_str = val_str[:100] + "..."
                        content_parts.append(f"    {key}: {val_str}")

                links = tabular_data.get("links", {})
                if links.get("next"):
                    next_page = page + 1
                    content_parts.append("")

                    # Adapt message based on dataset size
                    if total_count and total_count > 1000:
                        content_parts.append(
                            f"⚠️ Large dataset ({total_count} rows). "
                            f"To get all data, paginate using page={next_page} or use "
                            f"get_resource_info to retrieve the raw file URL and fetch it directly."
                        )
                    else:
                        content_parts.append(
                            f"📄 More data available. Use page={next_page} to see the next page."
                        )

            except tabular_api_client.ResourceNotAvailableError as e:
                logger.warning(f"Resource not available: {resource_id} - {e!s}")
                content_parts.append(f"⚠️  {e!s}")
            except tabular_api_client.TabularApiRequestError as e:
                logger.warning(f"Tabular API request failed: {resource_id} - {e!s}")
                content_parts.append(f"⚠️  {e!s}")
            except niquests.HTTPError as e:
                status = e.response.status_code if e.response is not None else None
                error_details = (
                    f"HTTP {status}: {e!s}" if status is not None else str(e)
                )
                if e.request:
                    error_details += f" - URL: {e.request.url}"
                logger.warning(
                    f"Tabular API HTTP error for resource {resource_id}: {error_details}"
                )
                content_parts.append(f"❌ Tabular API error ({error_details})")
            except Exception as e:
                logger.exception(f"Unexpected error querying resource {resource_id}")
                content_parts.append(f"❌ Error querying resource: {e!s}")

            return await attribution.sourced_result(content_parts, dataset)

        except niquests.HTTPError as e:
            status = e.response.status_code if e.response is not None else None
            if status is not None:
                return await attribution.sourced_result(
                    [f"Error: HTTP {status} - {e!s}"]
                )
            return await attribution.sourced_result([f"Error: {e!s}"])
        except Exception as e:  # noqa: BLE001
            return await attribution.sourced_result([f"Error: {e!s}"])
