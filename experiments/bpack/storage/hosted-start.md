# Hosted installation and first launch

The .NET snapshotter asks a process with the application's runtime configuration which framework and native hostfxr it loaded. The [six-platform relocation test](https://github.com/Jtensetti/B/actions/runs/46887594434) built a .NET application, moved the sealed tree, removed its source and ran it with an empty executable search path. All six returned 47 and loaded the expected private framework and loader. The table counts uncompressed files under `host/fxr` only.

| Platform | Installed loader bytes | Sealed loader bytes | Sealed version |
|---|---:|---:|---|
| Linux x86-64 | 2,751,824 | 322,744 | 11.0.0 |
| Linux ARM64 | 2,641,728 | 312,656 | 11.0.0 |
| Windows x86-64 | 3,341,304 | 369,448 | 11.0.0 |
| Windows ARM64 | 3,241,656 | 393,000 | 11.0.0 |
| macOS x86-64 | 4,503,712 | 417,744 | 10.0.11 |
| macOS ARM64 | 4,923,360 | 435,296 | 11.0.0 |

The earlier [module-enumeration check](https://github.com/Jtensetti/B/actions/runs/46883881619) retained the complete loader directory on both Macs. The revised writer asks dyld for mapped images there. The test verifies its choice independently using the .NET host trace.

## First use after explicit installation

A separate Linux x86-64 development control sealed a native client with the installed shared-mime-info database. Its 1,017 files included the glob table passed to the client by a package-relative argument. The same 1,630,639-byte archive was used with both portable engines. Each of seven alternating pairs started with separate empty caches, ran `bvm prepare`, then ran the installed program twice. All 28 starts returned `application/pdf`. [Full observations](installed-launch.json)

| Phase | Before | Launch record written at installation | Pairs faster with the change |
|---|---:|---:|---:|
| Installation | 33.09–49.82 ms | 34.70–103.70 ms | 3/7 |
| First subsequent launch | 16.18–30.23 ms | 3.98–10.30 ms | 7/7 |
| Second subsequent launch | 3.22–8.29 ms | 3.52–11.41 ms | 3/7 |

Six of seven combined installation-plus-first-launch times decreased. The largest observed installation increase was 58.44 ms. These measurements cover an explicit installation. The registered cost experiment starts its cold packages with empty caches and charges extraction to the launch.
