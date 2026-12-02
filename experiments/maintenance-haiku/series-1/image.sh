#!/bin/sh
# Build the archived, ungraded starter environment without copying any tests or answers.
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
frozen=e747a18d4ae297c143acbddee664f4421118f034
ctx=$(mktemp -d)
trap 'rm -rf "$ctx"' EXIT
mkdir "$ctx/code" "$ctx/seed"
git -C "$repo" archive -o "$ctx/code.tar" "$frozen" b_lang b_examples dotnet go/b-go-host rust/b-rust-host pyproject.toml README.md LICENSE
tar -xf "$ctx/code.tar" -C "$ctx/code"
rm "$ctx/code.tar"
git -C "$repo" show "$frozen:experiments/sibling/environment/Dockerfile" > "$ctx/Dockerfile"
for name in package.json package-lock.json; do
    git -C "$repo" show "$frozen:experiments/sibling/environment/$name" > "$ctx/$name"
done
for name in Cargo.toml Cargo.lock; do
    git -C "$repo" show "$frozen:experiments/sibling/task-a/solutions/rs1/$name" > "$ctx/seed/$name"
done
mkdir -p "$ctx/seed/src" "$ctx/seed/libs/geo/src"
echo 'fn main() {}' > "$ctx/seed/src/main.rs"
for name in Cargo.toml src/lib.rs; do
    git -C "$repo" show "$frozen:experiments/sibling/task-a/libs/geo/$name" > "$ctx/seed/libs/geo/$name"
done
# The archived applications target both framework families. Restore an executable
# for each, including its apphost pack, while the image builder has network.
mkdir "$ctx/frameworks"
for target in net8.0 net10.0; do
    mkdir "$ctx/frameworks/$target"
    cat > "$ctx/frameworks/$target/seed.csproj" <<EOF
<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>$target</TargetFramework><OutputType>Exe</OutputType></PropertyGroup></Project>
EOF
done
cat >> "$ctx/Dockerfile" <<'EOF'
COPY frameworks /tmp/frameworks
RUN for proj in /tmp/frameworks/*/*.csproj; do dotnet restore "$proj" --packages /opt/nuget-seed || exit 1; done \
    && mkdir -p /opt/nuget-seed && rm -rf /tmp/frameworks
COPY seed /tmp/rust-seed
RUN cd /tmp/rust-seed && CARGO_HOME=/opt/cargo-cache cargo fetch --locked \
    && B_CACHE_DIR=/opt/seed-cache CARGO_HOME=/opt/cargo-cache python -c "from b_lang.rustadapter import _describe_tool; _describe_tool()" \
    && rm -rf /tmp/rust-seed /opt/seed-cache/rust/target
EOF
docker build --label "org.opencontainers.image.revision=$frozen" -t maintenance-series-1 "$ctx"
