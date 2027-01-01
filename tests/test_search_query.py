import pytest

from tools.search_datasets import clean_search_query


@pytest.mark.parametrize(
    "query",
    ["données", "CSV", "fichier", "tableaux", "JSON", "  CSV  "],
)
def test_clean_search_query_preserves_stopword_only_queries(query: str) -> None:
    """A query made only of stop words must not become an unfiltered search."""
    assert clean_search_query(query) == query.strip()


def test_clean_search_query_still_removes_generic_words() -> None:
    """Generic words are removed when a meaningful search term remains."""
    assert clean_search_query("données transport") == "transport"


def test_clean_search_query_keeps_empty_query_empty() -> None:
    """An intentionally empty query retains its existing browse semantics."""
    assert clean_search_query("") == ""
