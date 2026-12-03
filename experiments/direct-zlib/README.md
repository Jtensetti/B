# Direct zlib experiment

Linux x86-64 only. The tagged Bee engine directly calls the packaged
`crc32_z`; C loads the same file for comparison. The regular engine does not
accept the experimental instruction. Building the Hive uses Python; running
it does not. A compatible Linux system ABI is still required.

With this checkout's Python dependencies, Go, a C compiler and libseccomp:

```sh
python experiments/direct-zlib/run.py \
  --zlib /lib/x86_64-linux-gnu/libz.so.1 \
  --license /usr/share/doc/zlib1g/copyright
```

Only use a trusted shared library. Timings are process-to-output medians,
not claims about general Bee or C performance. No threshold is used in CI.
