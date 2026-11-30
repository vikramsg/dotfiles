// The sessions the picker lists: one per tab with an agent in it, grouped Active (an agent
// working), Needs you (blocked), then Recent (finished while you weren't looking first, then
// idle), each newest change first. Ziggity reports a status of its own (OSC 7501, app
// "ziggity"), so Herdr counts it as an agent, and neither its program table nor `program.agent`
// can say otherwise; it is left out here, and so are tabs with nothing else in them.
// `herdr` holds the host's spaces(), agents() and terminals().

export function sessionGroups(herdr) {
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
  const sessions = herdr.spaces().flatMap((w) =>
    w.tabs.flatMap((ctx) => {
      const mine = real.filter((a) => a.tab === ctx.id);
      if (!mine.length) return [];
      const status = mine.map((a) => a.status).reduce((a, b) => (rank[b] < rank[a] ? b : a));
      const seq = Math.max(...mine.map((a) => a.seq));
      return [{ w, ctx, mine, status, seq, team: teamOf(mine.map((a) => a.address)) }];
    }),
  );
  sessions.sort((a, b) => rank[a.status] - rank[b.status] || b.seq - a.seq);
  const groups = [
    { title: "Active", sessions: sessions.filter((s) => s.status === "working") },
    { title: "Needs you", sessions: sessions.filter((s) => s.status === "blocked") },
    { title: "Recent", sessions: sessions.filter((s) => s.status === "done" || s.status === "idle") },
  ];
  return groups.filter((g) => g.sessions.length);
}
