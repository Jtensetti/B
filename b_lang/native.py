"""Build and launch a standalone BIR engine. Targets never need the source compiler."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

from . import editions
from .types import BError


def engine(program=None, *, cabi=False):
    if cabi and platform.system() != 'Linux':
        raise BError('E_NATIVE_ABI', 'Direct native Hive builds require a supported Linux system with glibc.')
    configured = os.environ.get('BVM')
    if configured:
        binary = shutil.which(configured)
        if not binary:
            raise BError('E_BACKEND', f'BVM executable was not found: {configured}')
        return binary
    # A separately distributed glibc build must not replace the portable default.
    binary = (None if cabi else shutil.which('bvm')) or (
        shutil.which('bvm-native') if platform.system() == 'Linux' else None
    )
    if binary:
        if program is None or subprocess.run([binary, 'check', str(program)], capture_output=True).returncode == 0:
            return binary
    go = shutil.which('go')
    if not go:
        if cabi:
            raise BError('E_NATIVE_ABI', 'Install bvm-native on PATH, set BVM to a Bee engine built with bee_native_cabi, or install Go and a C compiler.')
        raise BError('E_BACKEND', 'Install bvm on PATH or set BVM to the standalone engine executable.')
    src = Path(__file__).resolve().parent / 'nativevm'
    digest = hashlib.sha256()
    # Go also hashes package headers when computing the build ID with cgo disabled.
    source_suffixes = ('.go', '.s', '.h', '.json', '.mod', '.sum') + (('.c',) if cabi else ())
    for f in sorted(src.rglob("*")):
        if f.is_file() and (f.suffix in source_suffixes or f.name == 'modules.txt') and not f.name.endswith('_test.go'):
            digest.update(f.relative_to(src).as_posix().encode() + b'\0' + f.read_bytes())
    root = Path(os.getenv('B_CACHE_DIR') or Path.home() / '.cache' / 'b')
    directory = root / ('native-cabi' if cabi else 'native') / (platform.system() + '-' + platform.machine()) / digest.hexdigest()
    directory.mkdir(exist_ok=True, parents=True)
    dest = directory / ('bvm.exe' if os.name == 'nt' else 'bvm')
    if not dest.is_file():
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            output = Path(tmp) / dest.name
            env = {**os.environ, 'CGO_ENABLED': ('1' if cabi else '0'), 'GOFLAGS': '', 'GOWORK': 'off', 'GOTOOLCHAIN': 'local'}
            for key in ('GOOS', 'GOARCH'):
                env.pop(key, None)
            flags = ['-tags', 'bee_native_cabi', '-mod=vendor'] if cabi else []
            built = subprocess.run([go, 'build', '-buildvcs=false', '-trimpath', *flags, '-o', str(output), '.'], cwd=src, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if built.returncode:
                if cabi:
                    raise BError('E_NATIVE_ABI', 'Could not build the native Hive engine with Go and cgo: ' + built.stdout.strip())
                raise BError('E_BACKEND', 'Install bvm or build it with Go 1.22+. ' + built.stdout.strip())
            try:
                os.replace(output, dest)
            except PermissionError:
                if not dest.is_file():
                    raise
    return str(dest)


def provider_command(source, providers, *, output=None, self_contained=False, examples=None, baseline=None,
                     baseline_digest=None, example_jobs=None, edition=None, storage=None):
    command = [engine(cabi=True), 'build-native-hive', str(source)]
    if edition is not None:
        command.extend(('--edition', edition))
    for declaration in providers:
        command.extend(('--provider', declaration))
    if examples is not None:
        command.extend(('--examples', str(examples)))
    if baseline is not None:
        command.extend(('--baseline', str(baseline)))
    if baseline_digest is not None:
        command.extend(('--baseline-sha256', baseline_digest))
    if example_jobs is not None:
        command.extend(('--example-jobs', str(example_jobs)))
    if output is None:
        command.append('--check')
    else:
        command.extend(('-o', str(output)))
        if storage == 'compact':
            command.extend(('--storage', storage))
        if self_contained:
            command.append('--self-contained')
    return subprocess.run(command).returncode


def clean(artifact):
    if artifact.get('foreign_symbols') or any(s['op'] in ('import', 'foreign', 'expect') for s in artifact['statements']):
        raise BError('E_FOREIGN', 'A native build requires pure B and has no foreign host.')


def publish(raw, path):
    if path is None:
        sys.stdout.write(raw.decode('utf-8'))
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def output_ok(source, dest):
    if dest is not None and (source.resolve() == dest.resolve() or (dest.exists() and dest.samefile(source))):
        raise BError('E_OUTPUT', 'Choose an output path different from the source file.')


def deliver(args, artifact):
    from .package_link import configuration, link
    options = configuration(args.file)
    if options:
        artifact = link(artifact, options)
    output = getattr(args, 'output', None)
    output_ok(args.file, output)
    if output is not None:
        for option, arg in zip(options[::2], options[1::2]):
            if option == '--library':
                output_ok(Path(arg.split('=', 1)[1]), output)
            elif option == '--examples':
                output_ok(Path(arg), output)
    is_native = args.command == 'run' or getattr(args, 'target', '') == 'native'
    if is_native:
        clean(artifact)
    raw = (json.dumps(artifact, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n').encode()
    if not is_native:
        publish(raw, output)
        return 0
    with tempfile.TemporaryDirectory(prefix='b-native-') as tmp:
        bir = Path(tmp) / 'program.bir'
        bir.write_bytes(raw)
        binary = engine(bir)
        if args.command == 'run':
            return subprocess.run([binary, 'run', str(bir)]).returncode
        dest = output or args.file.with_suffix('.exe' if os.name == 'nt' else '')
        output_ok(args.file, dest)
        return subprocess.run([binary, 'pack', str(bir), str(dest)]).returncode


def historical(args, file, edition, argv):
    if args.command == 'ir' or (args.command == 'build' and args.target in ('bir', 'native')) or (
            args.command == 'run' and args.backend == 'native'):
        flags = ['--strict'] if args.strict else []
        if getattr(args, 'optimized', False):
            flags.append('--optimized')
        if getattr(args, 'delta', None):
            flags.extend(['--with', str(args.delta.resolve())])
        from .package_link import configuration
        action = "link-ir" if configuration(args.file) or (args.command == "build" and args.target == "bir") else "ir"
        built = editions.invoke(args.file, edition, action, flags, capture=True)
        return built.returncode or deliver(args, json.loads(built.stdout))
    # The historical CLI owns its diagnostics and command options. Strip only
    # the modern dispatcher options before handing it the original arguments.
    flags = []
    skip = False
    for token in argv:
        if skip:
            skip = False
        elif token == '--edition' or (args.command == 'build' and token in ('--output', '-o')):
            skip = True
        elif not token.startswith('--edition=') and not (args.command == 'build' and token.startswith('--output=')):
            flags.append(token)
    if getattr(args, 'backend', None) == 'py' or getattr(args, 'target', None) == 'py':
        for opt in ('--backend', '--target'):
            if opt in flags:
                i = flags.index(opt)
                del flags[i:i + 2]
            if opt + '=py' in flags:
                flags.remove(opt + '=py')
    output = getattr(args, 'output', None) if args.command == 'build' else None
    output_ok(file, output)
    result = editions.invoke(file, edition, 'cli', flags, capture=output is not None)
    if not result.returncode and output is not None:
        publish(result.stdout, output)
    return result.returncode
