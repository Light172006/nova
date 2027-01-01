import assert from "node:assert/strict";
import fixtures from "./fixtures.json" with { type: "json" };
import {valid,status} from "../src/protocol.ts";
for (const record of fixtures.valid) assert.ok(valid(record),record.name);
for (const record of fixtures.invalid) assert.ok(!valid(record),record.name);
assert.throws(() => status({phase:"idle",visible:"CANARY"}));
assert.deepEqual(status({phase:"idle"}), {phase:"idle"});
console.log(fixtures.valid.length, "valid and", fixtures.invalid.length, "invalid records passed");
