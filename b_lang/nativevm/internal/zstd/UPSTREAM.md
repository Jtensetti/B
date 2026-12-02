# Zstandard reader

The Go sources and LICENSE in this directory are unmodified files from `src/internal/zstd` and `LICENSE` in the Go 1.27.4 source distribution. B vendors this internal package so its standalone reader builds with Go 1.22 or later without network access or a system compression library. It decodes standard Zstandard frames without external dictionaries. The source tarball SHA-256 is `73cfb8571aec0c01177687db87163d46aa20e9779672772891aa17654d9a6099`.
