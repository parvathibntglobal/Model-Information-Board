"""What Admin -> YouTube lane -> Reader relies on in the lane. No DB.

1. The category filter also matches `video_texts.categories_csv` (PORT FIX,
   private defect #45). The topics table holds no YouTube rows yet, so the
   team's JOIN-only filter returned nothing for every category the articles
   carry, and the Reader's category chips would all have come back empty.
2. The system-topics route is served: the Reader's topic chips read it.
3. port/serve_read_only.py removes the scheduler's startup hook by name. If a
   later copy of the team's file renames or drops it, the launcher refuses to
   serve; this test says so before anyone tries.
"""

import inspect

import src.api.routes.user_articles as ua


def test_category_filter_reads_categories_csv():
    src = inspect.getsource(ua.list_articles)
    assert "PORT FIX" in src and "categories_csv" in src
    # Both branches take the same slugs, so both get the parameters.
    assert src.count("params.extend(slugs)") == 2


def test_system_topics_route_is_mounted():
    from src.internal_api import app

    assert "/api/v1/user-app/system-topics/" in app.openapi()["paths"]


def test_scheduler_hook_is_where_the_read_only_launcher_expects():
    from src import internal_api

    hook = getattr(internal_api, "_start_background_scheduler", None)
    assert hook is not None
    assert hook in internal_api.app.router.on_startup
