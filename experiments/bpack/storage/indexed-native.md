# Indexed DEFLATE with an embedded native decoder

Two Linux x86-64 builds used the same B source, Go 1.24.5 and statically linked Zstandard 1.5.7. The candidate also linked the decoder from libdeflate 1.27 at commit `d168ceba9e89e6db03f463dfb0b05e1cf5dd2cf3`. Both binaries read the same ordinary ZIP archive for each client. The first client used the ICU i18n library to sort “z” before “ö” under Swedish collation. The second created and disposed a libclang index. Both clients gave the expected result with both engines. Their transitive system libraries were available on this development machine.

The [complete measurements](indexed-native.json) include the engine and archive digests, original library sizes and hashes, four client checks and 28 cold preparations. There were seven alternating pairs per archive, four logical processors and a fresh B cache for every process. A native parent measured elapsed time across the complete `bvm prepare` invocation and peak RSS with `wait4`.

| Archive payload | Portable indexed decoder | Embedded libdeflate | Candidate with shorter preparation | Additional peak RSS across paired preparations |
|---|---:|---:|---:|---:|
| ICU i18n, 3,774,800 bytes | 16.60–20.59 ms | 9.18–15.67 ms | 7/7 | 3,960–5,240 KiB |
| libclang, 37,947,832 bytes | 94.93–103.28 ms | 49.05–65.15 ms | 7/7 | 2,680–3,576 KiB |

The archive format and content addresses are identical for the two engines. Native extraction checked the entire SHA-256 and ZIP CRC. Peak RSS increased in every pair. These development observations cover preparation only. Condition 3 includes real cold and warm starts, post-readiness work, application process-tree RSS and complete delivery size on all six platforms.
