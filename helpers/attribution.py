"""
Source attribution helpers.

Most licenses used on data.gouv.fr (Licence Ouverte 2.0, CC-BY, ODbL...) require
reusers to credit the source. An AI answer based on data.gouv.fr data is a reuse,
so tool responses give the assistant what it needs to credit the publisher,
and ask it to do so.
"""

from typing import Any

from helpers import env_config

CREDIT_REQUEST = (
    "Please credit this source (publisher, link and license) when using this data."
)


def get_publisher(payload: dict[str, Any]) -> str | None:
    """
    Return the publisher of a dataset payload: its organization,
    or the user who published it.
    """
    org = payload.get("organization")
    if isinstance(org, dict) and org.get("name"):
        return org["name"]

    owner = payload.get("owner")
    if isinstance(owner, dict):
        full_name = " ".join(
            part for part in (owner.get("first_name"), owner.get("last_name")) if part
        )
        if full_name:
            return f"{full_name} (user)"
    return None


def get_dataset_url(dataset: dict[str, Any]) -> str | None:
    if dataset.get("page"):
        return dataset["page"]
    slug_or_id = dataset.get("slug") or dataset.get("id")
    if not slug_or_id:
        return None
    return f"{env_config.get_base_url('site')}datasets/{slug_or_id}/"


async def build_source_footer(dataset: dict[str, Any]) -> list[str]:
    """Build the attribution footer for a dataset payload (API v1)."""
    url = get_dataset_url(dataset)
    publisher = get_publisher(dataset) or "Unknown publisher"
    license_id = dataset.get("license")

    lines = ["", "---"]
    lines.append(f"Source: {publisher}" + (f" - {url}" if url else ""))
    lines.append(f"License: {license_id or 'Not specified'}")
    lines.append(CREDIT_REQUEST)
    return lines
