// What the picker lists, as { groups, spaces }. `groups`: agent sessions (tabs with an agent),
// each once, in groups:
// - Active: an agent working, then Needs you: one blocked.
// - Recent spaces: the other sessions in the five spaces with a session you opened last
//   (space-history's record), leaving out the one you are in; space by space, the one opened
//   last first. Which five doesn't depend on what their sessions are doing or on the query.
// - Recent agents: the rest.
// Within Active, Needs you, Recent agents and each recent space: finished while you weren't
// looking first, then newest agent change first.
// A session moves between groups when its agents change state or you open another space, but
// stays listed, so the selection (kept by tab) follows it. Ziggity reports a status of its own (OSC 7501, app "ziggity"), so Herdr counts it as an
// agent, and neither its program table nor `program.agent` can say otherwise; it is left out
// here, and so are tabs with nothing else.
// With `query`, only sessions whose space, tab or agent names contain it are listed.
// `spaces`: every space with no session (only shells, or programs that report no status),
// the ones you opened first, newest first, then the rest in spaces() order. A space with a
// session is never one of them, even when the query leaves none of its sessions, so no space
// is listed twice. With `query`, only those whose space or tab names contain it.
// `herdr` holds the host's spaces(), agents() and terminals(); `opened` is space-history's
// { <space id>: ms }, `here` the id of the space you are in.

export function pickerList(herdr, { opened, here, query }) {
  const q = query.toLowerCase();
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
  const spaces = herdr.spaces();
  const all = spaces.flatMap((w) =>
    w.tabs.flatMap((ctx) => {
      const mine = real.filter((a) => a.tab === ctx.id);
      if (!mine.length) return [];
      const status = mine.map((a) => a.status).reduce((a, b) => (rank[b] < rank[a] ? b : a));
      const seq = Math.max(...mine.map((a) => a.seq));
      return [{ w, ctx, mine, status, seq, team: teamOf(mine.map((a) => a.address)) }];
    }),
  );
  // The five spaces with a session opened last, whatever their sessions are doing or match.
  const recent = [...new Set(all.map((s) => s.w.id))]
    .filter((id) => opened[id] && id !== here)
    .sort((a, b) => opened[b] - opened[a])
    .slice(0, 5);
  const sessions = all.filter((s) => !q || [s.w.name, s.ctx.name, ...s.mine.map((a) => a.program.name)].join(" ").toLowerCase().includes(q));
  sessions.sort((a, b) => rank[a.status] - rank[b.status] || b.seq - a.seq);
  const rest = sessions.filter((s) => s.status === "done" || s.status === "idle");
  const groups = [
    { title: "Active", rows: sessions.filter((s) => s.status === "working") },
    { title: "Needs you", rows: sessions.filter((s) => s.status === "blocked") },
    {
      title: "Recent spaces",
      rows: recent.flatMap((id) => rest.filter((s) => s.w.id === id).map((s) => ({ ...s, opened: opened[id] }))),
    },
    { title: "Recent agents", rows: rest.filter((s) => !recent.includes(s.w.id)) },
  ];
  const withSession = new Set(all.map((s) => s.w.id));
  const bare = spaces.filter((w) => !withSession.has(w.id) && (!q || [w.name, ...w.tabs.map((ctx) => ctx.name)].join(" ").toLowerCase().includes(q)));
  const sessionless = [
    ...bare.filter((w) => opened[w.id]).sort((a, b) => opened[b.id] - opened[a.id]).map((w) => ({ w, opened: opened[w.id] })),
    ...bare.filter((w) => !opened[w.id]).map((w) => ({ w })),
  ];
  return { groups: groups.filter((g) => g.rows.length), spaces: sessionless };
}
