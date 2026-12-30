import assert from "node:assert/strict";
import { test } from "node:test";

import { follow, settingsOf } from "../src/settings.mjs";

test("the quiet hours of one customer are not those of another", () => {
  assert.equal(settingsOf({ settings: { mail: { quiet: { from: 20 } } } }).mail.quiet.from, 20);
  assert.deepEqual(settingsOf({}).mail.quiet, { from: 22, to: 7 });
});

test("a topic that one customer follows is not followed by another", () => {
  assert.deepEqual(follow(settingsOf({}), "outages").mail.topics, ["payments", "outages"]);
  assert.deepEqual(settingsOf({}).mail.topics, ["payments"]);
});
