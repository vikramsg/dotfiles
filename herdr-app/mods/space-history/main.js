// When each space was last opened in this window, for session-picker's Recent spaces and Spaces: shared
// "space-history.opened", { <space id>: <ms since the epoch> }. Herdr keeps no such history, and
// a mod only runs while it is shown, so main-modded shows this one as a floating block that draws
// nothing. It renders whenever the focus changes and records the space it lands on; ids of
// closed spaces stay, as a space on a machine that is away is missing from spaces() too.

import { View, div } from "gpui-kit";
import { checking, focused, setShared, shared } from "herdr";

export default class SpaceHistory extends View {
  init() {
    this.space = null;
  }

  render() {
    const space = focused()?.space ?? null;
    if (space && space !== this.space && !checking()) {
      this.space = space;
      setShared("space-history.opened", { ...(shared("space-history.opened") ?? {}), [space]: Date.now() });
    }
    return div();
  }
}
