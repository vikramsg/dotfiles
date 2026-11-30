// What the picker lists, in groups:
// - Active: tabs with an agent working, then Needs you: tabs with one blocked.
// - Recent spaces: the five spaces you opened last (space-history's record), leaving out the
//   one you are in.
// - Recent agents: the other tabs with an agent: finished while you weren't looking first,
//   then idle.
// Every tab with an agent is in exactly one of Active, Needs you and Recent agents, and a
// space's row in Recent spaces doesn't take its tabs' places, so a row stays listed while its
// agents change state, and typing always finds a tab by its own name.
// Tabs go newest agent change first. Ziggity reports a status of its own (OSC 7501, app
// "ziggity"), so Herdr counts it as an agent, and neither its program table nor
// `program.agent` can say otherwise; it is left out here, and so are tabs with nothing else.
// With `query`, only rows whose space, tab or agent names contain it are listed.
// `herdr` holds the host's spaces(), agents() and terminals(); `opened` is space-history's
// { <space id>: ms }, `here` the id of the space you are in.

export function sessionGroups(herdr, { opened, here, query }) {
  const q = query.toLowerCase();
  const matches = (names) => !q || names.join(" ").toLowerCase().includes(q);
  const real = herdr.agents().filter((a) => a.app !== "ziggity");
  const live = herdr.terminals().filter((x) => x.state === "live");
  const teamOf = (addrs) => {
    let n = 0;
    const walk = (a) => live.filter((x) => x.parent === a).forEach((k) => (n++, walk(k.address)));
    addrs.forEach(walk);
    return n;
  };
  // A tab's status is its most pressing agent's, in the list's order; within a status, newest first.
  const rank = { working: 0, blocked: 1, done: 2, idle: 3 };
  const pressing = (list) => list.map((a) => a.status).reduce((a, b) => (rank[b] < rank[a] ? b : a));
  const sessions = herdr.spaces().flatMap((w) =>
    w.tabs.flatMap((ctx) => {
      const mine = real.filter((a) => a.tab === ctx.id);
      if (!mine.length || !matches([w.name, ctx.name, ...mine.map((a) => a.program.name)])) return [];
      const seq = Math.max(...mine.map((a) => a.seq));
      return [{ kind: "ctx", w, ctx, mine, status: pressing(mine), seq, team: teamOf(mine.map((a) => a.address)) }];
    }),
  );
  sessions.sort((a, b) => rank[a.status] - rank[b.status] || b.seq - a.seq);
  const spaces = herdr.spaces()
    .filter((w) => opened[w.id] && w.id !== here)
    .sort((a, b) => opened[b.id] - opened[a.id])
    .map((w) => {
      const mine = real.filter((a) => w.tabs.some((ctx) => ctx.id === a.tab));
      return { kind: "visit", w, at: opened[w.id], status: mine.length ? pressing(mine) : null, mine };
    })
    .filter((v) => matches([v.w.name, ...v.mine.map((a) => a.program.name)]))
    .slice(0, 5);
  const groups = [
    { title: "Active", rows: sessions.filter((s) => s.status === "working") },
    { title: "Needs you", rows: sessions.filter((s) => s.status === "blocked") },
    { title: "Recent spaces", rows: spaces },
    { title: "Recent agents", rows: sessions.filter((s) => s.status === "done" || s.status === "idle") },
  ];
  return groups.filter((g) => g.rows.length);
}
