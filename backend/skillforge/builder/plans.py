"""The Task Plan over HTTP (slice AM): the command line's `plan` (step C1) for the web page.

The plan itself is made by `conductor.make_plan`, unchanged. This only does what the command does around it: finds the repository (a folder, or a
public GitHub link downloaded into a copy), gets a model unless the person asked for none, turns what goes wrong into a message the person can act on,
and takes the person's own folder path out of what comes back. Nothing is saved, and nothing in the repository is changed or run.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from ..conductor import PlanError, make_plan, process, render_markdown
from ..conductor.plan import check_task
from ..providers import LLMProvider, ProviderError
from . import github
from .errors import BadRequest, UpstreamError
from .provider import env_provider
from .repository import display_name, read_failure, resolve_repo, source_of, source_view

# A copy of a GitHub repository holds source files and README and doc files, and the doc files include the CLAUDE.md and AGENTS.md at the top of the repository
# (`guide.docs.is_doc_path`), so their rules ARE read (slice CA: this note used to say they were not downloaded, and a test with a CLAUDE.md in the copy passed it).
# What a copy leaves out of the rules files (each one is a test in test_plan_api.py): `.claude/CLAUDE.md` (it is not a doc path), a symbolic link (the unpacker skips every
# link, and "CLAUDE.md and AGENTS.md both pointing at one file" is a common layout), a document over `github.MAX_DOC_FILE` bytes, and any document past the first
# `github.MAX_DOCS`. It says "keeps a CLAUDE.md or AGENTS.md", not "holds the": the repository may have neither. The command says the same: `plan --repo LINK`.
GITHUB_COPY_NOTE = (
    "A copy from GitHub keeps a CLAUDE.md or AGENTS.md at the top of the repository, but not .claude/CLAUDE.md, not a symbolic link "
    f"and not a rules file over {github.MAX_DOC_FILE:,} bytes (nor any document past the first {github.MAX_DOCS}), so rules that live only there are not read."
)


def _other_repository(expected: str, given: str) -> str:
    return f'This plan was made for "{expected}", not "{given}". Give the same repository, or make a new plan.'


def plan_task(
    task: object, repo: object = None, *, no_ai: bool = False, kind: str | None = None, tier: int | None = None, budget: int | None = None,
    sensitive: Sequence[str] = (), provider_factory: Callable[[], LLMProvider] = env_provider, earlier: Sequence[tuple[str, str]] = (),
    expect_repo: str | None = None,
) -> dict[str, Any]:
    """A Task Plan as the page shows it: the plan (as `plan --json` gives it), `markdown` (as `plan` prints it) and `source` (where a link came from).

    `earlier` is (question, answer) for each answer the person gave to an earlier plan's questions: the plan is made again from the request and those answers (slice AO).
    `expect_repo` is the name of the repository that earlier plan was measured against ("" or None: it had none): a plan made again is never silently moved to another one,
    and this is checked before a model is asked."""
    try:
        words = check_task(task if isinstance(task, str) else "")  # a one-word task is refused before a download or a model
    except PlanError as exc:
        raise BadRequest(str(exc)) from exc
    text = repo.strip() if isinstance(repo, str) else ""
    if expect_repo and text:
        named = github.parse_link(text)  # reads the words only (a bad link is a BadRequest): nothing is downloaded for a repository that is about to be refused
        if named is not None and named.name != expect_repo:
            raise BadRequest(_other_repository(expect_repo, named.name))
    found = resolve_repo(text) if text else None  # a bad path is a BadRequest; a link is downloaded here, before any model is asked
    if expect_repo:
        given = display_name(source_of(found)) if found is not None else ""
        if not given:
            raise BadRequest(f'This plan was measured against "{expect_repo}". Give its folder or link, so the plan made again is measured against it too, or make a new plan.')
        if given != expect_repo:
            raise BadRequest(_other_repository(expect_repo, given))  # a folder: its name is known only after it is found
    provider = None
    if not no_ai:
        try:
            provider = provider_factory()  # a missing key stops here, before the graph is built
        except ProviderError as exc:
            raise UpstreamError(str(exc)) from exc
    try:
        plan = make_plan(
            words, provider=provider, repo=found.folder if found else None, task_type=kind, tier=tier, budget=budget, sensitive=tuple(sensitive),
            earlier=tuple(earlier),
        )
    except PlanError as exc:
        raise BadRequest(str(exc)) from exc
    except ProviderError as exc:  # no quota, an unreachable model, an answer that never fitted the schema: said in the model's own words
        raise UpstreamError(str(exc)) from exc
    except OSError as exc:
        raise BadRequest(read_failure(exc)) from exc
    if found is not None:  # the plan names a folder by its own name, and a download's folder is a hash: a page shows `owner/repo`
        update: dict[str, Any] = {"repo": display_name(source_of(found))}
        if found.link is not None:
            update["notes"] = [*plan.notes, GITHUB_COPY_NOTE]
        plan = plan.model_copy(update=update)
    return {
        **plan.model_dump(), "tier_name": process.TIER_NAMES[plan.tier.tier], "markdown": render_markdown(plan),
        "stop_cover": process.stop_cover(plan.stop_triggers), "phases_note": process.PHASES_NOTE,  # slice BZ: what code does about each trigger; worked out when read, never stored (`PlanSessions.keep` drops them)
        "source": source_view(found) if found is not None else {"kind": "none"},
    }
