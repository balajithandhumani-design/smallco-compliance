// Test helper: reads {profiles: [...], start, end} JSON on stdin and prints the JS engine's
// deadlines, warnings and TOML for each profile. Used by tests/test_onboarding_web.py.
const path = require("path");
require(path.join(__dirname, "..", "rules-data.js"));
const E = require(path.join(__dirname, "..", "engine.js"));

let input = "";
process.stdin.on("data", (c) => (input += c));
process.stdin.on("end", () => {
  const req = JSON.parse(input);
  const out = req.profiles.map((p) => ({
    deadlines: E.deadlines(p, req.start, req.end).map((d) => ({
      rule_id: d.rule.id, due_date: E.iso(d.due_date), period: d.period,
      optional: d.optional, assumption: d.assumption,
    })),
    warnings: E.warnings(p),
    small: E.isSmallCompany(p),
    toml: E.toToml(p),
  }));
  const checks = (req.checks || []).map(([fn, ...args]) => E[fn](...args));
  process.stdout.write(JSON.stringify({ out, checks }));
});
