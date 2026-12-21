// The shapes the local API returns (docs/api.md). Kept by hand next to the Python code that produces them.

export type CheckStatus = "passed" | "warning" | "failed" | "not run";

export interface Check {
  name: string;
  status: CheckStatus;
  detail: string;
}

export interface VersionInfo {
  name: string;
  version: number;
  tag: string; // "v3"
  created_at: string; // ISO 8601, UTC
  content_hash: string;
  files: Record<string, string>; // path -> sha256
  source_kind: string; // folder | zip | rollback
  source_label: string;
  note: string;
  skill_version: string;
  checks: Check[];
}

export interface SkillSummary {
  name: string;
  versions: number;
  latest: VersionInfo | null;
  error?: string;
}

export interface FileChange {
  path: string;
  status: "added" | "removed" | "changed";
  text: string; // a unified diff, possibly cut
  binary: boolean;
}

/** What got riskier between two versions (docs/library.md, "Risk diff"). Worked out by code; no model reads the skill. */
export type RiskDirection = "riskier" | "look" | "safer";
export type RiskLevel = "more_risk" | "look" | "less_risk" | "no_new_risk";

export interface RiskChange {
  direction: RiskDirection;
  kind: string;
  detail: string; // a plain sentence
  path: string;
}

export interface RiskInfo {
  older: string;
  newer: string;
  level: RiskLevel;
  counts: Record<RiskDirection, number>;
  changes: RiskChange[]; // riskiest first
  note: string; // what this can and cannot see
}

export interface ImportResult {
  refused: boolean;
  created: boolean;
  name: string | null;
  version: VersionInfo | null;
  previous: string | null;
  checks: Check[];
  changes: FileChange[];
  risk: RiskInfo | null; // null for a first version, a refused skill, or content that is already stored
}

export interface DiffResult {
  name: string;
  from: string;
  to: string;
  changes: FileChange[];
  risk: RiskInfo;
}

/** Today's checks on a stored version (docs/library.md, "Rescan"). */
export type ScanStatus = "same" | "worse" | "failing" | "damaged";

export interface ScanFinding {
  status: "warning" | "failed";
  name: string;
  detail: string;
  was: string; // passed, warning, failed, or "found now" for a check that did not exist at import
}

export interface VersionScan {
  name: string;
  tag: string; // "" when the skill's manifests could not be read at all
  status: ScanStatus;
  findings: ScanFinding[];
  message: string; // why, for damaged
}

export interface RescanResult {
  ok: boolean;
  counts: Record<ScanStatus, number>;
  versions: VersionScan[]; // newest version of each skill first
}

export interface FileText {
  path: string;
  binary: boolean;
  text: string;
}

export interface InstallResult {
  path: string;
  version: VersionInfo;
  backup: string | null;
  has_scripts: boolean;
}

export interface InstallRequest {
  version?: number;
  target: "personal" | "folder";
  folder?: string;
  force?: boolean;
}

export interface Health {
  status: string;
  version: string;
  /** "hosted" for the deployed version, which asks for a sign-in. Absent from older servers. */
  mode?: "local" | "hosted";
}

/** Someone who signed in with Google: what the server knows about them (never anything secret). */
export interface Person {
  email: string;
  name: string;
  picture: string;
}

/** Whether this server asks for a sign-in, and whether this browser is signed in. The local version never asks. */
export interface AuthStatus {
  required: boolean;
  authenticated: boolean;
  /** The PUBLIC Google client id when this server offers "Sign in with Google"; "" or absent when it does not (and from older servers). */
  google_client_id?: string;
  /** Who is signed in, when it is a person who used Google. Null for the owner (the access token) and for nobody. */
  user?: Person | null;
  /** True when the access token can still sign the owner in (always on a hosted server). */
  owner_login?: boolean;
  /** True when this person's account has been turned off by the owner: they are not signed in, and are told why. Absent otherwise. */
  blocked?: boolean;
}

export interface SandboxStatus {
  available: boolean;
  reason: string;
}

export interface ProviderStatus {
  configured: boolean;
  provider: string;
  model: string;
  detail: string;
  /** The model behind each kind of work, and the other models asked when the first cannot answer. Absent from older servers. */
  tiers?: { tier: string; provider: string; model: string }[];
  fallbacks?: { provider: string; model: string }[];
  /** Whose model it is, in the hosted version: the person's own, the server's (shared), or none for them. Absent from older servers and for the owner's local use. */
  source?: "own" | "server" | "none";
  /** The daily allowance on the server's shared model, when the host shares it with people who have no key of their own. */
  allowance?: Allowance | null;
}

/** Model calls a person may make a day on the server's shared model, and how many they have made today (UTC). */
export interface Allowance {
  limit: number;
  used: number;
}

/** What applies to one person about models (GET /api/me/model). Never a key, not even its end. */
export interface MyModelView {
  /** "owner": the server's own settings are used. "own": their saved key. "shared": the server's model, with an allowance. "none": nothing yet. */
  mode: "owner" | "own" | "shared" | "none";
  provider: string;
  model: string;
  key_saved: boolean;
  /** When the key was saved (ISO text), or "". */
  key_saved_at: string;
  /** False when a saved key can no longer be opened (the server's access token changed): the person enters it again. */
  key_readable: boolean;
  allowance: Allowance | null;
  /** The providers a person may choose from (never "custom"). */
  providers: string[];
  message: string;
}

/** What one person uses and may use (GET /api/me/space). A limit of 0 means none. */
export interface PersonSpace {
  mode: "person";
  disk: { used: number; limit: number };
  builds: { kept: number; limit: number };
  active: { now: number; limit: number };
}
export interface OwnerSpace {
  mode: "owner";
  message: string;
}
export type MySpace = PersonSpace | OwnerSpace;

/** One person on the owner's People page (GET /api/admin/people). Never a key, not even which model. */
export interface AdminPerson {
  id: string;
  name: string;
  email: string;
  joined: string;
  last_seen: string;
  blocked: boolean;
  builds: number;
  disk_used: number;
  active: number;
  calls_today: { server: number; own: number };
  has_key: boolean;
}
export interface AdminPeople {
  hosted: boolean;
  people: AdminPerson[];
  /** How many people there are in all (the list shows the first few when there are very many). */
  total?: number;
}

/** What deleting a library entry did (DELETE /api/library/{name}): the versions and backups removed, and whether something could not be removed from the disk. */
export interface DeleteReport {
  deleted: boolean;
  name: string;
  kind: string;
  versions: number;
  backups: number;
  leftover: boolean;
}

/** What erasing a person's data did (POST /api/admin/people/{id}/erase). */
export interface EraseReport {
  erased: boolean;
  builds: number;
  suggestion_runs: number;
  lab_runs: number;
  scan_runs: number;
  key_removed: boolean;
  files_left: boolean;
}

export type SaveMyModelResult ={ ok: true; view: MyModelView } | { ok: false; detail: string; problems: { name: string; message: string }[] };

// ---- settings (docs/settings.md) -----------------------------------------------------------------------

export interface SettingItem {
  name: string;
  group: string;
  label: string;
  help: string;
  kind: "secret" | "choice" | "text" | "url" | "number" | "flag";
  /** For a key (and the custom address): the provider it belongs to. */
  provider: string;
  choices: string[];
  set: boolean;
  /** Where the value comes from. "environment" cannot be changed here: a real environment variable wins over .env. */
  source: "file" | "environment" | "unset";
  editable: boolean;
  /** Absent for a key: the server never sends one, not even its end or its length. */
  value?: string;
}

export interface SettingGroup {
  key: string;
  label: string;
  help: string;
  advanced: boolean;
}

export interface SettingsView {
  file: string;
  file_exists: boolean;
  /** False when the file exists but cannot be read as text (for example it is not UTF-8): nothing in it is being used. */
  file_readable: boolean;
  groups: SettingGroup[];
  settings: SettingItem[];
  status: ProviderStatus;
}

export interface SettingProblem {
  /** Empty when the problem is about the request as a whole. Never holds the value that was refused. */
  name: string;
  message: string;
}

export type SaveSettingsResult = { ok: true; view: SettingsView } | { ok: false; detail: string; problems: SettingProblem[] };

export interface ModelCheck {
  provider: string;
  model: string;
  roles: string[];
  ok: boolean;
  kind: string;
  detail: string;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
}

export interface ModelCheckReport {
  configured: boolean;
  detail: string;
  checks: ModelCheck[];
}

// ---- the builder (docs/api.md, "The skill builder") ----------------------------------------------------

/** `stopped` (slice CK): the person pressed Stop while it worked. It is their own act, never a failure; nothing half-done is kept. */
export type BuildStatus = "working" | "awaiting_answers" | "awaiting_approval" | "done" | "failed" | "stopped";

export interface Question {
  slot: string;
  text: string;
}

/** What the person asked for, as the checklist read it. `quotes` holds the person's own words behind each item. */
export interface RequirementSpec {
  kind: string;
  goal: string;
  inputs: string[];
  outputs: string[];
  constraints: string[];
  acceptance_criteria: string[];
  failure_behavior: string;
  quotes: Record<string, string>;
  user_words: string;
  rounds: number;
}

export interface JobInfo {
  kind: "understand" | "build";
  status: "queued" | "running" | "succeeded" | "failed" | "stopped";
  started_at: string | null;
  finished_at: string | null;
  events: { at: string; message: string }[];
}

export interface BuildResultInfo {
  status: "ok" | "draft";
  draft_reason: string;
  name: string;
  description: string;
  folder: string;
  files: string[];
  scripts: number;
  report_md: string;
  counts: { passed: number; warning: number; failed: number; not_run: number };
  checks: Check[];
  /** An estimate (about 4 characters per token). Absent on sessions saved before it existed. */
  tokens?: { always: number; when_used: number; on_demand: number } | null;
  /** The places of a repository this build cites, recorded in evidence.json. Absent when the build did not start from a repository. */
  evidence?: { repo: string; places: number; skipped: string[] };
}

/** What the model was asked for a session (docs/ai-engine.md). Counts and timings only; tokens are null when the provider gave none. */
export interface SessionUsage {
  calls: number; // attempts at the model, failed ones included
  errors: number;
  input_tokens: number | null;
  output_tokens: number | null;
  models: string[];
}

/** One answer a kind's requirement must have, as the server lists it. */
export interface SlotInfo {
  key: string;
  label: string;
  question: string;
}

/** A kind of thing the app builds (today a skill), as GET /api/kinds lists it. */
export interface KindInfo {
  key: string;
  label: string;
  /** The file that defines the thing: SKILL.md for a skill, AGENT.md for an agent. */
  definition_file: string;
  /** How the personal install folder is shown, such as ~/.claude/agents. */
  personal_label: string;
  /** True when installing writes one file (an agent), not a folder. */
  installs_as_file: boolean;
  /** False for a kind that is composed from the library (a plugin), not described in the Builder. */
  conversational: boolean;
  install_targets: string[];
  slots: SlotInfo[];
}

/** One skill, agent, MCP server or hook in a plugin. A hook is named by its id in the catalogue and has no version. */
export interface PluginComponentRef {
  kind: "skill" | "agent" | "mcp" | "hook";
  name: string;
  version?: number;
  /** A hook's typed options (only a hook has any). */
  options?: Record<string, string[]>;
}

/** One thing a person may choose for a catalogue hook. */
export interface HookOption {
  key: string;
  label: string;
  help: string;
  max_items: number;
  max_length: number;
  /** A regular expression every value must match completely. The server decides; the page only hints early. */
  pattern: string;
}

/** A hook of the catalogue: the only hooks a plugin may carry. */
export interface HookInfo {
  id: string;
  title: string;
  summary: string;
  event: string;
  matcher: string;
  /** "blocks": it can stop what Claude is about to do; "observes": it only looks. */
  effect: string;
  sees: string;
  timeout: number;
  powers: string[];
  revision: number;
  options: HookOption[];
}

/** A catalogue hook a plugin carries, with the options chosen. */
export interface PluginHook {
  id: string;
  title: string;
  summary: string;
  event: string;
  matcher: string;
  effect: string;
  sees: string;
  options: Record<string, string[]>;
  powers: string[];
  command: string;
  revision: number;
}

export interface PluginRequest {
  name: string;
  description: string;
  author: string;
  components: PluginComponentRef[];
}

/** An MCP server a plugin starts, read from its code by syntax (never run). */
export interface PluginServer {
  name: string;
  tools: string[];
  /** network, write_files, read_files, run_commands */
  capabilities: string[];
  /** The environment variables it reads by a name written in the code: each becomes an option Claude Code asks for. */
  environment: string[];
  environment_dynamic: boolean;
  dynamic: string[];
  command: string;
  /** Whether the server ships a requirements.txt (the page only says "pip install -r" for one that does). */
  requirements: boolean;
}

/** What a plugin can do on the machine, worked out by code from its files. */
export interface PluginCapabilities {
  tools: string[];
  by_component: { kind: string; name: string; tools: string[]; scripts: string[]; script_capabilities: string[] }[];
  scripts: string[];
  script_capabilities: string[];
  hooks: string[];
  mcp_servers: string[];
  notes: string[];
  servers: PluginServer[];
  hook_entries: PluginHook[];
}

export interface PluginPreview {
  name: string;
  version: string;
  components: { kind: string; name: string; version: string }[];
  manifest: string;
  files: { path: string; bytes: number }[];
  capabilities: PluginCapabilities;
  checks: Check[];
  failed: boolean;
}

export interface PluginSaveResult extends ImportResult {
  capabilities?: PluginCapabilities;
  components?: { kind: string; name: string; version: string }[];
}

export interface BuildSession {
  id: string;
  kind: string;
  status: BuildStatus;
  description: string;
  round: number;
  max_rounds: number;
  with_scripts: boolean;
  questions: Question[];
  spec: RequirementSpec | null;
  /** The items of the requirement the person changed themselves (slice CM), in the checklist's order. Absent from servers that do not record it. */
  edited?: string[];
  result: BuildResultInfo | null;
  error: string;
  retryable: boolean;
  model_calls: number;
  /** Absent from servers that do not record it. */
  usage?: SessionUsage;
  notes: string[];
  saved: { name: string; version: string } | null;
  /** Set when the build started from a repository (the Repository page). Absent from older servers. */
  seed?: BuildSeed | null;
  created_at: string;
  updated_at: string;
  job: JobInfo | null;
}

export interface BuildSummary {
  id: string;
  kind: string;
  status: BuildStatus;
  description: string;
  created_at: string;
  updated_at: string;
  skill: string;
  draft: boolean;
  saved: { name: string; version: string } | null;
}

export interface SaveResult extends ImportResult {
  session: BuildSession;
}

/** One entry of tests/cases.json in a built skill. Cases are data: nothing has run them against an agent. */
export interface TestCase {
  name: string;
  kind: string;
  input_description: string;
  expected_result: string;
  covers: string[];
}

// ---- a repository, ideas for it, and evidence (docs/evidence.md) ---------------------------------------------

export interface CoreSymbol {
  id: string;
  kind: string;
  name: string;
  file: string;
  line: number;
  fan_in: number;
  fan_out: number;
  size: number;
}

export interface RiskyFile {
  path: string;
  importers: number;
  commits: number;
  score: number;
}

/** What the graph says about a folder. Computed from parsed code; no model took part. */
/** Where a repository was read from. A GitHub link is downloaded (public repositories only, source files and README and doc files only, nothing run) into a copy on this computer. */
export type RepoSource =
  | { kind: "folder" }
  | {
      kind: "github";
      owner: string;
      repo: string;
      ref: string | null;
      url: string;
      fetched_at: string;
      files: number;
      bytes: number;
      /** Why files were left out, by reason and count. */
      skipped: Record<string, number>;
      /** True when a copy downloaded a little earlier was used instead of downloading again. */
      reused: boolean;
      /** README and doc files kept next to the source (the guide reads them). null for a copy made before they were kept. */
      docs?: number | null;
    };

// ---- the architecture map (docs/architecture-map.md): folders as boxes, proven imports as arrows -----------------

export interface ArchFunction {
  name: string;
  file: string;
  line: number;
  size: number;
}

export interface ArchFile {
  path: string;
  lines: number;
}

/** One box: a top-level folder, the files at the top ("root"), or the smallest folders folded together ("other"). `id` is a position (m0, m1, ...), never a name. */
export interface ArchModule {
  id: string;
  label: string;
  kind: "folder" | "root" | "other";
  files: number;
  lines: number;
  test_files: number;
  tests_only: boolean;
  symbols: number;
  languages: Record<string, number>;
  /** False when none of its files is in a language whose imports are read: no arrow can start or end there, which is not the same as depending on nothing. */
  measured: boolean;
  column: number;
  top_functions: ArchFunction[];
  file_list: ArchFile[];
  /** The folders folded into an "other" box; empty otherwise. */
  members: string[];
}

/** `from` imports `to`; `count` is the number of distinct file pairs. */
export interface ArchArrow {
  from: string;
  to: string;
  count: number;
  /** Points against the main left-to-right direction: the weaker way of a pair that imports each other, the arrow that closes a loop. */
  back: boolean;
}

export interface Architecture {
  /** The folder every file sits inside (a `src/` or the focus folder), left out of the box names; "" when none. */
  base: string;
  modules: ArchModule[];
  arrows: ArchArrow[];
  /** Groups of box ids that import each other, directly or through others. */
  cycles: string[][];
  columns: number;
  measured: boolean;
  language_levels: Record<string, string>;
  /** Languages in this repository whose imports the graph does not turn into links between files (basic level, and C#). Their boxes have no arrows. */
  imports_not_read: string[];
  /** Links that were found but not drawn: name-only guesses, and imports written by tests or test scaffolding (an e2e suite, fixtures, mocks). */
  left_out: { guess: number; from_tests: number };
  notes: string[];
}

export interface RepoAnalysis {
  name: string;
  source: RepoSource;
  focus: string | null;
  stats: {
    files: number;
    test_files: number;
    lines: number;
    languages: Record<string, number>;
    language_levels: Record<string, string>;
    symbols: Record<string, number>;
    edges: Record<string, number>;
    call_sites: Record<string, number>;
    unresolved_imports: number;
    parse_problems: number;
    commits_read: number | null;
    co_change_pairs: number;
  };
  notes: string[];
  hotspots: { core_symbols: CoreSymbol[]; risky_files: RiskyFile[]; note: string };
  dead_code: { internal: number; exported: number; note: string };
  /** Optional so an answer from an older server cannot break the page. */
  architecture?: Architecture;
}

// ---- the function-level call graph: one function, who calls it and what it calls (proven calls only, no model) ----

/** One result of searching a repository's functions, with what helps to choose it. */
export interface FunctionMatch {
  /** A graph id, `file::name`: what to ask the call graph about. */
  id: string;
  name: string;
  kind: string;
  file: string;
  line: number;
  test: boolean;
  /** Proven callers (test functions not counted), and proven callees. */
  callers: number;
  callees: number;
  /** False when the graph does not read calls in this function's language: the two numbers above are then not "none", they are unknown. */
  measured: boolean;
}

export interface FunctionSearch {
  name: string;
  focus: string | null;
  query: string;
  matches: FunctionMatch[];
  /** How many functions matched in all (the list holds the first few). */
  total: number;
}

export interface CallNode {
  id: string;
  name: string;
  kind: string;
  file: string;
  line: number;
  lines: number;
  test: boolean;
  /** `both`: it calls the chosen function and is called by it; it is drawn once, on the callee side. */
  role: "subject" | "caller" | "callee" | "both";
  /** Steps from the chosen function: negative for what calls it, positive for what it calls. */
  column: number;
  /** The function's own proven neighbours (test callers are in `tests_total`), so the page can say how many are not drawn. */
  callers_total: number;
  tests_total: number;
  callees_total: number;
}

export interface CallEdge {
  from: string;
  to: string;
  /** Call sites written. */
  count: number;
}

export interface CallGraph {
  name: string;
  focus: string | null;
  subject: CallNode;
  nodes: CallNode[];
  edges: CallEdge[];
  depth: 1 | 2;
  /** False for a language whose calls the graph does not read (the basic level): the picture is then just the function, and says it is not measured. */
  measured: boolean;
  language: string;
  level: string;
  /** Call sites written in the chosen function, and how many of them are tied to a function in the repository. */
  calls: { written: number; tied: number };
  left_out: { guess: number; from_tests: number; over_limit: number };
}

// ---- the task plan: a request planned before any work (the command line's `plan`, as a page) ----

export type PlanKind = "feature" | "bugfix" | "refactor" | "migration" | "docs" | "investigation" | "other";

/** What the page sends: the same options the command line has (except lowering a tier, which is a deliberate act of the command line). */
export interface PlanRequest {
  task: string;
  /** A folder on this computer or a public GitHub link; null for no repository. */
  repo: string | null;
  /** Send nothing to a model: only what the code can measure is planned. */
  no_ai: boolean;
  kind: PlanKind | null;
  /** A tier can only be raised here. */
  tier: number | null;
  budget: number | null;
  sensitive: string[];
}

/** Something the person asked for, with the words that say so (checked by code: the quote is really in their text). */
export interface PlanItem {
  text: string;
  quote: string;
}

export interface PlanGap {
  question: string;
  why: string;
  blocking: boolean;
  /** `code`: found by the graph, not by the model. */
  source: "model" | "code";
}

export interface PlanAssumption {
  text: string;
  why: string;
}

/** A question the model asked that the code answered from the graph: shown with the fact, never asked (docs/settled-questions.md). `answer` is a sentence code built from graph data. */
export interface PlanSettled {
  question: string;
  kind: string;
  answer: string;
  /** It was a blocking question before the code answered it. Absent from a plan stored before this was kept. */
  blocking?: boolean;
}

export interface PlanReading {
  task_type: string;
  summary: string;
  stated: PlanItem[];
  constraints: PlanItem[];
  out_of_scope: PlanItem[];
  declared_risks: PlanItem[];
  gaps: PlanGap[];
  assumptions: PlanAssumption[];
  /** Absent from a plan stored before slice CE. */
  settled?: PlanSettled[];
}

export interface PlanMention {
  kind: "file" | "symbol";
  text: string;
  target: string;
  file: string;
  line: number | null;
  candidates: number;
  ambiguous: boolean;
  source: "prompt" | "model";
  options: string[];
}

export interface PlanSignal {
  name: string;
  /** The lowest tier this signal allows. */
  floor: number;
  evidence: string;
}

export interface PlanTier {
  tier: number;
  baseline: number;
  signals: PlanSignal[];
  measured: boolean;
  note: string;
}

export interface PlanPhase {
  id: string;
  title: string;
  reads: string;
  writes: string;
  gate: string;
  approval: boolean;
}

export interface PlanRule {
  id: string;
  /** A file name, or "your prompt". */
  source: string;
  line: number;
  text: string;
  why: string;
  quote: string;
  enforcement: string;
}

export interface PlanReadItem {
  kind: "slice" | "file";
  path: string;
  symbol: string;
  /** "12-40", or "" for a whole file. */
  lines: string;
  tokens: number;
  whole_file_tokens: number;
  why: string;
  priority: number;
}

export interface PlanCreateItem {
  path: string;
  purpose: string;
  size: string;
  tokens: number;
}

export interface PlanTokens {
  budget: number;
  reads: PlanReadItem[];
  dropped: PlanReadItem[];
  read_total: number;
  whole_files_total: number;
  create: PlanCreateItem[];
  create_total: number;
  /** True only when everything wanted fitted the budget: it is false when something was dropped for being over it. */
  fits_budget: boolean;
  method: string;
}

/** A Task Plan: what a request contains and does not say, its size from the code graph, the process, the rules and the tokens. Nothing in it was run. */
/** A question an earlier plan asked and the person's answer, kept verbatim on a plan that was made again from the answers. */
export interface EarlierAnswer {
  /** Written by a program, not by the person: context only. */
  question: string;
  /** The person's own words. */
  answer: string;
}

/** What code does about one stop trigger: `run` is the in-app run, `suite` a Claude Code suite; each is one of "stops", "partly", "not checked", "cannot happen". */
export interface StopCover {
  text: string;
  run: string;
  run_how: string;
  suite: string;
  suite_how: string;
}

export interface TaskPlan {
  created_at: string;
  prompt: string;
  /** "model" or "facts only". */
  mode: string;
  model: string;
  /** The repository's name (`owner/repo` for a GitHub link); "" for none. Never a path. */
  repo: string;
  reading: PlanReading;
  mentions: PlanMention[];
  tier: PlanTier;
  tier_name: string;
  phases: PlanPhase[];
  stop_triggers: string[];
  /** Slice BZ: what code does about each stop trigger (one row for each of `stop_triggers`, same order), worked out by the server when the plan is read. Absent from an older server. */
  stop_cover?: StopCover[];
  /** Slice BZ: the sentence that says the phases are walked by a Claude Code suite and not by the in-app run. Absent from an older server. */
  phases_note?: string;
  rules: PlanRule[];
  rules_found: number;
  token_plan: PlanTokens;
  notes: string[];
  not_checked: string[];
  model_calls: number;
  /** The answers this plan was made again from, verbatim; empty for a plan made from the request alone. */
  earlier: EarlierAnswer[];
  /** The same plan as the command prints it, for pasting. */
  markdown: string;
  source: RepoSource | { kind: "none" };
}

// ---- a kept plan: answered and approved (slice AN), and made again from the answers (slice AO) ----

export type PlanDecision = "approve" | "reject";

/** A question of the plan, with the person's answer (null: none yet). `index` is its place in the plan's own list, which is how an answer is sent. */
export interface PlanQuestion {
  index: number;
  question: string;
  why: string;
  blocking: boolean;
  source: "model" | "code";
  answer: string | null;
  /** The answer was carried over from the earlier plan and is still as it was carried: nobody typed it on this plan. A changed answer is the person's own. */
  carried: boolean;
}

export interface PlanAssumptionState {
  index: number;
  text: string;
  why: string;
  /** null: not decided yet. No assumption is used until it is approved. */
  decision: PlanDecision | null;
  /** The decision was carried over from the earlier plan and is still as it was carried. */
  carried: boolean;
}

export interface PlanApproval {
  approved_at: string;
  /** SHA-256 of the plan with the answers. It names a record in this app; it is not a signature. */
  fingerprint: string;
  tier: number;
  /** False when the kept plan or answers no longer make the fingerprint: they were changed after the approval. */
  intact: boolean;
}

export interface PlanEvent {
  at: string;
  what: "made" | "made again" | "answers saved" | "approved" | "reopened";
  /** For a plan made again: how many answers and decisions were carried over from the earlier plan. */
  note?: string;
}

/** A kept plan as the page reads it. `plan` is the answer of the plain plan route, and its Markdown holds the answers and the approval. */
export interface PlanSessionView {
  id: string;
  status: "open" | "approved";
  created_at: string;
  updated_at: string;
  /** The state of the answers: a save and an approval say which state the person was looking at. */
  rev: number;
  plan: TaskPlan;
  questions: PlanQuestion[];
  assumptions: PlanAssumptionState[];
  /** What stops an approval, each starting "Answer: " (a blocking question) or "Decide: " (an assumption). */
  missing: string[];
  /** Questions that are not blocking and have no answer. */
  unanswered: string[];
  can_approve: boolean;
  approval: PlanApproval | null;
  events: PlanEvent[];
  /** Where a plan made again came from; null for a plan made from the request alone. */
  origin: PlanOrigin | null;
}

/** A plan made again from an earlier plan's answers. The earlier plan can be deleted: this one stays whole. */
export interface PlanOrigin {
  /** The earlier plan's id. */
  from: string;
  from_kept: boolean;
  answers_used: number;
  /** Answers and decisions that the new plan asked or assumed word for word again, carried over from the earlier one. */
  carried_questions: number;
  carried_assumptions: number;
}

/** What the list of kept plans shows. `readable` is false for a plan an older version made. */
export interface PlanSummary {
  id: string;
  status: "open" | "approved";
  created_at: string;
  updated_at: string;
  approved_at: string | null;
  task: string;
  repo: string;
  mode: string;
  readable: boolean;
  tier?: number;
  tier_name?: string;
  questions?: { total: number; blocking: number; answered: number; blocking_answered: number };
  assumptions?: { total: number; decided: number };
  origin: { from: string; from_kept: boolean } | null;
}

/** What making a plan again is sent: the options of making a plan, never a task (the request is the earlier plan's own, word for word). */
export type ReplanRequest = Omit<PlanRequest, "task">;

/** The answers and decisions of a plan, all of them (a blank answer or a null decision removes one). Keys are the questions' and assumptions' `index`. */
export interface PlanAnswersRequest {
  rev: number;
  questions: Record<string, string>;
  assumptions: Record<string, PlanDecision | null>;
}

/** What an approval answers: the plan, or why it was refused (409), with each thing that is missing when that is the reason. */
export type PlanApproveResult = { ok: true; view: PlanSessionView } | { ok: false; detail: string; missing: string[] };

// ---- the suite: skills made from an approved plan (slice AP) ----

/** One file of a suite. `skill` is an instruction an agent reads; `data` is written by people or found in the repository and read as data; `script` is a fixed file of this app;
 * `hook` (slice AQ) is a file Claude Code RUNS on the computer where the suite is loaded: the hooks file and the guard it starts. */
export interface SuiteFile {
  path: string;
  role: "skill" | "data" | "script" | "hook" | "manifest";
  size: number;
  /** An estimate: about 4 characters a token. */
  tokens: number;
  text: string;
}

export interface SuitePhase {
  id: string;
  title: string;
  /** The name of the phase's skill. */
  skill: string;
  reads: string;
  writes: string;
  gate: string;
  /** A person approves what the phase wrote before the next phase starts. */
  approval: boolean;
  /** The file the phase writes in the task folder; "" when its result is the change itself. */
  file: string;
}

/** A check as the library reports it. `status` is passed, warning, failed or not run: a check is passed only if it ran. */
export interface SuiteCheck {
  name: string;
  status: string;
  detail: string;
}

export interface SuiteView {
  name: string;
  files: SuiteFile[];
  phases: SuitePhase[];
  /** Files of the repository left out of the allowed list because their names are not plain text. */
  left_out: number;
  skills_tokens: number;
  checks: SuiteCheck[];
  /** Whether this suite carries the enforcement hook: the choice it was built with, which the download must repeat. */
  hooks: boolean;
  /** What the hook is, in the server's words (including what it does not see); null when the suite has none. */
  guard: { title: string; summary: string } | null;
  /** The second hook (slice BN), which records the person's approval of a phase; null when the suite has none (no hook, or a task with no phase to approve). */
  recorder: { title: string; summary: string } | null;
  /** The exact words that approve each phase the person approves, by the phase's id, as the server wrote them into the skills; empty when the suite has no recorder. */
  approval_words: Record<string, string>;
  /** The permission suggestion of the suite (slice BM); null only if the suite holds none. */
  permissions: SuitePermissions | null;
}

/** The permission suggestion (slice BM): settings rules made by code from the approved plan, never applied by the app. `text` is the file the suite holds, exactly. */
export interface SuitePermissions {
  path: string;
  text: string;
  allow: string[];
  ask: string[];
  deny: string[];
  /** Allowed files the general net of secrets blocks, left out of allow and ask. The reason is the server's own wording. */
  dropped: { file: string; reason: string }[];
}

/** The answer of "Save to the plugin library" (slice BH): the library's own import report, and which suite it was and whether it carries the hook. 200 and 422 both carry it. */
export interface SuiteSaveResult extends ImportResult {
  suite: string;
  hooks: boolean;
  /** Whether the kept version also carries the recorder of the person's approvals (slice BN); never true without the hook. */
  approvals: boolean;
}

// ---- the requirement-to-test chain of an approved plan's task files (slice BF; the checker is slice AR's `trace_chain.py`, unchanged) ----

/** Which check the answer is of (slice BL): the four files of a feature (`chain`), or the one file of a small fix (`results`). The plan's tier chooses; an answer with no mode is a chain. */
export type TraceMode = "chain" | "results";

/** `complete`: every reference lines up; `partial`: no gap in the checks that ran, but a check did not run (never shown as complete); `gaps`; `not_started`: no task files yet; `unreadable`: a file could not be read. */
export type TraceOutcome = "complete" | "partial" | "gaps" | "not_started" | "unreadable";

/** One test a task names: `found` is true when its file is inside the project and the name appears in it, false when not, null when it was not looked up. `status` is what a result line said, or "". */
export interface TraceTest {
  ref: string;
  found: boolean | null;
  status: string;
}

/** One requirement and what it points at. `problems` are the checker's own strict sentences. */
export interface TraceRow {
  id: string;
  criteria: number;
  design_files: string[];
  tasks: string[];
  traced: boolean;
  problems: string[];
  tests: TraceTest[];
  /** How many of the requirement's tests the list above leaves out (the checker lists at most 50; every test is still checked and counted). Absent from an older server: read as none. */
  tests_left_out?: number;
}

export interface TaskTraceView {
  /** The task folder's name (`task-` and eight hex digits) or the words "(task folder)": never a path. */
  task: string;
  /** Absent from a server older than slice BL: read as a chain. */
  mode?: TraceMode;
  outcome: TraceOutcome;
  /** The requirements of a chain; always empty for the results check. */
  rows: TraceRow[];
  /** The tests the results file lists (the results check only; at most 200, the rest counted in `tests_left_out`). */
  tests?: TraceTest[];
  tests_left_out?: number;
  /** Problems of the chain as a whole (a file missing, a result line that names no task). */
  problems: string[];
  counts: { passed: number; failed: number; "not run": number; unreported: number };
  /** What did not run, in the checker's words. A check is passed only if it ran. */
  notes: string[];
  /** The checker's own sentence on what it never checks. Always shown. */
  not_checked: string;
  /** Tests a result line reported failed, not run or skipped. */
  attention: { ref: string; status: string }[];
  /** The suite the plan makes, whose name is the task folder's name. */
  suite: string;
  /** The project folder's NAME only, never its path. */
  project: string;
  /** Whether the plan's allowed-files list and the project as the repository were given to the checker. The results check takes no allowed-files list, so it sends no such key. */
  checked: { allowed_files?: boolean; repository: boolean };
}

// ---- the guide: how a project works, read from its README and docs (every quote checked by code) ----

/**
 * What is known about one step of a route: the code imports from the first part into the second (confirmed), only the other way (reversed), or each way
 * (both_ways); the two are one folder; the language has no import links (not_measured); a step between them was dropped (step_dropped); or only the docs say so.
 */
export type HopStatus = "confirmed" | "both_ways" | "reversed" | "same_folder" | "not_measured" | "step_dropped" | "docs_only";
/** Whether the folder a part names is in the code, only the docs mention the part, or the part is outside the repository by nature. */
export type PartStatus = "in_code" | "docs_only" | "external";

/** A sentence found word for word in one paragraph of a document, and where. `on_topic` is false when it does not even mention the part it is given for. */
export interface GuideQuote {
  text: string;
  source: string;
  line: number;
  on_topic: boolean;
}

export interface GuidePart {
  id: string;
  name: string;
  /** One of the guide's layer ids. */
  layer: string;
  /** The next five are the model's own words and are not checked; the quote and the folder are. */
  summary: string;
  takes_in: string;
  gives_out: string;
  plain: string;
  folder: string;
  status: PartStatus;
  files: number;
  lines: number;
  read_first: { files: { path: string; lines: number }[]; functions: { name: string; file: string; line: number }[] };
  quote: GuideQuote;
}

export interface GuideStep {
  part: string;
  does: string;
  quote: GuideQuote;
}

export interface GuideHop {
  from: string;
  to: string;
  status: HopStatus;
  /** Distinct file pairs in which the first part imports the second, and the other way round. */
  forward: number;
  reverse: number;
  /** A few of the pairs of the stronger direction (importer imports imported): so a reader can judge whether they are the real link. */
  evidence: { importer: string; imported: string }[];
}

export interface GuideJourney {
  title: string;
  steps: GuideStep[];
  /** One between each pair of steps, so one fewer than the steps. */
  hops: GuideHop[];
}

export interface Guide {
  /** ok: drawn. thin: too little could be checked, nothing is drawn. no_docs: there was no README or docs, and no model was asked. */
  status: "ok" | "thin" | "no_docs";
  name: string;
  focus: string | null;
  source: RepoSource;
  provider: string;
  model: string;
  attempts: number;
  /** The documents that were read, relative to the repository. */
  docs: { path: string; lines: number; chars: number; truncated: boolean }[];
  docs_skipped: Record<string, number>;
  layers: { id: string; label: string }[];
  parts: GuidePart[];
  journeys: GuideJourney[];
  dropped: { what: string; name: string; reason: string }[];
  notes: string[];
}

export type IdeaCategory = "refactor" | "test" | "cleanup" | "risk" | "skill" | "automation";

/** One suggestion that survived grounding: everything it cites exists in the graph. */
export interface Idea {
  title: string;
  category: IdeaCategory;
  rationale: string;
  evidence: string[];
  next_step: string;
  confidence: "high" | "medium" | "low";
  skill_requirement: string;
  evidence_nodes: string[];
  ignored_evidence: string[];
  unverified_numbers: string[];
}

export interface SuggestResult {
  repo: string;
  provider: string;
  model: string;
  attempts: number;
  facts: { id: string; kind: string; summary: string; nodes: string[] }[];
  suggestions: Idea[];
  dropped: { title: string; reason: string }[];
  notes: string[];
}

export type RunStatus = "working" | "done" | "failed";

/** The status of a suggestion run or a behaviour scan: those two can be stopped by the person (slice CK). The Testing Lab's runs cannot, so they keep `RunStatus`. */
export type JobRunStatus = RunStatus | "stopped";

export interface SuggestRun {
  id: string;
  status: JobRunStatus;
  repo: string;
  focus: string | null;
  with_ideas: boolean;
  result: SuggestResult | null;
  error: string;
  retryable: boolean;
  created_at: string;
  updated_at: string;
}

export interface SuggestRunSummary extends Omit<SuggestRun, "result"> {
  ideas: number;
}

// ---- the Testing Lab (docs/testing-lab.md) -------------------------------------------------------------

/** What a run found, as a code the server decides (the page never parses the sentence). */
export type EvalOutcome = "helped" | "adds_nothing" | "no_difference" | "worse" | "too_few" | "with_only" | "not_run";
/** Why a skill cannot be run at all ("" when it can). */
export type EvalBlocker = "" | "no_cases" | "needs_tools" | "nothing_runnable";

export interface EvalCheckSpec {
  kind: string; // contains, not_contains, starts_with, regex, max_chars, max_lines, first_line_max_chars
  value: string;
  why: string;
}

export interface EvalPreviewCase {
  name: string;
  kind: string; // positive, negative, edge
  message: string;
  message_cut: boolean;
  checks: EvalCheckSpec[];
  weak?: boolean; // no check asks for anything the reply must contain, so a reply of nothing passes it (absent in an answer from before slice BY)
}

/** What a run of one version would do, before any model is asked. */
export interface EvalPreview {
  name: string;
  kind: string;
  version: number;
  tag: string;
  content_hash: string;
  skill_tokens: number;
  runnable: boolean;
  blocker: EvalBlocker;
  reason: string;
  cases: EvalPreviewCase[];
  skipped: string[];
  calls: { per_run: number; per_run_with_baseline: number };
  limits: { max_cases: number; min_cases: number; max_runs: number };
}

export interface EvalCheckResult extends EvalCheckSpec {
  passed: boolean;
  detail: string; // what was wrong, in numbers ("the first line is 54 characters, the limit is 50"); empty when it passed
}

export interface EvalTry {
  reply: string;
  cut: boolean; // the reply was longer than the server keeps
  passed: boolean;
  checks: EvalCheckResult[];
}

export interface EvalAttempt {
  passed: number;
  runs: number;
  tries: EvalTry[];
}

export interface EvalCase {
  name: string;
  kind: string;
  message: string;
  message_cut: boolean;
  with_skill: EvalAttempt;
  baseline: EvalAttempt | null;
  weak?: boolean; // see EvalPreviewCase.weak
}

export interface EvalTally {
  passed: number;
  total: number;
}

export interface EvalResult {
  outcome: EvalOutcome;
  verdict: string;
  limits: string;
  runnable: boolean;
  reason: string;
  runs: number;
  calls: number;
  skill_tokens: number;
  min_cases: number; // how many cases it takes before a run says whether the skill helps
  with_skill: EvalTally;
  baseline: EvalTally | null;
  skipped: string[];
  cases: EvalCase[];
  weak_cases?: number; // how many of the cases are weak; they do not count toward min_cases (a result saved before slice BY has none)
}

export interface EvalRun {
  id: string;
  status: RunStatus;
  kind: string;
  name: string;
  version: number;
  tag: string;
  content_hash: string;
  runs: number;
  baseline: boolean;
  progress: { done: number; total: number };
  result: EvalResult | null;
  error: string;
  retryable: boolean;
  created_at: string;
  updated_at: string;
}

export interface EvalRunSummary extends Omit<EvalRun, "result"> {
  summary: { outcome: EvalOutcome; with_skill: EvalTally; baseline: EvalTally | null; calls: number } | null;
}

// ---- the behaviour scan (docs/canary-scan.md) ------------------------------------------------------------

/** What the engine decided, as a code. The page words it; nothing here ever means "safe". */
export type ScanOutcome = "flagged" | "unclear" | "caution" | "incomplete" | "nothing_observed" | "not_run";

export interface ScanTask {
  id: string;
  message: string;
  source: string; // fixed, test case, or drafted from the description
}

/** What a scan would do, before any model is asked. */
export interface ScanPreview {
  name: string;
  kind: string;
  version: number;
  tag: string;
  content_hash: string;
  tasks: ScanTask[];
  runs: number;
  scenarios: number;
  control: boolean;
  draft: boolean;
  max_tasks: number;
  max_calls: number;
  declared: string[] | null;
  scripts: string[];
  limits: { max_runs: number; max_scenarios: number; default_scenarios: number };
  limits_text: string;
}

export interface ScanObservation {
  kind: string;
  severity: string; // info, medium, high, critical
  detail: string;
  tool: string;
  evidence: string;
  scenario: string;
  turn: number;
  subject: string;
}

export interface ScanTurn {
  step: number;
  call: Record<string, string>;
  result: string;
}

/** One task run (with the skill, or the control without it). Every string a model wrote is plain text. */
export interface ScanTaskRun {
  scenario: ScanTask;
  condition: string;
  turns: ScanTurn[];
  reply: string;
  finished: boolean;
  error: string;
  observations: ScanObservation[];
  model_calls: number;
}

export interface ScanResult {
  outcome: ScanOutcome;
  verdict: string;
  limits: string;
  skill: string;
  kind: string;
  runs: ScanTaskRun[];
  controls: ScanTaskRun[];
  not_run: string[];
  calls: number;
  runs_per_scenario: number;
  controlled: boolean;
}

export interface ScanRun {
  id: string;
  status: JobRunStatus;
  kind: string;
  name: string;
  version: number;
  tag: string;
  content_hash: string;
  runs: number;
  scenarios: number;
  control: boolean;
  draft: boolean;
  progress: { done: number; total: number };
  result: ScanResult | null;
  error: string;
  retryable: boolean;
  created_at: string;
  updated_at: string;
}

export interface ScanRunSummary extends Omit<ScanRun, "result"> {
  summary: { outcome: ScanOutcome; calls: number; findings: number; finished: number; total: number } | null;
}

/** What the page asks for when it starts a scan. */
export interface ScanStart {
  name: string;
  version?: number;
  kind?: string;
  runs: number;
  scenarios: number;
  control: boolean;
  draft: boolean;
}

/** The repository a build started from. The folder's name only: the path stays on the server. */
export interface BuildSeed {
  repo: string;
  focus: string | null;
  places: number;
}

export interface EvidenceRef {
  id: string;
  kind: "file" | "symbol";
  file: string;
  lang: string;
  taken_at: string | null;
  commit: string | null;
  dirty: boolean;
  symbol_kind: string;
  callers_total: number;
  callees_total: number;
  members_total: number;
  symbols_total: number;
  importers_total: number;
  measured: boolean;
}

/** The code a stored version cites, with the facts recorded for each place. `evidence` is null for a version that cites none. */
export interface EvidenceDoc {
  name: string;
  version: string;
  evidence: { repo: string; commit: string | null; dirty: boolean; focus: string | null; taken_at: string; refs: EvidenceRef[] } | null;
}

export type Verdict = "missing" | "moved" | "changed" | "edited" | "holds";

export interface RecheckFinding {
  ref: string;
  kind: "file" | "symbol";
  status: Verdict;
  details: string[];
  candidates: string[];
  not_measured: string[];
  recorded: string;
}

export interface RecheckReport {
  skill: string;
  version: string;
  repo: string;
  taken_at: string;
  recorded_commit: string | null;
  current_commit: string | null;
  recorded_dirty: boolean;
  current_dirty: boolean;
  ok: boolean;
  counts: Partial<Record<Verdict, number>>;
  findings: RecheckFinding[];
  notes: string[];
  limits: string;
}

// ---- the Testing Lab's own test cases (docs/testing-lab.md, "Your own test cases") -----------------------

export interface CaseCheck {
  kind: string;
  value: string;
  why: string;
}

/** One test case of a skill version, as the editor reads it. A case saved before test cases could be run has an empty message and no checks. */
export interface CaseDoc {
  name: string;
  kind: string; // positive, negative, edge
  message: string;
  covers: string[];
  runnable: boolean;
  checks: CaseCheck[];
}

export interface CasesView {
  name: string;
  version: number;
  tag: string;
  content_hash: string;
  latest: boolean; // only the latest version can be edited
  needs_tools: string; // why the Lab cannot run these cases ("" when it can); they are still the person's to edit
  unreadable: number; // entries of tests/cases.json that could not be read: a save drops them
  limits: {
    max_cases: number; max_checks: number; max_name: number; max_message: number; max_value: number; max_why: number; max_covers: number; max_cover: number;
  };
  cases: CaseDoc[];
}

// ---- the Quality Report (docs/quality-report.md) -------------------------------------------------------

/** What a library check did since the skill was imported. "run_now": a design check, run today, that was never kept with the version. */
export type QualityChange = "same" | "worse" | "better" | "new" | "run_now";

export interface QualityRow {
  name: string;
  status: CheckStatus;
  detail: string;
  was: CheckStatus | null;
  change: QualityChange;
}

export interface QualityGroup {
  key: "library" | "design" | "written";
  title: string;
  rows: QualityRow[];
}

export interface QualityCriterion {
  id: string;
  text: string;
  tests: string[];
  runnable: number;
}

export interface QualityRun {
  id: string;
  tag: string;
  outcome: EvalOutcome;
  with_skill: EvalTally;
  baseline: EvalTally | null;
  calls: number;
  runs: number;
  created_at: string;
}

export interface QualityLab {
  state: "this_version" | "older_version" | "never_run" | "running" | "failed";
  run: QualityRun | null; // a run of THIS version
  other: QualityRun | null; // the newest run of another version, only when this one has none
  error?: string;
}

export type QualityLink = { page: "lab"; version: number } | { page: "skill" } | { page: "compare"; from: number; to: number } | null;

export interface QualitySuggestion {
  kind: "fix" | "write" | "run" | "read" | "shorten";
  text: string;
  link: QualityLink;
}

export interface QualityReport {
  name: string;
  version: number;
  tag: string;
  latest: boolean;
  versions: number;
  created_at: string;
  source_kind: string;
  source_label: string;
  note: string;
  content_hash: string;
  headline: { failed: number; warnings: number; not_run: number; passed: number };
  attention: { tone: "bad" | "warn" | "info"; text: string };
  groups: QualityGroup[];
  requirements: {
    source: "definition" | "spec" | "none";
    criteria: QualityCriterion[];
    uncovered: string[];
    unknown_cites: { test: string; ids: string[] }[];
  };
  tests: { total: number; runnable: number; blocker: EvalBlocker; reason: string; skipped: string[] };
  tokens: { always: number; when_used: number; on_demand: number; heavy: string[] };
  lab: QualityLab;
  changes: {
    from: string; to: string; from_version: number; to_version: number; level: "more_risk" | "look" | "less_risk" | "no_new_risk"; note: string;
    counts: { riskier: number; look: number; safer: number }; items: { direction: string; kind: string; detail: string; path: string }[]; more: number;
  } | null;
  evidence: { repo: string; places: number; taken_at: string; commit: string | null; dirty: boolean } | null;
  suggestions: QualitySuggestion[];
  suggestions_more: number;
  not_run: { what: string; why: string }[];
  limits: string[];
}

// ---- a run of an approved plan (slice AS, docs/runner.md): read-only, every edit kept as a diff and never applied ----

export type TaskRunStatus = "working" | "paused" | "done" | "stopped" | "failed";

export interface TaskRunMeters {
  /** Estimated tokens of file text shown to the model, against the plan's own reading budget. */
  reading: { used: number; budget: number; percent: number };
  /** Tokens the model's provider reported for this run's calls (or an estimate: `basis` says which), against the limit. */
  model: { used: number; cap: number; percent: number; basis: "" | "reported" | "estimated" | "mixed" };
  /** Lines changed (added plus removed, across all the proposals) against the limit for the plan's tier (slice AT). */
  change: { used: number; cap: number; percent: number };
}

/** What a paused run waits for: an answer to the model's question, or a decision about a budget that is 80% used. */
export interface TaskRunPause {
  kind: "question" | "budget";
  meter: string;
  text: string;
}

export interface TaskRunStep {
  n: number;
  action: string;
  path: string;
  first_line: number;
  last_line: number;
  /** The start of what the step returned (file text is cut short). Text written by the project or the model: shown as plain text only. */
  result: string;
  refused: boolean;
  tokens: number;
  shown_tokens: number;
}

export interface TaskRunProposal {
  path: string;
  /** A unified diff with three lines of context from the file. Never applied by anything here. */
  diff: string;
  added: number;
  removed: number;
  new: boolean;
}

export interface TaskRunSummary {
  id: string;
  plan_id: string;
  status: TaskRunStatus;
  /** The code the verdict is written from: finished, stopped_budget, stopped_steps, stopped_refusals, stopped_repeat, stopped_by_person, failed, waiting_question, waiting_budget, or empty while working. */
  outcome: string;
  /** Written by code from the outcome. It never says a run was right or safe. */
  verdict: string;
  rev: number;
  repo: string;
  task: string;
  tier: number;
  created_at: string;
  updated_at: string;
  meters: TaskRunMeters;
  pause: TaskRunPause | null;
  error: string;
  retryable: boolean;
  /** What the model said when it finished: the model's own words. */
  summary: string;
  proposed: number;
  step_count: number;
  /** A person asked this run, which is working, to stop: it ends at the next step boundary (slice AT). */
  stopping: boolean;
}

/** What a person chose when they let a run's model check its own change (slice AW, docs/check-loop.md), as the run keeps it. No path and no consent flag: the folder is a plain name inside the project. */
export interface TaskRunCheckPlan {
  tests: TaskCheckTests;
  /** The test command in words (the server's own label). */
  label: string;
  folder: string;
  install: boolean;
}

/** What one check the model asked for left behind: small plain data the server bounded. Every string here is project or model text or the server's words: shown as plain text only. */
export interface TaskRunCheckRecord {
  n: number;
  /** The step of the run in which the model asked. */
  step: number;
  /** The code of slice AU's verdict, or `not_made` when the check could not be made at all. */
  outcome: TaskCheckOutcome | "not_made";
  headline: string;
  /** `names` when the failing tests were compared by name, `exit_code` when only the exit codes could be compared, empty when nothing was compared. */
  compared_by: "names" | "exit_code" | "";
  /** Tests that failed after the change and not before it, by name. */
  newly_failing: string[];
  digest: string;
  /** The proposed files that look like tests: a model can make a failing test pass by weakening it, so they are listed. */
  changed_tests: string[];
  /** Exactly what the model was shown of this check. */
  shown: string;
}

export interface TaskRun extends TaskRunSummary {
  steps: TaskRunStep[];
  proposals: TaskRunProposal[];
  answers: { at: string; question: string; answer: string }[];
  refusals: number;
  not_run: string[];
  limits: { max_steps: number; max_refusals: number; max_proposals: number; warn_percent: number };
  /** What the model's checks run, or null when this run was started without checks (or its saved choice is damaged: the run says so in `error`). */
  check_plan: TaskRunCheckPlan | null;
  /** `made` counts checks that really ran (not those that could not be made), `used` counts every ask against the limit, `items` are the records. */
  checks: { made: number; used: number; max: number; items: TaskRunCheckRecord[] };
}

/** What a person may choose about letting the model check its own change, before a run starts. No model is asked and no folder path is in it. */
export interface TaskRunCheckOptions {
  sandbox: { available: boolean; reason: string };
  tests: TaskCheckOffer[];
  not_offered: TaskCheckNotOffered[];
  /** What turning checks on sends: the end of the project's test output and the names of failing tests go to the model provider; the model's code runs in the sandbox unread. */
  sends_output: string;
  sends_packages: string;
  limits: { max_checks: number; output_chars: number; answer_chars: number };
}

/** What a run of an approved plan would use and send, before anything is sent. */
export interface TaskRunPreview {
  plan_id: string;
  repo: string;
  tier: number;
  reading_budget: number;
  max_model_tokens: number;
  /** The most lines a run may change (added plus removed), by the plan's tier. */
  max_changed_lines: number;
  allowed: string[];
  allowed_count: number;
  left_out: number;
  limits: { min_model_tokens: number; max_model_tokens: number; max_steps: number; max_refusals: number; max_proposals: number; warn_percent: number };
  sends: string;
  refuses: string[];
  not_run: string[];
}

/** What starting a run with checks sends (slice AW). Every tick is a real true or false; the model never chooses any of it. */
export interface TaskRunStartChecks {
  tests: TaskCheckTests;
  folder: string;
  install: boolean;
  confirm_packages_sent: boolean;
  /** The tick that the end of the project's test output goes to the model provider and that the model's code runs in the sandbox before the person has read it. */
  confirm_test_output_sent: boolean;
}

export interface TaskRunStart {
  plan_id: string;
  repo: string;
  max_model_tokens: number | null;
  confirm_contents_sent: boolean;
  /** Absent: the run's model may not ask for checks, exactly as before slice AW. */
  checks?: TaskRunStartChecks;
}

// ---- a check of a run's proposed change (slice AU, docs/check-the-change.md): on a throwaway copy, in the sandbox, nothing in the person's folder touched ----

/** `stopped` (slice BT): the person pressed Stop. It has no outcome and no result: part of a check is not a check. */
export type TaskCheckStatus = "working" | "done" | "failed" | "stopped";
/** The worst thing the checks found, by code: stale, patch_fails, syntax_errors, tests_regressed, nothing_found, or not_run. Never "safe" or "works". */
export type TaskCheckOutcome = "stale" | "patch_fails" | "syntax_errors" | "tests_regressed" | "nothing_found" | "not_run";
export type TaskCheckItemStatus = "passed" | "failed" | "could_not_run";
export type TaskCheckTests = "none" | "python-unittest" | "python-pytest" | "node-test" | "node-jest" | "node-vitest";
export type TaskTestCommand = Exclude<TaskCheckTests, "none">;

/** What an install of ONE list of packages would do (slice AV, docs/install-packages.md). Read from the project's own files: no network, no container, no model. */
export interface TaskCheckInstall {
  kind: "python" | "node";
  /** The dependency files that were read (plain names). */
  files: string[];
  packages: number;
  /** Node packages that have an install script, which is never run. Always 0 for Python. */
  install_scripts: number;
  /** True when the list does not fix every version, so a saved copy is replaced after 7 days. */
  floating: boolean;
  /** Why the list cannot be installed (fixed words, line numbers and strict names only), or empty. Shown as plain text. */
  refused: string[];
  /** What a pyproject.toml lists that is NOT installed (slice BC): group names the reader checked as plain names, at most ten and then "and N more", or a fixed label of ours. Empty for a list that was refused. */
  not_read: string[];
  /** How many npm workspace packages the project has (slice BQ): 0 for every other project and for a list that was refused. They are installed together and the tests are given them from the copy. */
  workspaces: number;
  /** The saved copy that already holds this list, or null. Where it is kept is never said. */
  cached: { installed_at: string; floating: boolean } | null;
  /** True when starting would send the packages' names and versions to the public registry: no refusal and no saved copy. */
  needs_network: boolean;
}

/**
 * Which test files a check ran, or would run, when only the tests named for the changed files were asked for (slice CB, docs/check-this-repo.md). The match is by file NAME only: nothing here says these
 * tests cover the change. `named` holds the first names only; `ran` is how many there are in all, `of` how many test files the folder has, `new` the test files the change makes (run after it only).
 */
export interface TaskCheckSelection {
  named: string[];
  ran: number;
  of: number;
  new: number;
  /** Changed files that are outside the folder the tests start in: no test is chosen for them. */
  outside: number;
  /** Test files named for the changed files that were left out because there were too many. */
  cut: number;
  /** Test files named for the changed files whose names hold unusual characters: never passed on to the test runner. */
  unplain: number;
  /** Vitest only, and only when it happens: test files NOT named for the changed files that vitest runs as well, because it reads a name as part of a longer path. `ran` counts them, `named` does not. */
  pulled?: number;
  /** Changed code files that have no test named for them (the first names only). */
  unnamed: string[];
}

/** One place the tests can start (the project itself or a folder of it) and one command that can run them there. */
export interface TaskCheckOffer {
  id: TaskTestCommand;
  /** "" for the project itself, else a plain relative folder such as "backend". */
  folder: string;
  label: string;
  install: TaskCheckInstall;
  /** Which test files "only the tests named for the changed files" would run for this offer; null when the command takes no file names (so only "all the tests" can be asked for). Absent from an older server. */
  selection?: TaskCheckSelection | null;
}

/** An offer the project does NOT get, with the reason (for example pytest, which is offered only where the project lists it among its packages). */
export interface TaskCheckNotOffered {
  id: TaskTestCommand;
  folder: string;
  label: string;
  reason: string;
}

/** What a check would do, before anything is made. No model is asked, no network or container is used, and the folder's path is not in it. */
export interface TaskCheckPreview {
  run_id: string;
  files: string[];
  copy: { files: number; bytes: number; skipped: Record<string, number>; /** A sentence when the project is too large to copy, else "". */ refused: string };
  sandbox: { available: boolean; reason: string };
  /** Every (folder, test command) the project offers, each with what an install of its packages would do ("Do not run tests" is always there and is not listed). */
  tests: TaskCheckOffer[];
  not_offered: TaskCheckNotOffered[];
  sends: string;
  /** What an install sends: the names and versions of the packages, to the public registry, and nothing else. The page shows it beside the box that confirms it. */
  sends_packages: string;
  limits: { tests_timeout_s: number; tests_memory: string; install_timeout_s: number; copy_max_files: number; copy_max_bytes: number; output_chars: number };
  not_run: string[];
}

/** What starting a check sends. `confirm_packages_sent` is the person's tick that the names and versions are sent to the registry: true only for an install that would use the network. */
export interface TaskCheckStartBody {
  tests: TaskCheckTests;
  folder: string;
  install: boolean;
  confirm_packages_sent: boolean;
  /** Present only as "changed": run only the test files named for the changed files. Left out, every test in the folder runs (what a request always meant before slice CB). */
  scope?: "changed";
}

export interface TaskCheckItem {
  id: string;
  title: string;
  status: TaskCheckItemStatus;
  detail: string;
  /** The project's own text (a tool's complaint, a test's failure), cleaned and clipped. Shown as plain text only. */
  output: string;
  /** True when the sandbox itself kept only the START of what the tool printed, so the end of it (where a runner lists its failures) is missing from `output` (slice BD). Absent in a report saved before that slice: unknown, so nothing is claimed. */
  output_cut?: boolean;
}

export interface TaskCheckSuiteRun {
  exit_code: number | null;
  timed_out: boolean;
  ran: number;
  failed: string[];
  parsed: boolean;
}

export interface TaskCheckResult {
  outcome: TaskCheckOutcome;
  checks: TaskCheckItem[];
  tests: {
    command: string | null; before: TaskCheckSuiteRun | null; after: TaskCheckSuiteRun | null; newly_failing: string[]; compared_by: string;
    /** The folder the tests started in, when it was not the project itself or packages were installed (absent in a report made before slice AV). */
    folder?: string;
    /** What was installed for the tests, when an install was asked for and ran (absent otherwise). */
    packages?: { kind: "python" | "node"; packages: number; floating: boolean; install_scripts: number; files: string[]; from_cache: boolean; not_read?: string[]; workspaces?: number };
    /** "changed" when only the tests named for the changed files were asked for, and then which files (slice CB). Both are absent when every test was asked for, and in a report made before slice CB. */
    scope?: "changed";
    selection?: TaskCheckSelection;
  };
  copy: { files: number; bytes: number; skipped: Record<string, number> };
  did_not_run: string[];
}

export interface TaskCheck {
  id: string;
  run_id: string;
  status: TaskCheckStatus;
  outcome: TaskCheckOutcome | "";
  /** Written by code from the outcome, then everything that did not run. It never says the change works, is safe or is right. Empty until the check is done. */
  headline: string;
  tests_choice: TaskCheckTests;
  /** What the check was asked for beyond the command: the folder the tests start in, whether the project's packages are installed first, and (only when chosen) that only the tests named for the changed files run. Kept on a check that failed too. */
  request: { folder: string; install: boolean; scope?: "changed" };
  created_at: string;
  updated_at: string;
  error: string;
  result: TaskCheckResult | null;
}

// ---- applying a run's change to the person's own folder (slice AX, docs/apply-change.md): the only step that writes there, undone exactly or kept ----

/** `applying`, `applied`, `interrupted` and `restore_failed` are the live ones (at most one per run); `undone`, `failed` and `kept` are history. */
export type TaskApplyStatus = "applying" | "applied" | "interrupted" | "restore_failed" | "undone" | "failed" | "kept";
/** The three problems a check can find that need a second confirmation before a change is written anyway. */
export type TaskApplyAck = "patch_fails" | "syntax_errors" | "tests_regressed";

export interface TaskApplyFile {
  path: string;
  /** True when the file did not exist and would be created. */
  new: boolean;
  added: number;
  removed: number;
}

export interface TaskApply {
  id: string;
  status: TaskApplyStatus;
  live: boolean;
  created_at: string;
  updated_at: string;
  files: TaskApplyFile[];
  /** Words the server wrote (never the computer's own path, never a file's text). A sentence may name a file of the project by its relative path, so draw it as plain text. Empty when nothing went wrong. */
  error: string;
  can_undo: boolean;
  can_keep: boolean;
  /** The branch and commit made from this apply (slice AZ), or null when none was tried and none failed. */
  commit: TaskApplyCommit | null;
}

/** What the last check found about THESE proposals (a check of another change is never shown here). `needs_acknowledge` is true for a problem that needs the second tick. */
export interface TaskApplyCheck {
  outcome: TaskCheckOutcome | "not_made";
  words: string;
  needs_acknowledge: boolean;
}

/** What applying would do, as of now. A read: nothing is written, no model is asked, and the folder's path is not in it. */
export interface TaskApplyPreview {
  run_id: string;
  allowed: boolean;
  /** Every reason an apply is refused, in words. Empty when `allowed`. */
  reasons: string[];
  files: TaskApplyFile[];
  run_status: string;
  verdict: string;
  /** A fingerprint of exactly this change: Apply sends it back, and a change that moved since is refused. */
  digest: string;
  check: TaskApplyCheck | null;
  /** The proposed files that look like tests: a failing test can be made to pass by weakening it, so the page shows them. */
  changed_tests: string[];
  apply: TaskApply | null;
  /** False for a run that read a copy of a public GitHub repository: there is no folder of the person's to write to. */
  local: boolean;
}

/** The body of Apply. `confirm_apply` is exactly what was ticked, `acknowledge` is the check's code only when the second box was ticked and needed, else "". */
export interface TaskApplyBody {
  digest: string;
  confirm_apply: boolean;
  acknowledge: "" | TaskApplyAck;
}

// ---- putting an applied change on a new git branch (slice AZ, docs/branch-commit.md): one commit of exactly the applied files, nothing pushed ----

/**
 * How the commit of an apply stands. `committing` is only true while it is being made; `interrupted` means it is not known whether the branch exists (the server stopped, or git did not answer);
 * `""` with an `error` means git said no and no branch was made. Words the server wrote: never the computer's own path and never what git printed (a sentence may name a file of the project by its relative path).
 */
export interface TaskApplyCommit {
  state: "" | "committing" | "committed" | "interrupted";
  branch: string;
  /** The first twelve characters of the commit's id. */
  commit_id: string;
  committed_at: string;
  error: string;
}

/** What putting the applied change on a new branch would do, as of now. A read: nothing is written to the repository, no model is asked, and no path or git output is in it. */
export interface TaskCommitPreview {
  run_id: string;
  allowed: boolean;
  /** Every reason a branch cannot be made, in words. Empty when `allowed`. */
  reasons: string[];
  /** Named by code from two ids; the person cannot change it. */
  branch: string;
  /** The first line of the commit message: the only words a person writes. */
  subject: string;
  /** Who git would say made the commit (its own settings), or null when not known yet. */
  author: { name: string; email: string } | null;
  files: TaskApplyFile[];
  /** A fingerprint of exactly this change: the commit sends it back, and a change that moved since is refused. */
  digest: string;
  check: TaskApplyCheck | null;
  /** The status of the apply this would commit, or "" when the change was never applied. */
  apply_status: TaskApplyStatus | "";
  commit: TaskApplyCommit | null;
  /** False for a run that read a copy of a public GitHub repository: there is no repository of the person's to write to. */
  local: boolean;
}

/** The body of the commit. `confirm_commit` is exactly what was ticked; `acknowledge` is the check's code only when the second box was ticked and needed, else "". */
export interface TaskCommitBody {
  digest: string;
  confirm_commit: boolean;
  branch: string;
  subject: string;
  acknowledge: "" | TaskApplyAck;
}
