"""The readers' article routes serve only approved ('completed') articles. No DB.

The approval step (README, "Approval before readers see an article") works only
because every reader-facing query keeps the team's `va.status = 'completed'`
filter. These tests fail if a later copy of the team's file drops it.
"""

import inspect
import re

import src.api.routes.user_articles as ua


def _queries_reading_articles(src: str) -> list[str]:
    # Each triple-quoted SQL string that reads video_articles as `va`.
    blocks = re.findall(r'"""(.*?)"""', src, flags=re.S)
    return [b for b in blocks if re.search(r"FROM video_articles va\b", b)]


def test_list_filters_completed():
    src = inspect.getsource(ua.list_articles)
    assert "where_clauses: list[str] = [\"va.status = 'completed'\"]" in src


def test_detail_filters_completed():
    src = inspect.getsource(ua.get_article_detail)
    assert "WHERE va.article_id = %s AND va.status = 'completed'" in src


def test_every_related_query_filters_completed():
    blocks = _queries_reading_articles(inspect.getsource(ua.get_related_articles))
    assert len(blocks) >= 3, blocks
    for b in blocks:
        assert "va.status = 'completed'" in b, b


def test_router_is_mounted():
    # This FastAPI keeps included routers as lazy objects in app.routes, so the
    # OpenAPI path list is the reliable record of what is served.
    from src.internal_api import app

    paths = set(app.openapi()["paths"])
    assert "/api/v1/user-app/feeds/articles" in paths
    assert "/api/v1/user-app/feeds/articles/{article_id}" in paths
    assert "/api/v1/user-app/feeds/articles/{article_id}/related" in paths
