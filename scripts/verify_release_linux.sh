#!/usr/bin/env bash
# Full checkout on glibc Debian/Ubuntu, with Go 1.24, cc, g++, Node 24, JDK 21,
# .NET SDK 10, cargo/rustc and Python 3.12. Install Python dependencies first:
# python -m pip install -e '.[bpack,jvm]' 'pytest>=8,<10' ziglang==0.15.2
# npm ci --prefix experiments/node-interop --ignore-scripts --no-audit --no-fund
# The build may download dependencies. Each recipient has its own network namespace.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export BVM="$work/bvm" BEE_CLEAN_RECIPIENT=1
export PATH="$work:$PATH" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
export BEE_TEST_PREBUILT_NATIVE_ENGINE="$work/bvm-native"
git rev-parse HEAD
if [[ -z "${BEE_COMMONS_CODEC_JAR:-}" ]]; then
    export BEE_COMMONS_CODEC_JAR="$work/commons-codec.jar"
    artifact=commons-codec/commons-codec/1.18.0/commons-codec-1.18.0.jar
    # A shared runner may be throttled by Maven Central. Retry only
    # transport failures. Both sources must pass the same pin below.
    if ! curl -fsSL --retry 2 -o "$BEE_COMMONS_CODEC_JAR" "https://repo.maven.apache.org/maven2/$artifact"; then
        curl -fsSL --retry 2 -o "$BEE_COMMONS_CODEC_JAR" "https://maven-central.storage-download.googleapis.com/maven2/$artifact"
    fi
fi
printf '%s  %s\n' ba005f304cef92a3dede24a38ad5ac9b8afccf0d8f75839d6c1338634cf7f6e4 \
  "$BEE_COMMONS_CODEC_JAR" | sha256sum -c -
(
    cd b_lang/nativevm
    CGO_ENABLED=0 go build -mod=vendor -trimpath -buildvcs=false -o "$BVM" .
    CGO_ENABLED=1 go build -mod=vendor -trimpath -buildvcs=false -tags bee_native_cabi -o "$BVM-native" .
    go test ./...
    go test -tags bee_native_cabi ./...
)
sha256sum "$BVM" "$BVM-native"
python -m pytest -q -s -rs -o tmp_path_retention_policy=failed tests/test_offline_recipient.py tests/test_release_interop.py tests/test_release_managed.py \
    tests/test_hive_library_replacement.py tests/test_hosted_hive_workflow.py \
    tests/test_go_http_header_preview.py tests/test_typed_json_fold_preview.py \
    tests/test_preview_source_import_scope.py tests/test_module_binding_preview.py tests/test_module_units_preview.py tests/test_packed_int_preview.py \
    tests/test_replay_artifacts.py tests/test_js_float_remainder_preview.py tests/test_js_spell_float_preview.py tests/test_js_exact_preview.py tests/test_js_print_float_preview.py tests/test_js_collection_output_preview.py tests/test_currency_preview.py \
    tests/test_go.py::test_go_result_text_is_lossless_before_json_encoding \
    tests/test_go.py::test_query_unescape_rejects_bad_utf8_only_in_preview \
    tests/test_jvm_qualification.py tests/test_hive_pinned_launch.py \
    tests/test_bpack_compact.py::test_exact_platform_snapshot_keeps_the_older_engine_and_program

python -m scripts.replay_preview_exports --target js-exact --artifacts local
