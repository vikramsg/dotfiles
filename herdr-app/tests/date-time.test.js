// date-time's bar text and when it next changes (clock.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { formatDateTime, msUntilNextMinute } from "../mods/date-time/clock.js";

test("formats the local weekday, unpadded day, month and 24-hour time", () => {
  assert.equal(formatDateTime(new Date(2026, 11, 16, 11, 53, 7)), "Wed 16 Dec · 11:53");
  assert.equal(formatDateTime(new Date(2027, 0, 1, 23, 59, 59)), "Fri 1 Jan · 23:59");
});

test("pads hours and minutes to two digits", () => {
  assert.equal(formatDateTime(new Date(2026, 5, 7, 9, 5)), "Sun 7 Jun · 09:05");
  assert.equal(formatDateTime(new Date(2026, 5, 8, 0, 0)), "Mon 8 Jun · 00:00");
});

test("waits until the next minute starts", () => {
  assert.equal(msUntilNextMinute(new Date(2026, 11, 16, 11, 53, 7, 250)), 52750);
  assert.equal(msUntilNextMinute(new Date(2026, 11, 16, 11, 53, 59, 999)), 1);
  assert.equal(msUntilNextMinute(new Date(2026, 11, 16, 11, 53, 0, 0)), 60000);
});
