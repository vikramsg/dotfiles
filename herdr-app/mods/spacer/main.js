// Draws nothing. A layout block must hold content, so this fills one that only
// takes up room.

import { View, div } from "gpui-kit";

export default class Spacer extends View {
  render() {
    return div();
  }
}
