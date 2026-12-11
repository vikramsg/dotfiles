// What git says changed, and what each scope compares with. No Herdr calls here: main.js runs
// git with these arguments and reads its output with these parsers.
//
// Scope, what the panel lists:
//   { kind: "uncommitted" }   the working tree, untracked files included, against HEAD
//   { kind: "branch" }        the working tree, untracked files included, against the merge
//                             base of HEAD and the worktree's base branch
// Base, the branch a worktree compares with in the branch scope:
//   { kind: "automatic" }     the branch `leaf diff --branch` picks (automaticBase)
//   { kind: "chosen", ref }   a local branch picked in the base picker
// ChangedFile: { path, status: "A" | "M" | "D" | "U" }, path relative to the repository's top.

// Reads write nothing under .git (no index refresh or lock, no fsmonitor cookie), as the
// shipped changes panel's do: the folder watch would see it, and every refresh would start
// the next one.
export const READ = ["--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "diff.autoRefreshIndex=false"];

export const STATUS_ARGS = [...READ, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"];
export const UNTRACKED_ARGS = [...READ, "ls-files", "--others", "--exclude-standard", "-z"];
export const BRANCHES_ARGS = ["for-each-ref", "--format=%(refname:short)", "refs/heads/"];
export const ORIGIN_HEAD_ARGS = ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"];
export const nameStatusArgs = (mergeBase) => [...READ, "diff", "--name-status", "-z", "--no-renames", mergeBase];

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
// scope, against HEAD's merge base with `base` in the branch scope.
export function sidebarDiff(root, file, scope, base) {
  const path = `${root.endsWith("/") ? root : `${root}/`}${file.path}`;
  return `app-sidebar.diff:${scope.kind === "branch" && base ? `${base}:` : ""}${path}`;
}

// The key a worktree's chosen base is kept under in the app's shared state.
export const worktreeKey = (on, root) => `${on ?? ""}:${root}`;
