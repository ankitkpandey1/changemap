#!/bin/sh
# Installs changemap with uv (or pipx). No sudo, no telemetry. Set CHANGEMAP_SPEC to install something else.
set -eu

main() {
    spec="${CHANGEMAP_SPEC:-changemap}"
    if command -v uv >/dev/null 2>&1; then
        tool=uv
    elif command -v pipx >/dev/null 2>&1; then
        tool=pipx
    else
        echo "Neither uv nor pipx found. Installing uv from https://astral.sh/uv ..."
        if command -v curl >/dev/null 2>&1; then
            curl -LsSf https://astral.sh/uv/install.sh | sh
        elif command -v wget >/dev/null 2>&1; then
            wget -qO- https://astral.sh/uv/install.sh | sh
        else
            echo "error: need curl or wget to download uv. Install one, or install pipx and run this again." >&2
            exit 1
        fi
        tool="$HOME/.local/bin/uv"
        [ -x "$tool" ] || { echo "error: uv was not installed to $tool" >&2; exit 1; }
    fi
    echo "Installing changemap with $tool ..."
    if [ "$tool" = pipx ]; then
        pipx install --force "$spec"
        bin="${PIPX_BIN_DIR:-$HOME/.local/bin}"
    else
        "$tool" tool install --upgrade "$spec"
        bin="$("$tool" tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")"
    fi
    "$bin/changemap" --version
    echo "Run \`changemap\` inside a git repository."
    case ":$PATH:" in
        *":$bin:"*) ;;
        *) echo "$bin is not on your PATH. Add it: export PATH=\"$bin:\$PATH\"" ;;
    esac
}

main "$@"
