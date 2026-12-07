"""The database tables. Times are ISO 8601 text (UTC), so they read the same in SQLite and PostgreSQL.

The skill library itself is NOT here: it stays as files with SHA-256 manifests (docs/library.md). The database holds
what changes while someone is working: builder sessions and the background jobs that serve them.
"""

from __future__ import annotations

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, LargeBinary, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

LOCAL_USER_ID = "local"  # the one person who used the app before accounts existed: local mode, the access token and Bearer. Not a random id, and not a row of `users`.
STATUSES = ("working", "awaiting_answers", "awaiting_approval", "done", "failed")
JOB_KINDS = ("understand", "build")
JOB_STATUSES = ("queued", "running", "succeeded", "failed")


class Base(DeclarativeBase):
    pass


class BuildSession(Base):
    """One conversation with the skill builder, from the first description to a saved skill."""

    __tablename__ = "build_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # a random hex id; also the name of its folder
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24), index=True)
    description: Mapped[str] = mapped_column(Text)  # what the person first typed
    words: Mapped[str] = mapped_column(Text)  # everything the person typed so far; extraction runs on all of it
    round: Mapped[int] = mapped_column(Integer, default=1)
    with_scripts: Mapped[bool] = mapped_column(Boolean, default=False)
    questions: Mapped[list] = mapped_column(JSON, default=list)  # [{"slot", "text"}] while awaiting answers
    spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the RequirementSpec awaiting approval
    # The requirement as far as it was answered after a round that still had questions: the next round keeps an item from it that the model does not repeat
    # and whose quote is still in the person's words. Never the approved requirement, never built from, never shown by the API.
    partial_spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # a summary of the build, when it is done
    error: Mapped[str] = mapped_column(Text, default="")
    retryable: Mapped[bool] = mapped_column(Boolean, default=False)  # True when running the same step again can help
    model_calls: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    saved_name: Mapped[str] = mapped_column(String(64), default="")  # set once the skill is in the library
    saved_version: Mapped[str] = mapped_column(String(16), default="")
    kind: Mapped[str] = mapped_column(String(16), default="skill", server_default="skill")  # a key of skillforge.kinds
    parent_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # a plugin's child build; no foreign key: SQLite cannot add one
    # A repository the build was started from: {"repo": absolute folder, "focus": str | None, "nodes": [graph nodes the idea cited]}.
    # The folder is used when the build ends, to record evidence; the pages are only ever shown its name.
    seed: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)  # whose it is; nobody else can see it


class UserRow(Base):
    """A person who signed in with Google. The id is a random hex id we made (never the email, never Google's id), so a folder named after it can hold nothing odd."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    google_sub: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # Google's stable id for the account: the identity (an email can change)
    email: Mapped[str] = mapped_column(String(320), index=True)
    name: Mapped[str] = mapped_column(String(200))
    picture: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[str] = mapped_column(String(32))
    last_login_at: Mapped[str] = mapped_column(String(32))
    # Turned off by the owner (slice AJ): signed out on the very next request and refused at sign-in; nothing they made is deleted. Reversible.
    blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class UserModelRow(Base):
    """A person's own model choice and key. The key is CIPHERTEXT (builder/keybox.py): this table never holds a key in the clear. One row per person."""

    __tablename__ = "user_models"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))  # as wide as model_calls.model, so a usage row can always hold it
    key_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[str] = mapped_column(String(32))


class Job(Base):
    """One unit of background work for a session: reading the words (understand) or writing the skill (build)."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)  # a sequence: a higher id is a later job
    session_id: Mapped[str] = mapped_column(ForeignKey("build_sessions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    events: Mapped[list] = mapped_column(JSON, default=list)  # [{"at", "message"}] progress the UI can show
    error: Mapped[str] = mapped_column(Text, default="")


class SuggestRun(Base):
    """One run of the suggestions for a repository, polled like a build. The result is the report as plain data."""

    __tablename__ = "suggest_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)  # working, done, failed
    repo: Mapped[str] = mapped_column(Text)  # the absolute folder; never sent back to the pages
    repo_name: Mapped[str] = mapped_column(String(200))
    focus: Mapped[str | None] = mapped_column(Text, nullable=True)
    with_ideas: Mapped[bool] = mapped_column(Boolean, default=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    retryable: Mapped[bool] = mapped_column(Boolean, default=False)
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)


class EvalRun(Base):
    """One run of a skill version's test cases in the Testing Lab, polled like a build. The result is a plain view of the report, kept as data.

    A run belongs to one version and says which content it tested (`content_hash`): a newer version later does not change what this run is about."""

    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)  # working, done, failed
    kind: Mapped[str] = mapped_column(String(16))  # a key of skillforge.kinds (only skills can be run so far)
    name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))  # of the version that was tested
    runs: Mapped[int] = mapped_column(Integer)  # how many times each case is repeated
    baseline: Mapped[bool] = mapped_column(Boolean)  # also run the same cases without the skill
    cases_total: Mapped[int] = mapped_column(Integer, default=0)
    cases_done: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    retryable: Mapped[bool] = mapped_column(Boolean, default=False)
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)


class ScanRun(Base):
    """One behaviour scan of a skill or agent version (docs/canary-scan.md), polled like a build. The result is the report as plain data, kept as data.

    A run belongs to one version and says which content it scanned (`content_hash`). It is running work like a build or a Testing Lab run: it counts toward a person's
    runs at once, delays a delete or an erase, and is failed (retryably) when the server restarts under it."""

    __tablename__ = "scan_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)  # working, done, failed
    kind: Mapped[str] = mapped_column(String(16))  # skill or agent: what `canary.instructions.load_instructions` accepts
    name: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))  # of the version that was scanned
    runs: Mapped[int] = mapped_column(Integer)  # how many times each task is run
    scenarios: Mapped[int] = mapped_column(Integer)  # the most tasks
    control: Mapped[bool] = mapped_column(Boolean)  # also run a task that produced something without the skill
    draft: Mapped[bool] = mapped_column(Boolean)  # a model drafts one more task from the description
    tasks_total: Mapped[int] = mapped_column(Integer, default=0)
    tasks_done: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    retryable: Mapped[bool] = mapped_column(Boolean, default=False)
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)


class PlanSession(Base):
    """One Task Plan that is kept (slice AN, docs/plan-approval.md): the plan exactly as it was made, the person's answers and decisions, and an approval of exactly that.

    The plan never changes. Answers are kept by position in the plan's own question and assumption lists, `rev` counts the saves that changed them (so a save or an approval
    can say which state the person was looking at), and `approval` holds the fingerprint of what was approved. It holds the request and the plan, never a file's contents,
    and never the repository's folder: only its name."""

    __tablename__ = "plan_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)  # open or approved
    task: Mapped[str] = mapped_column(Text)  # the request as planned (trimmed)
    repo_name: Mapped[str] = mapped_column(String(200), default="")
    mode: Mapped[str] = mapped_column(String(16))  # "model" or "facts only"
    plan: Mapped[dict] = mapped_column(JSON)  # the plan as `plan_task` made it, without the Markdown (that is written again when it is read)
    answers: Mapped[dict] = mapped_column(JSON, default=dict)  # {"questions": {"0": text}, "assumptions": {"0": "approve" | "reject"}}
    rev: Mapped[int] = mapped_column(Integer, default=0)
    approved_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    approval: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {"fingerprint", "tier", "rev", "approved_at"} while approved
    events: Mapped[list] = mapped_column(JSON, default=list)  # [{"at", "what"}]: made (or made again), answers saved, approved, reopened
    # Slice AO: for a plan made again from an earlier plan's answers, {"from": the earlier plan's id, "answers_used", "carried_questions", "carried_assumptions"}; null otherwise.
    # `from` is a plain id, not a foreign key: deleting the earlier plan leaves this one whole.
    origin: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)


class TaskRun(Base):
    """One run of an approved Task Plan (slice AS, docs/runner.md): a model answers one action at a time and code judges each, with every edit kept as a diff and never applied.

    The whole record of what happened is `state` (`conductor.runner.RunState` as plain data), so a run can wait for a person as long as it takes and a server restart loses only the step
    that was going on. `repo_ref` is the folder (or GitHub link) the person gave, kept ONLY so a paused run can find it again: no view ever returns it, and a run is shown by `repo_name`.
    `plan_id` is a plain id and not a foreign key: deleting the plan leaves the run whole. Like a build, a scan and a Lab run, a run is running work while it is `working`; a `paused` run
    waits for a person and is not."""

    __tablename__ = "task_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)
    plan_id: Mapped[str] = mapped_column(String(32), index=True)
    plan_fingerprint: Mapped[str] = mapped_column(String(64))  # the approval this run was started from
    tier: Mapped[int] = mapped_column(Integer)
    task: Mapped[str] = mapped_column(Text)  # the request, as the plan has it
    repo_name: Mapped[str] = mapped_column(String(200), default="")
    repo_ref: Mapped[str] = mapped_column(Text, default="")  # never returned
    status: Mapped[str] = mapped_column(String(16), index=True)  # working, paused, done, stopped, failed
    outcome: Mapped[str] = mapped_column(String(24), default="")  # the code the verdict is written from
    rev: Mapped[int] = mapped_column(Integer, default=0)  # moves on every person action and every pause, so a click can only act on the state the person saw
    reading_budget: Mapped[int] = mapped_column(Integer)
    max_model_tokens: Mapped[int] = mapped_column(Integer)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    pause: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {"kind": "question" | "budget", "meter", "text"} while paused
    error: Mapped[str] = mapped_column(Text, default="")
    retryable: Mapped[bool] = mapped_column(Boolean, default=False)
    # Slice AT: a person asked a run that is working to stop (the loop looks at it between steps and ends the run), and the most lines the run may change (0: the tier's default).
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    max_changed_lines: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Slice AW: what the person chose for checks when they started the run (`builder/loop_checker.py::read_plan`), or None for a run whose model may not ask for them. Read back from here every
    # time the job goes on, never carried in memory; it holds no path (the folder is a sub-folder of the project the tests start in).
    check_plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TaskCheck(Base):
    """One check of a task run's proposed change on a throwaway copy of the project (slice AU, docs/check-the-change.md): the four checks, run in the background and kept.

    A check belongs to a run and goes with it (`ON DELETE CASCADE`, which also holds for a bulk delete of runs). `result` is `conductor.checks.CheckReport.as_dict()`: plain data, no path and no
    file text beyond the clipped output of a check. Like a run, a check is running work while it is `working`; a restart fails it and a person presses Check again."""

    __tablename__ = "task_checks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)  # working, done, failed
    outcome: Mapped[str] = mapped_column(String(24), default="")  # the code the headline is written from: stale, patch_fails, ... (empty until done)
    tests_choice: Mapped[str] = mapped_column(String(24), default="none")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    # Slice AX: the fingerprint (`conductor.loop_check.digest_of`) of the proposals this check was made for, so the apply step can say what the last check found about THIS change and whether
    # the proposals changed after it. None for a check made before this slice, which names no change.
    proposals_digest: Mapped[str | None] = mapped_column(String(16), nullable=True)


class TaskApply(Base):
    """One apply of a task run's proposed change to the person's own folder (slice AX, docs/apply-change.md): the record that keeps the way back.

    `files` is a list of `conductor.apply.PlannedFile.as_record()` (paths, hashes and counts, never file text) and `dirs` the folders the apply made; the originals themselves are in a backup
    folder named by this row's id. `digest` is the fingerprint of the proposals the person confirmed. A run has AT MOST ONE live apply (`applying`, `applied`, `interrupted`, `restore_failed`:
    each still holds a way back): the database says so with a partial unique index, so no code above it can get this wrong. `undone`, `failed` and `kept` are history and can be many. An apply
    goes with its run (`ON DELETE CASCADE`, which also holds for a bulk delete of runs)."""

    __tablename__ = "task_applies"
    __table_args__ = (Index("ux_task_applies_live", "run_id", unique=True, sqlite_where=text("status IN ('applying','applied','interrupted','restore_failed')")),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("task_runs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)  # applying, applied, interrupted, restore_failed (live); undone, failed, kept (history)
    files: Mapped[list] = mapped_column(JSON, default=list)
    dirs: Mapped[list] = mapped_column(JSON, default=list)
    digest: Mapped[str] = mapped_column(String(16))
    error: Mapped[str] = mapped_column(Text, default="")
    # A commit is a step AFTER an apply (slice AZ, docs/branch-commit.md), so it is recorded on the apply's own row. `commit_state`: "" (none made), `committing` (the branch is being made: nothing may undo,
    # keep, delete or check this apply meanwhile), `committed`, or `interrupted` (the server stopped while it was being made: the branch may or may not exist). A commit never changes `status`.
    commit_state: Mapped[str] = mapped_column(String(16), default="", server_default="")
    commit_branch: Mapped[str] = mapped_column(String(120), default="", server_default="")
    commit_id: Mapped[str] = mapped_column(String(64), default="", server_default="")  # the whole commit id (SHA-1 or SHA-256); a page shows the first twelve characters
    committed_at: Mapped[str] = mapped_column(String(32), default="", server_default="")
    commit_error: Mapped[str] = mapped_column(Text, default="", server_default="")


class ModelCall(Base):
    """One HTTP attempt at a model, for the session that asked for it. Counts and timings only: never a prompt or a reply."""

    __tablename__ = "model_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("build_sessions.id", ondelete="CASCADE"), index=True, nullable=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(32))
    task: Mapped[str] = mapped_column(String(16))  # extract, select, design, suggest, code, act
    tier: Mapped[str] = mapped_column(String(16))  # fast, design, code, actor, escalation
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    attempt: Mapped[int] = mapped_column(Integer)  # 1 for the first try of a call, 2 for the next, ...
    status: Mapped[str] = mapped_column(String(8))  # ok or error
    error_kind: Mapped[str] = mapped_column(String(16), default="")
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)  # null: the provider did not say
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[str] = mapped_column(String(32), default=LOCAL_USER_ID, server_default=LOCAL_USER_ID, index=True)  # who spent it (for per-person limits)
    # Whose key paid for the attempt: "server" (the host's model) or "own" (the person's). Only "server" attempts use up a person's daily allowance.
    # Every row from before this column was the server's: it was the only model there was.
    key_source: Mapped[str] = mapped_column(String(8), default="server", server_default="server")
