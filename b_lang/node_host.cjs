// Trusted installed packages run in one worker. Its stdout and stderr are
// separate from the parent thread's JSON replies to B.
'use strict';
const { Worker, isMainThread, workerData, parentPort } = require('node:worker_threads');

// Only the opt-in preview reader enables normalization on its private copy.
const optionalUndefinedAsNone = false;
const allowNativePromiseResults = false;
const allowByteArrayResults = false;
const allowTypedFloatResults = false;
const {isUint8Array: isByteArray, isFloat32Array, isFloat64Array} = require('node:util').types;
const ByteArray = Uint8Array;
const FloatSnapshot = Float64Array;

function serialize(value, type) {
    const [kind, inner, itemType] = type;
    if (kind === 'Option') {
        return value === null || (optionalUndefinedAsNone && value === undefined) ? null : serialize(value, inner);
    }
    if (kind === 'Any') {
        // Plain JSON data only: B checks the shape where the value is used.
        if (value === null || typeof value === 'string' || typeof value === 'boolean') return value;
        if (Number.isSafeInteger(value)) return value;
        if (Array.isArray(value)) return value.map((item) => serialize(item, ['Any']));
        throw Error('Export did not return plain JSON data for Any');
    }
    if (kind === 'Int' && Number.isSafeInteger(value)) return value;
    if (kind === 'Float' && Number.isFinite(value)) return Object.is(value, -0) ? '-0' : String(value);
    if (kind === 'Bool' && typeof value === 'boolean') return value;
    if (kind === 'Text' && typeof value === 'string') return value;
    if (allowByteArrayResults && kind === 'List' && inner[0] === 'Int' && isByteArray(value)) {
        // The typed-array constructor copies only the view and does not call a
        // package-provided iterator or species constructor.
        return Array.from(new ByteArray(value));
    }
    if (allowTypedFloatResults && kind === 'List' && inner[0] === 'Float' &&
            (isFloat32Array(value) || isFloat64Array(value))) {
        // Snapshot this exact view without a package-defined iterator. Widening
        // Float32 to a JS Number is exact; the Float boundary checks finiteness.
        return Array.from(new FloatSnapshot(value), (item) => serialize(item, inner));
    }
    if (kind === 'List' && Array.isArray(value)) {
        if (Reflect.ownKeys(value).length !== value.length + 1) throw Error('Expected a dense plain array');
        const result = [];
        for (let i = 0; i < value.length; i++) {
            const d = Object.getOwnPropertyDescriptor(value, String(i));
            if (!d || !Object.hasOwn(d, 'value')) throw Error('Expected an array of data values');
            result.push(serialize(d.value, inner));
        }
        return result;
    }
    if (kind === 'Dict' && value !== null && typeof value === 'object' &&
            [null, Object.prototype].includes(Object.getPrototypeOf(value))) {
        const result = Object.create(null);
        for (const key of Reflect.ownKeys(value)) {
            const d = Object.getOwnPropertyDescriptor(value, key);
            if (typeof key !== 'string' || !d.enumerable || !Object.hasOwn(d, 'value')) {
                throw Error('Expected an object with enumerable string data keys');
            }
            result[key] = serialize(d.value, itemType);
        }
        return result;
    }
    throw Error('Export did not return the declared ' + kind + ' value');
}

function runPackageWorker() {
    const { createRequire, findPackageJSON, isBuiltin, registerHooks } = require('node:module');
    const { pathToFileURL } = require('node:url');
    const requireAtSource = createRequire(workerData);
    const modules = new Map();
    const anchorURL = pathToFileURL(workerData).href;
    const workerURL = pathToFileURL(__filename).href;

    // Dynamic import assimilates callable `then` exports. A private static
    // import exposes the namespace as a nested value instead.
    async function importBox(specifier, parentURL) {
        const source = 'import * as ns from ' + JSON.stringify(specifier) + '; export {ns};';
        const wrapper = 'data:text/javascript,' + encodeURIComponent(source);
        // Without hooks only the already-resolved absolute file is passed here.
        if (typeof registerHooks !== 'function') return import(wrapper);
        const hook = registerHooks({resolve(request, context, nextResolve) {
            if (request === wrapper && context.parentURL === workerURL) {
                return {url: wrapper, shortCircuit: true};
            }
            if (context.parentURL === wrapper && request === specifier) {
                return nextResolve(request, {...context, parentURL});
            }
            return nextResolve(request, context);
        }});
        try {
            return await import(wrapper);
        } finally {
            hook.deregister();
        }
    }

    async function load(target) {
        let entry;
        try {
            // Resolve separately: a library exception must never be treated
            // as a reason to run its initialization a second way.
            entry = requireAtSource.resolve(target);
        } catch (error) {
            if (error.code !== 'ERR_PACKAGE_PATH_NOT_EXPORTED' || typeof registerHooks !== 'function') {
                throw error;
            }
            if (allowNativePromiseResults) return {namespace: (await importBox(target, anchorURL)).ns};
            // Only the entry resolution starts beside the Bee source. Its
            // descendants use ordinary Node resolution and any Hive guard.
            const hook = registerHooks({resolve(specifier, context, nextResolve) {
                if (specifier === target && context.parentURL === workerURL) {
                    return nextResolve(specifier, {...context, parentURL: anchorURL});
                }
                return nextResolve(specifier, context);
            }});
            try {
                return {namespace: await import(target)};
            } finally {
                hook.deregister();
            }
        }
        if (allowNativePromiseResults && !isBuiltin(target)) {
            const url = pathToFileURL(entry);
            const manifest = entry.endsWith('.js') ? findPackageJSON?.(url) : undefined;
            if (entry.endsWith('.mjs') || (manifest &&
                    JSON.parse(require('node:fs').readFileSync(manifest, 'utf8').replace(/^\uFEFF/, '')).type === 'module')) {
                // Use the exact resolved require-condition entry. Choosing
                // the import condition could load a different package API.
                const {ns: namespace} = await importBox(url.href, anchorURL);
                return {namespace: Object.hasOwn(namespace, 'module.exports') ? namespace['module.exports'] : namespace};
            }
        }
        return {namespace: requireAtSource(target)};
    }

    parentPort.on('message', async req => {
        try {
            if (req.op === 'load') {
                if (req.target !== 'node:path/posix' && isBuiltin(req.target)) {
                    throw Error('Unregistered Node builtin ' + req.target);
                }
                if (req.target === 'semver') {
                    const version = requireAtSource('semver/package.json').version;
                    if (typeof version !== 'string' || !version.startsWith('7.')) {
                        throw Error('The curated semver catalog requires version 7; found ' + version);
                    }
                }
                if (!modules.has(req.target)) {
                    const { namespace } = await load(req.target);
                    modules.set(req.target, namespace);
                }
                parentPort.postMessage({ok: true});
                return;
            }
            const mod = modules.get(req.target);
            // Preview supports direct CommonJS module.exports = fn as
            // .default. An explicit own property always takes precedence.
            const direct = allowNativePromiseResults && req.member === 'default' &&
                typeof mod === 'function' && !Object.hasOwn(mod, 'default');
            const fn = direct ? mod : mod && Object.hasOwn(mod, req.member) ? mod[req.member] : undefined;
            if (typeof fn !== 'function') {
                throw Error('Missing named export ' + req.target + '.' + req.member);
            }
            let value = Reflect.apply(fn, direct ? undefined : mod, req.args);
            if (require('node:util').types.isPromise(value)) {
                if (!allowNativePromiseResults) {
                    value.catch(() => {});
                    throw Error('Async Node exports are unsupported');
                }
                // The parent watchdog covers the await as part of the call.
                // Keep the exact same declared-result serialization afterward.
                value = await value;
            }
            parentPort.postMessage({ok: true, value: serialize(value, req.result)});
        } catch (err) {
            parentPort.postMessage({ok: false, error: String(err?.message ?? err)});
        }
    });
}

function serve() {
    const worker = new Worker(__filename, {workerData: process.argv[2], stdout: true, stderr: true});
    worker.stdout.pipe(process.stderr);
    worker.stderr.pipe(process.stderr);
    const input = require('node:readline').createInterface({input: process.stdin});
    let timer;
    input.on('line', line => {
        // The B client serializes requests. A timeout ends this session, so a
        // later call cannot silently start a fresh copy of a stateful module.
        timer = setTimeout(() => {
            process.stdout.write(JSON.stringify({ok: false, error: 'Node request timed out'}) + '\n');
            process.exitCode = 1;
            input.close();
        }, 10000);
        worker.postMessage(JSON.parse(line));
    });
    worker.on('message', reply => {
        clearTimeout(timer);
        process.stdout.write(JSON.stringify(reply) + '\n');
    });
    worker.on('exit', () => {
        clearTimeout(timer);
        // A library can terminate its own worker. Wake the Python reader.
        process.exit(1);
    });
    worker.on('error', err => { process.stderr.write(String(err) + '\n'); });
    input.on('close', () => { worker.terminate(); });
}

if (isMainThread) serve();
else runPackageWorker();
