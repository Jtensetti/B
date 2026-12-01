const fs = require("node:fs");
const path = require("node:path");
const installed = name => require(path.join(__dirname, "..", "node_modules", name));
const input = JSON.parse(fs.readFileSync(0, "utf8"));

if (input.versions) {
  const semver = installed("semver");
  console.log(JSON.stringify(input.versions.map(v => semver.valid(v) || v)));
} else {
  const { distance } = installed("fastest-levenshtein");
  const labels = [...input.labels].sort();
  const values = input.values.map(value => {
    let candidate = value;
    let best = 2;
    for (const label of labels) {
      const d = distance(value, label);
      if (d < best) {
        candidate = label;
        best = d;
      }
    }
    return candidate;
  });
  console.log(JSON.stringify(values));
}
