// The Node worker starts with an archived host and its own module graph.
// Restrict imports to that graph even when the cache's parent has node_modules.
'use strict';
const { registerHooks } = require('node:module');
const { fileURLToPath } = require('node:url');
const path = require('node:path');
const root = require('node:fs').realpathSync(path.join(__dirname, 'app'));
const host = path.join(__dirname, 'host.cjs');

registerHooks({resolve(specifier, context, nextResolve) {
    const result = nextResolve(specifier, context);
    if (result.url.startsWith('node:')) return result;
    if (result.url.startsWith('file:')) {
        const filename = fileURLToPath(result.url);
        const relative = path.relative(root, filename);
        if (filename === host || (relative !== '..' && !relative.startsWith('..' + path.sep) &&
                !path.isAbsolute(relative))) return result;
    }
    throw Error('Dependency outside sealed npm tree: ' + specifier);
}});
