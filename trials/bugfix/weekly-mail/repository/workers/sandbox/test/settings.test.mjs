import assert from "node:assert/strict";
import { test } from "node:test";

import { follow, settingsOf } from "../src/settings.mjs";

test("a customer without settings has the defaults", () => {
  assert.equal(settingsOf({}).language, "en");
  assert.deepEqual(settingsOf({}).mail.quiet, { from: 22, to: 7 });
});

test("a customer has the language that they have set", () => {
  assert.equal(settingsOf({ settings: { language: "de" } }).language, "de");
});

test("a topic is followed once", () => {
  const settings = follow(settingsOf({}), "payments");
  assert.deepEqual(settings.mail.topics, ["payments"]);
});
