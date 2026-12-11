// file-tree's search: the project's files as ripgrep lists them, what was typed, and which
// files match it in what order. No Herdr calls here: main.js runs the listing and shows rows.

// What was typed: { terms: the words in lower case, line, column: 1-based or null }.
// "name:12" goes to line 12, "name:12:5" to line 12, column 5.
export function parseQuery(text) {
  let words = String(text ?? "").trim(), line = null, column = null;
  const at = /^(.*?):(\d+)(?::(\d+))?:?$/.exec(words);
  if (at) {
    words = at[1];
    line = Number(at[2]) || null;
    column = at[3] && line ? Number(at[3]) || null : null;
  } else words = words.replace(/:+$/, ""); // a colon typed before its number
  const terms = words.toLowerCase().split(/\s+/).map((w) => w.replace(/^\.\//, "")).filter(Boolean);
  return { terms, line, column };
}

// How far a key in the search field moves the selected result: -1 for Up, 1 for Down, null for
// any other key and for an arrow with a modifier held (zone-nav's Cmd+Alt+Arrows, Shift's
// selection). e: a GPUI key event ({ key, modifiers }).
export function resultStep(e) {
  const m = e.modifiers ?? {};
  if (m.shift || m.control || m.alt || m.platform || m.function) return null;
  return e.key === "up" ? -1 : e.key === "down" ? 1 : null;
}

const starts = (s, i, from) => i === from || "/-_. ".includes(s[i - 1]);

// How well `term` matches the lower-case path `s` whose name starts at `b`, or -1.
function score(s, b, term) {
  if (s.startsWith(term, b)) {
    if (s.length - b === term.length) return 400;
    return s[b + term.length] === "." ? 350 : 300;
  }
  const inName = s.indexOf(term, b);
  if (inName > b) return starts(s, inName, b) ? 250 : 200;
  const inPath = s.indexOf(term);
  if (inPath >= 0) return starts(s, inPath, 0) ? 120 : 100;
  // The letters in order: closer together scores higher.
  let first = -1, at = -1;
  for (let c = 0; c < term.length; c++) {
    at = s.indexOf(term[c], at + 1);
    if (at < 0) return -1;
    if (first < 0) first = at;
  }
  return 10 + Math.max(0, 40 - (at - first + 1 - term.length));
}

// The project's files, listed once when a search opens.
export class FileIndex {
  // The most files listed, and the most rows shown.
  static MOST = 20000;
  static SHOWN = 50;

  // Run with `sh -c SCRIPT file-tree <most>` in the folder the search is for. Prints the
  // repository's top folder and the folder's path under it (both empty outside a repository),
  // then up to <most> files relative to the top (or the folder), as nvim's Find Files lists
  // them: dotfiles and git-ignored files too, but not .git or the names in
  // ~/.config/nvim/file-excludes on that machine. Exits 127 without ripgrep.
  static SCRIPT = `command -v rg >/dev/null 2>&1 || exit 127
if top=$(git rev-parse --show-toplevel 2>/dev/null); then pre=$(git rev-parse --show-prefix); cd "$top" || exit 1; else top=; pre=; fi
printf '%s\\n%s\\n' "$top" "$pre"
rg --files --hidden --no-ignore --ignore-file "$HOME/.config/nvim/file-excludes" --glob '!.git' 2>/dev/null | head -n "$1"`;

  // `stdout` from SCRIPT run in `cwd` with `most` + 1. The root keeps the terminal's spelling of
  // `cwd` where it can (git resolves links); `cut`: there were more than `most` files.
  static read(stdout, cwd, most = FileIndex.MOST) {
    const lines = stdout.split("\n");
    const top = lines[0] ?? "", under = (lines[1] ?? "").replace(/\/+$/, "");
    const root = !top || !under ? cwd : cwd.endsWith(`/${under}`) ? cwd.slice(0, -under.length - 1) : top;
    const paths = lines.slice(2).filter(Boolean);
    const cut = paths.length > most;
    if (cut) paths.length = most;
    return new FileIndex(root, paths, cut);
  }

  constructor(root, paths, cut) {
    this.root = root;
    this.paths = paths;
    this.cut = cut;
    this.lower = paths.map((p) => p.toLowerCase().replaceAll("\n", " "));
    this.base = this.lower.map((p) => p.lastIndexOf("/") + 1);
    // Every path in one text, a path a line, and where each line starts: see rank().
    this.blob = this.lower.join("\n");
    this.starts = [];
    for (let i = 0, at = 0; i < this.lower.length; at += this.lower[i].length + 1, i++) this.starts.push(at);
  }

  // The line that holds offset `at` of the blob.
  lineOf(at) {
    let lo = 0, hi = this.starts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (this.starts[mid] <= at) lo = mid;
      else hi = mid - 1;
    }
    return lo;
  }

  // The best `most` paths for `terms`, best first, and how many match: every term must match.
  // Among equals the shorter path, then the one listed first.
  //
  // Herdr's script engine takes microseconds per path in a loop: scoring and sorting every one
  // of 20,000 paths took 86 to 311 ms a key. So the longest term's letters are found in order
  // with indexOf over one text of all the paths, skipping every line that lacks them, and only
  // a path that beats the best kept so far is kept: 2 to 71 ms a key for 20,000 paths, the most
  // for a letter every path has.
  rank(terms, most = FileIndex.SHOWN) {
    if (!terms.length) return { rows: [], total: 0 };
    const { blob, starts, lower, base, paths } = this, n = paths.length;
    const word = terms.reduce((a, b) => (b.length > a.length ? b : a));
    const better = (a, b) => b.v - a.v || a.i - b.i;
    let top = [], floor = -Infinity, total = 0;
    for (let i = 0; i < n;) {
      let at = blob.indexOf(word[0], starts[i]);
      if (at < 0) break;
      if (i + 1 < n && at >= starts[i + 1]) i = this.lineOf(at);
      const end = starts[i] + lower[i].length;
      let c = 1;
      for (; c < word.length; c++) {
        at = blob.indexOf(word[c], at + 1);
        if (at < 0 || at >= end) break;
      }
      if (c < word.length) {
        // The lines before the one holding the missing letter lack it too.
        if (at < 0) break;
        i = this.lineOf(at);
        continue;
      }
      let sum = 0;
      for (let t = 0; t < terms.length && sum >= 0; t++) {
        const v = score(lower[i], base[i], terms[t]);
        sum = v < 0 ? -1 : sum + v;
      }
      if (sum >= 0) {
        total++;
        const v = sum * 1000 - Math.min(lower[i].length, 999);
        if (v > floor) {
          top.push({ i, v });
          if (top.length >= most * 2) {
            top = top.sort(better).slice(0, most);
            floor = top[most - 1].v;
          }
        }
      }
      i++;
    }
    return { rows: top.sort(better).slice(0, most).map((h) => paths[h.i]), total };
  }
}
