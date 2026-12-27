import assert from "node:assert/strict";
import { test } from "node:test";
import { sessionAge } from "../src/session.js";

test("the age counts from the start", () => {
  assert.equal(sessionAge({ id: "a", startedAt: 1_000 }, 4_500), 3_500);
});
