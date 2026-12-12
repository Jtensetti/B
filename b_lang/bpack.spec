# PyInstaller evaluates this file in a subprocess when a hosted delivery is sealed.
import json
from importlib.machinery import all_suffixes
from importlib.metadata import packages_distributions
from pathlib import Path

from PyInstaller.building.utils import format_binaries_and_datas
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

build = Path(SPECPATH)
config = json.loads((build / 'snapshot.json').read_text(encoding='utf-8'))
project = Path(config['project'])
names = config['modules']


def resource_package(module):
    # A local namespace can group several independent projects. Descend
    # only along this import until a regular package owns its data, or
    # until we reach the folder containing a standalone module.
    parts = module.split('.')
    folder = project / parts[0]
    depth = 1
    while depth < len(parts) and not (folder / '__init__.py').is_file():
        child = folder / parts[depth]
        if not child.is_dir():
            break
        # A file module wins over a same-name namespace directory.
        if not (child / '__init__.py').is_file() and any(
                child.with_suffix(ext).is_file() for ext in all_suffixes()):
            break
        folder = child
        depth += 1
    return '.'.join(parts[:depth])


roots = {resource_package(name) for name in names}
providers = packages_distributions()


def package_data(roots):
    entries = []
    for package in sorted(roots):
        entries.extend(collect_data_files(package))
    distributions = {dist for package in roots for dist in providers.get(package.split('.')[0], ())}
    for dist in sorted(distributions):
        entries.extend(copy_metadata(dist, recursive=True))
    return entries


def cabi_binaries(names):
    entries = []
    packages = set()
    for module in names:
        parts = module.split('.')
        if all(part.isidentifier() for part in parts):
            packages.update(tuple(parts[:depth]) for depth in range(1, len(parts) + 1))
    for package in sorted(packages):
        folder = project.joinpath(*package)
        marker = folder / '_bee_cabi.json'
        if not marker.is_file():
            continue
        name = json.loads(marker.read_text(encoding='utf-8'))['library']
        if (not isinstance(name, str) or Path(name).name != name or '\\' in name or ':' in name
                or Path(name).suffix.lower() not in {'.so', '.dylib', '.dll'}):
            raise ValueError(f'Invalid Bee C ABI library filename in {marker}')
        library = folder / name
        if library.is_symlink() or not library.is_file():
            raise ValueError(f'Bee C ABI library must be a regular file: {library}')
        entries.append((str(library), str(Path(*package))))
    return entries


analysis = Analysis([str(build / 'bhost.py')], pathex=config['paths'],
                    datas=package_data(roots) + [(path, 'b_lang') for path in config['tables']],
                    binaries=cabi_binaries(names), hiddenimports=names)

# Installed libraries can ship PyInstaller hooks. A local library brought in
# by a normal Python import can also rely on importlib.resources. Limit
# automatic collection to packages actually reached in this client's project.
local = set()
jvm_providers = {}
for module, origin, kind in analysis.pure:
    if origin and Path(origin).name == '__init__.py':
        marker = Path(origin).with_name('_bee_jvm.json')
        if marker.is_file():
            jvm_providers[module] = str(marker)
    top = module.split('.')[0]
    folder = project / top
    if origin and origin != '-' and folder.is_dir() and Path(origin).resolve().is_relative_to(folder):
        local.add(resource_package(module))
(build / 'jvm-providers.json').write_text(json.dumps(jvm_providers), encoding='utf-8')
extra = [(dst, src, 'DATA') for dst, src in sorted(format_binaries_and_datas(package_data(local - roots)))]

pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name='bhost', console=True, upx=False)
bundle = COLLECT(exe, analysis.binaries, analysis.datas, extra, name='bhost', upx=False)
