"""Every admin endpoint has a way in, and every panel is mounted.

TWO COMPLETE SURFACES WERE IN THE TREE AND COULD NOT BE REACHED, found by
@parvathibntglobal asking what was left to add:

    /admin/capability-candidates   endpoint, store, and FOUR client functions
                                   — list, rule, edit, delete. No component
                                   imported any of them. 212 keys from 223
                                   proposals had accumulated, all unruled.

    /admin/pipeline                a finished `PipelinePanel.jsx` that nothing
                                   imported (route removed 2026-10-08),
                                   over live counts: 348 models,
                                   18,241 documents, 6,244 threads.

⚠ NEITHER FAILED. No error, no empty page, no broken link — the code was
  simply never called. That is rule 9's shape at the UI: a produced value with
  no reader, where the absence of the reader is invisible because nothing
  references it to break.

⚠ AND THE TWO WERE RESOLVED IN OPPOSITE DIRECTIONS, which is the part worth
  reading. A test that says "mount every orphan" would have got one of them
  wrong.

    PipelinePanel            MOUNTED — and REMOVED again on 2026-09-25, for a
                             reason the mounting exposed. Rendered, its seven
                             rows turned out to count different units against
                             different denominators: E2's 19,834 documents
                             beside E3's 6,629 threads, in identical bars. Not
                             a funnel, two populations. `items_in`/`items_out`
                             are null on every stage, so the view that would
                             make them comparable is pipeline work. Mounting
                             it is what made that legible.

    capability-candidates    REMOVED, ruled 2026-09-24 by @parvathibntglobal:
                             `capability_key` is the CLOSED twelve from the
                             first plan, when discovering capabilities was its
                             own surface. The board replaced that — discovery
                             happens in `board_entries` now, whose vocabulary
                             is open and needs no ruling — so capabilities get
                             no review surface the other two sections lack.

  The measurement behind that ruling: of the 53 keys e5.5 proposed, **24
  already existed as a board slug** — `metric.osworld` beside `osworld`,
  `capability.computer_use` beside `computer-use`, `writing.verbosity` beside
  `verbosity`. One observation written into two vocabularies, and only one of
  them is rendered anywhere.

  So the backlog was never a queue somebody forgot to work. It was the
  overflow pipe of a vocabulary the board had already superseded.

This test is the reader that makes a future orphan visible — and, for the one
that was deliberately removed, the record that keeps it removed.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
ADMIN = ROOT / "web" / "src" / "routes" / "Admin.jsx"
API = ROOT / "web" / "src" / "api" / "index.js"
APP = ROOT / "judge" / "app.py"
COMPONENTS = ROOT / "web" / "src" / "components"

#: Components that are not admin panels. Named rather than pattern-matched:
#: a rule like "anything ending in Panel" would have missed `ModelProposal`
#: and silently excused the next orphan with a different suffix.
NOT_ADMIN_PANELS = {
    "AuraField", "BlogShowcase", "Faq", "FluidCanvas", "Footer", "Freshness", "Hero",
    "ModelEvidence", "Nav", "OrbitHub", "SiteSearch", "Icons", "ui",
    # The home page's updates strip (2026-10-29): mounted by routes/Landing.jsx
    # under the hero, reading the published updates.
    "UpdatesStrip",
    # The Kite Pulse note and tag (2026-12-14, #752): two small parts, not a panel,
    # used inside the blog, industry and News surfaces and Admin's review lists.
    # Admin mounts `<KitePulseTag>`, which is not the file's name, so the tag walk
    # cannot see the file; tests/test_kite_pulse_mix.py checks every use.
    "KitePulseNote",
    # The route to the Kite Pulse section (2026-12-22): a one-line note mounted
    # by the assistants, picker and token counter pages, beside KP_HOME and
    # KP_MAKER, which the masthead and colophon read. Public pages, not a panel.
    "KitePulseRoute",
    # Two Board & content sections in one module (2026-11-02): AiBenchmarksPanel
    # and AiUpdatesPanel, each mounted by name in routes/Admin.jsx. The file's
    # own name is no component, so the tag walk cannot see it.
    "PublicSectionPanels",
    # The landing's three examples from Reports (2026-10-15): mounted by
    # routes/Landing.jsx in the "LLM leaderboard alternative" panel.
    "ReportExamples",
    # The landing's tools as micro-apps (2026-10-15): mounted by
    # routes/Landing.jsx in place of the Board's "browse by use case".
    "ToolsShowcase",
    # The landing's models and comparisons as tabbed decks (2026-10-15):
    # mounted by routes/Landing.jsx, reading the published Models pages.
    "ModelsShowcase",
    # The Discovered accounts page's Info view (2026-12-11, account discovery): mounted
    # by routes/DiscoveredAccounts.jsx (a signed-in page, not an admin panel) behind its
    # Info tab.
    "DiscoveredAccountsInfo",
    # The Discovered accounts page's Reddit communities list (2026-12-21, comm-3): mounted
    # by routes/DiscoveredAccounts.jsx under its third list chip; a signed-in page, not
    # an admin panel.
    "DiscoveredCommunities",
    # The not-found page (SEO item 7): mounted by App.jsx's catch-all route and
    # by Board, Blogs and ModelDetail for a missing section, post or model.
    "NotFound",
    # The light / dark switch (2026-10-28): mounted by components/Nav.jsx in
    # the top bar on every page, not an admin panel.
    "ThemeToggle",
    # Hover previews (2026-10-15): mounted once by App.jsx for the whole site,
    # not a panel - it renders a card over any link to a model or a topic.
    "HoverPreview",
    # A count's link into the evidence feed, for a seated model only
    # (2026-10-23): mounted by the Models pages, Compare, Reports and the blogs.
    "FeedLink",
    # The one working-against-problems bar (2026-12-16): mounted by the model
    # page, the picker, the evidence feed and the Models hub's task tool.
    "SplitBar",
    # AI Watch's Info view (2026-11-24, #668): mounted by routes/AIWatch.jsx at
    # ?view=info, a signed-in page, not an admin panel. (The Blogs tab and "Writing
    # blogs" moved into Admin -> AI in industries blogs on 2026-12-15, so they are
    # reached from Admin and need no entry here.)
    "IndustryAIInfo",
    # Top-right links to a page's public page and Admin section (2026-11-25,
    # #668): mounted by seven signed-in pages (Benchmarks, Updates, News, Price
    # changelog, AI Watch, Models, Board), not an admin panel.
    "PageLinks",
}


def reachable_components() -> set[str]:
    """Every component the admin page can actually render, transitively.

    `Admin.jsx` renders panels; a panel may render another. Both are reachable
    and only the first is named in `Admin.jsx`, so this walks the closure
    rather than reading one file.
    """
    seen: set[str] = set()
    frontier = [ADMIN]
    while frontier:
        src = frontier.pop().read_text(encoding="utf-8")
        for path in COMPONENTS.glob("*.jsx"):
            if path.stem in seen or path.stem in NOT_ADMIN_PANELS:
                continue
            if re.search(rf"<{path.stem}[\s/>]", src):
                seen.add(path.stem)
                frontier.append(path)
    return seen


class TestEveryAdminPanelIsMounted:
    def test_no_panel_component_is_an_orphan(self):
        """⚠ A 100-LINE FINISHED COMPONENT NOTHING IMPORTED, over an endpoint
        returning real counts. It did not fail — it was never called.

        ⚠ AND REACHABILITY IS TRANSITIVE, WHICH THE FIRST VERSION MISSED. It
          asked only whether `Admin.jsx` names the component, so the moment a
          panel moved INSIDE another — mounted, rendered, visible on the page
          — it reported an orphan. A panel rendered by a reachable panel is
          reachable, and a test that cannot see one level down would push
          every future panel into the top-level list to stay green."""
        orphans = [
            p.stem for p in sorted(COMPONENTS.glob("*.jsx"))
            if p.stem not in NOT_ADMIN_PANELS and p.stem not in reachable_components()
        ]
        assert not orphans, (
            f"built and unreachable from the admin page: {orphans}. Mount it, "
            f"or add it to NOT_ADMIN_PANELS with the reason it is not a panel."
        )

    def test_the_panel_that_was_removed_stays_removed(self):
        """⚠ THIS ASSERTED THE OPPOSITE UNTIL 2026-09-25, and both versions
        were right in turn. Mounted, it fixed an orphan; rendered, it showed
        seven incomparable populations as seven comparable bars. Removing it
        is not a regression back to the orphan — the component is deleted,
        not merely unmounted, so there is nothing to be orphaned."""
        assert not (COMPONENTS / "PipelinePanel.jsx").exists()
        assert "PipelinePanel" not in reachable_components()


class TestEveryAdminEndpointHasAWayIn:
    def test_every_client_function_is_called_by_a_component(self):
        """⚠ FOUR FUNCTIONS FOR THE CANDIDATES QUEUE SAT UNCALLED. The client
        is not the reader — a function in `api/index.js` that no component
        imports is the same orphan one layer down, and it looks wired from
        either end.

        ⚠ THIS PASSES TWO WAYS AND ONLY ONE OF THEM IS GOOD. Deleting a
          function nobody calls satisfies it as surely as mounting a panel
          that calls it, which is exactly what happened to the candidates
          four. `TestTheCandidatesSurfaceStaysRemoved` below is what stops
          that reading from being silent."""
        api = API.read_text(encoding="utf-8")
        exported = set(re.findall(r"export const (\w+) = \(", api))
        admin_fns = {
            f for f in exported
            if re.search(rf"export const {f} = [^\n]*'/admin/", api)
        }
        callers = list(COMPONENTS.glob("*.jsx"))
        callers += list((ROOT / "web" / "src" / "routes").glob("*.jsx"))
        # Kite Pulse keeps its admin panels in its own folder, mounted from
        # Admin.jsx (ThreadRadarPanel, OutreachPanel). #740's
        # `threadRadarLatest` is called from there and failed here until
        # this line: the caller existed, this test did not look for it.
        callers += list((ROOT / "web" / "src" / "kitepulse").rglob("*.jsx"))
        # Browser sources keeps its admin panels in web/src/ytlane/, mounted from
        # Admin.jsx (BrowserTodo, PlatformPage); `laneTodo` is called from Todo.jsx.
        callers += list((ROOT / "web" / "src" / "ytlane").rglob("*.jsx"))
        used ="\n".join(p.read_text(encoding="utf-8") for p in callers)
        orphans = sorted(f for f in admin_fns if f not in used)
        assert not orphans, (
            f"admin client functions no component calls: {orphans}"
        )


class TestTheCandidatesSurfaceStaysRemoved:
    """⚠ THE ENDPOINT IS STILL LIVE AND THE EXTRACTOR STILL WRITES TO IT, so
    every ingredient for rebuilding this panel is in the tree and looks like a
    gap. It is not a gap. Anyone re-adding it should be doing so because the
    closed vocabulary came back, not because `/admin/capability-candidates`
    answered a request and nothing on the page showed it."""

    def test_no_component_calls_the_candidates_route(self):
        sources = list(COMPONENTS.glob("*.jsx")) + list(
            (ROOT / "web" / "src" / "routes").glob("*.jsx")
        )
        # ⚠ THE CALL, NOT THE WORD. Both `Admin.jsx` and `api/index.js` carry
        #   a comment naming this route and saying why nothing calls it — the
        #   sentences that record the decision — and a plain substring search
        #   would report those as the violation they exist to prevent.
        #   Eleventh instance of mention-versus-use in this repository.
        offenders = []
        for path in sources:
            text = path.read_text(encoding="utf-8")
            text = re.sub(r"/\*[\s\S]*?\*/", "", text)
            text = "\n".join(
                ln for ln in text.splitlines() if not ln.strip().startswith("//")
            )
            if "capability-candidates" in text or "capabilityCandidates" in text:
                offenders.append(path.name)
        assert not offenders, (
            f"the candidates surface was rebuilt in: {offenders}. It was "
            f"removed on purpose — see the note in Admin.jsx and #434."
        )

    def test_the_decision_is_recorded_where_the_gap_looks_like_an_oversight(self):
        """A removal with no note reads as a deletion somebody forgot to
        finish, and the next reader restores it."""
        admin = ADMIN.read_text(encoding="utf-8")
        assert "THERE IS NO 'Capability candidates' SECTION" in admin
        assert "board_entries" in admin

    def test_the_board_review_is_still_the_review_surface(self):
        """The whole ruling was that ONE surface reviews discovered
        vocabulary. Removing the candidates panel while losing the board one
        would have removed the review instead of consolidating it."""
        assert "BoardReview" in reachable_components()
