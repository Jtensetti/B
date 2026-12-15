const fs = require("node:fs");
const batch = JSON.parse(fs.readFileSync(0, "utf8"));
fs.writeFileSync(1, JSON.stringify(batch) + "\n");
