const fs = require("node:fs");
const semver = require("semver");
const input = fs.readFileSync(0, "utf8").replace(/\n$/, "");
console.log(semver.maxSatisfying(input.split(","), ">=0.0.0 <1.128.0") ?? "");
