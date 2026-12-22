"""
Source attribution helpers.

Most licenses used on data.gouv.fr (Licence Ouverte 2.0, CC-BY, ODbL...) require
reusers to credit the source. An AI answer based on data.gouv.fr data is a reuse,
so tool responses give the assistant what it needs to credit the publisher,
and ask it to do so.
"""

import logging
import time
from typing import Any, Literal

import niquests
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel

from helpers import env_config
from helpers.logging import MAIN_LOGGER_NAME
from helpers.user_agent import USER_AGENT

logger = logging.getLogger(MAIN_LOGGER_NAME)

CREDIT_REQUEST = (
    "Please credit this source (publisher, link and license) when using this data."
)

# Cache for the license id -> label mapping
_licenses_cache: dict[str, str] | None = None
_cache_timestamp: float = 0
CACHE_TTL_SECONDS: float = 3600.0  # 1 hour


async def fetch_license_labels(
    session: niquests.AsyncSession | None = None,
) -> dict[str, str]:
    """
    Fetch the mapping of license ids to labels
    (e.g. "lov2" -> "Licence Ouverte / Open Licence version 2.0").

    Results are cached for 1 hour. On error, returns the cached mapping if any,
    otherwise an empty dict: callers then fall back to the raw license id.
    """
    global _licenses_cache, _cache_timestamp

    if (
        _licenses_cache is not None
        and (time.time() - _cache_timestamp) < CACHE_TTL_SECONDS
    ):
        return _licenses_cache

    own = session is None
    if own:
        session = niquests.AsyncSession(headers={"User-Agent": USER_AGENT})
    assert session is not None
    try:
        url = f"{env_config.get_base_url('datagouv_api')}1/datasets/licenses/"
        resp = await session.get(url, timeout=10.0)
        resp.raise_for_status()
        _licenses_cache = {
            lic["id"]: lic.get("title") or lic["id"]
            for lic in resp.json()
            if isinstance(lic, dict) and lic.get("id")
        }
        _cache_timestamp = time.time()
        return _licenses_cache
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not fetch license labels: %s", e)
        return _licenses_cache or {}
    finally:
        if own:
            await session.close()


async def get_license_label(license_id: str) -> str:
    """Return the label of a license, or its raw id if unknown."""
    labels = await fetch_license_labels()
    return labels.get(license_id, license_id)


def is_certified(organization: dict[str, Any]) -> bool:
    badges = organization.get("badges") or []
    return any(isinstance(b, dict) and b.get("kind") == "certified" for b in badges)


def format_organization(organization: dict[str, Any]) -> str:
    name = organization.get("name", "Unknown")
    return f"{name} (certified organization)" if is_certified(organization) else name


def get_publisher(payload: dict[str, Any]) -> str | None:
    """
    Return the publisher of a dataset payload: its organization,
    or the user who published it.
    """
    org = payload.get("organization")
    if isinstance(org, dict) and org.get("name"):
        return format_organization(org)

    owner = payload.get("owner")
    if isinstance(owner, dict):
        full_name = " ".join(
            part for part in (owner.get("first_name"), owner.get("last_name")) if part
        )
        if full_name:
            return f"{full_name} (user)"
    return None


def get_dataset_url(dataset: dict[str, Any]) -> str | None:
    # "page" for datasets, "self_web_url" for dataservices
    url = dataset.get("page") or dataset.get("self_web_url")
    if url:
        return url
    slug_or_id = dataset.get("slug") or dataset.get("id")
    if not slug_or_id:
        return None
    return f"{env_config.get_base_url('site')}datasets/{slug_or_id}/"


async def build_source_footer(dataset: dict[str, Any]) -> list[str]:
    """Build the attribution footer for a dataset payload (API v1)."""
    url = get_dataset_url(dataset)
    publisher = get_publisher(dataset) or "Unknown publisher"
    license_id = dataset.get("license")
    license_label = await get_license_label(license_id) if license_id else None

    lines = ["", "---"]
    lines.append(f"Source: {publisher}" + (f" - {url}" if url else ""))
    lines.append(f"License: {license_label or 'Not specified'}")
    lines.append(CREDIT_REQUEST)
    return lines


class Source(BaseModel):
    """Source of the data, to credit when using it. Fields are null when unknown."""

    publisher: str | None = None
    publisher_type: Literal["organization", "user"] | None = None
    certified: bool = False
    url: str | None = None
    license_id: str | None = None
    license_title: str | None = None


async def build_source(dataset: dict[str, Any]) -> Source:
    """Build the structured source of a dataset payload (API v1)."""
    org = dataset.get("organization")
    owner = dataset.get("owner")
    publisher: str | None = None
    publisher_type: Literal["organization", "user"] | None = None
    if isinstance(org, dict) and org.get("name"):
        publisher, publisher_type = org["name"], "organization"
    elif isinstance(owner, dict):
        full_name = " ".join(
            part for part in (owner.get("first_name"), owner.get("last_name")) if part
        )
        if full_name:
            publisher, publisher_type = full_name, "user"

    license_id = dataset.get("license")
    return Source(
        publisher=publisher,
        publisher_type=publisher_type,
        certified=isinstance(org, dict) and is_certified(org),
        url=get_dataset_url(dataset),
        license_id=license_id,
        license_title=await get_license_label(license_id) if license_id else None,
    )


async def sourced_result(
    content_parts: list[str], dataset: dict[str, Any] | None = None
) -> CallToolResult:
    """
    Build a tool result: the text (with the source footer when the dataset is
    known) and the source as structured content.
    """
    source = Source()
    if dataset:
        content_parts = content_parts + await build_source_footer(dataset)
        source = await build_source(dataset)
    return CallToolResult(
        content=[TextContent(type="text", text="\n".join(content_parts))],
        structuredContent=source.model_dump(mode="json"),
    )
