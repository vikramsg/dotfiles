// What git says changed, and what each scope compares with. No Herdr calls here: main.js runs
// git with these arguments and reads its output with these parsers.
//
// Scope, what the panel lists:
//   { kind: "uncommitted" }   the working tree, untracked files included, against HEAD
//   { kind: "branch" }        the working tree, untracked files included, against the merge
//                             base of HEAD and the worktree's base branch
//   { kind: "commit", on, root, commit }
//                             one commit's changes, a merge's against its first parent, in the
//                             repository at `root` on machine `on` (null: this Mac)
// Base, the branch a worktree compares with in the branch scope:
//   { kind: "automatic" }     the branch `leaf diff --branch` picks (automaticBase)
//   { kind: "chosen", ref }   a local branch picked in the base picker
// Commit: { sha, short, subject }, a commit `git log` listed.
// ChangedFile: { path, status: "A" | "M" | "D" | "U" }, path relative to the repository's top.

// Reads write nothing under .git (no index refresh or lock, no fsmonitor cookie), as the
// shipped changes panel's do: the folder watch would see it, and every refresh would start
// the next one.
export const READ = ["--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "diff.autoRefreshIndex=false"];

export const STATUS_ARGS = [...READ, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"];
export const UNTRACKED_ARGS = [...READ, "ls-files", "--others", "--exclude-standard", "-z"];
export const BRANCHES_ARGS = [...READ, "for-each-ref", "--format=%(refname:short)", "refs/heads/"];
// The commits the commit picker offers: the latest on HEAD, one a line (see parseLog).
export const LOG_ARGS = [...READ, "log", "-n", "200", "--format=%H%x1f%h%x1f%s", "HEAD"];
export const ORIGIN_HEAD_ARGS = ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"];
export const nameStatusArgs = (mergeBase) => [...READ, "diff", "--name-status", "-z", "--no-renames", mergeBase];
// A commit's files, as parseNameStatus reads them. `-m --first-parent`: a merge's against its
// first parent, as the sidebar's diff shows it; a root commit's against nothing.
export const commitFilesArgs = (sha) => [...READ, "show", "--first-parent", "-m", "--name-status", "-z", "--no-renames", "--format=", sha];

// leaf's Repo::base looks for these, in order, after origin/HEAD.
export const FALLBACK_BASES = ["origin/main", "origin/master", "main", "master"];

// The branch `leaf diff --branch` compares with: origin/HEAD's target, else the first of
// FALLBACK_BASES that `exists`, else null.
export function automaticBase(originHead, exists) {
  if (originHead) return originHead;
  return FALLBACK_BASES.find(exists) ?? null;
}

// The ref a scope's diff is against, given the worktree's Base and the automatic one.
export function baseRef(base, automatic) {
  return base.kind === "chosen" ? base.ref : automatic;
}

// Whether the scope's files change with the working tree, so the panel watches and polls it.
// A commit never changes.
export const followsWorkingTree = (scope) => scope.kind !== "commit";

// The header's name for the scope. base: the branch scope's ref, null when there is none,
// undefined until resolved.
export function scopeLabel(scope, base) {
  if (scope.kind === "uncommitted") return "Uncommitted";
  if (scope.kind === "branch") return base ? `vs ${base}` : base === null ? "vs (no base)" : "vs …";
  return `${scope.commit.short} ${scope.commit.subject}`;
}

// LOG_ARGS' output as Commits, newest first.
export function parseLog(stdout) {
  return stdout.split("\n").filter(Boolean).map((line) => {
    const [sha, short, ...subject] = line.split("\x1f");
    return { sha, short, subject: subject.join("\x1f") };
  });
}

// The base picker's rows (picker.js): Automatic, then the local branches; `base`, the
// worktree's Base now, is the current one.
export function branchRows(branches, base) {
  const rows = [{ value: { kind: "automatic" }, label: "Automatic" }, ...branches.map((ref) => ({ value: { kind: "chosen", ref }, label: ref }))];
  return rows.map((r) => ({ ...r, current: sameBase(r.value, base) }));
}

// The commit picker's rows: each Commit as `<short> <subject>`; the one `scope` shows is current.
export function commitRows(commits, scope) {
  return commits.map((commit) => ({ value: commit, label: `${commit.short} ${commit.subject}`, current: scope.kind === "commit" && scope.commit.sha === commit.sha }));
}

export function sameBase(a, b) {
  return a.kind === b.kind && (a.kind === "automatic" || a.ref === b.ref);
}

// `git status --porcelain=v1 -z --no-renames` as ChangedFiles, in git's order.
export function parseStatus(stdout) {
  const out = [];
  for (const entry of stdout.split("\0")) {
    if (entry.length < 4) continue;
    const xy = entry.slice(0, 2);
    // Unmerged: either side U, or both added or both deleted.
    const conflict = xy.includes("U") || xy === "AA" || xy === "DD";
    const status = conflict ? "U" : xy.includes("D") ? "D" : xy === "??" || xy.includes("A") ? "A" : "M";
    out.push({ path: entry.slice(3), status });
  }
  return out;
}

// `git diff --name-status -z --no-renames` and `git ls-files --others -z` as ChangedFiles. The
// untracked files come after the tracked ones, as in `git status`.
export function parseNameStatus(diffOut, untrackedOut) {
  const out = [];
  const fields = diffOut.split("\0");
  for (let i = 0; i + 1 < fields.length; i += 2) {
    const letter = fields[i][0];
    out.push({ path: fields[i + 1], status: letter === "U" ? "U" : letter === "D" ? "D" : letter === "A" ? "A" : "M" });
  }
  for (const path of untrackedOut.split("\0")) if (path) out.push({ path, status: "A" });
  return out;
}

// The app-sidebar command that shows a ChangedFile's diff: against HEAD in the uncommitted
// scope, against HEAD's merge base with `base` in the branch scope, the commit's own in the
// commit scope.
export function sidebarDiff(root, file, scope, base) {
  const path = `${root.endsWith("/") ? root : `${root}/`}${file.path}`;
  if (scope.kind === "commit") return `app-sidebar.commit:${scope.commit.sha}:${path}`;
  return `app-sidebar.diff:${scope.kind === "branch" && base ? `${base}:` : ""}${path}`;
}

// The key a worktree's chosen base is kept under in the app's shared state.
export const worktreeKey = (on, root) => `${on ?? ""}:${root}`;
