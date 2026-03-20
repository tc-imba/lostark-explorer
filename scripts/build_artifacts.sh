#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACTS_DIR="${ARTIFACTS_DIR:-$ROOT_DIR/artifacts}"
GUI_PROJECT="${GUI_PROJECT:-}"
BUILD_CONFIGURATION="${BUILD_CONFIGURATION:-Release}"
BUILD_VERSION="${BUILD_VERSION:-}"
APPIMAGETOOL_BIN="${APPIMAGETOOL_BIN:-appimagetool}"
AVALONIA_TELEMETRY_OPTOUT="${AVALONIA_TELEMETRY_OPTOUT:-1}"
APP_DISPLAY_NAME="${APP_DISPLAY_NAME:-Lost Ark Explorer}"
CLEAN_ARTIFACTS="${CLEAN_ARTIFACTS:-1}"
APPIMAGE_REQUIRED="${APPIMAGE_REQUIRED:-0}"

fail() {
  echo "error: $*" >&2
  exit 1
}

warn() {
  echo "warning: $*" >&2
}

ensure_tool() {
  local tool="$1"
  command -v "$tool" >/dev/null 2>&1 || fail "required tool not found: $tool"
}

detect_gui_project() {
  local csproj
  mapfile -t csproj < <(find "$ROOT_DIR" -type f -name "*.csproj" | sort)
  if [[ ${#csproj[@]} -eq 0 ]]; then
    fail "no .csproj found. Set GUI_PROJECT to your GUI .csproj path."
  fi

  local candidate
  for candidate in "${csproj[@]}"; do
    if [[ "$candidate" =~ [Gg]ui|[Dd]esktop|[Aa]pp ]]; then
      echo "$candidate"
      return 0
    fi
  done

  echo "${csproj[0]}"
}

resolve_project_version() {
  local candidate
  for candidate in "$ROOT_DIR/Directory.Build.props" "$GUI_PROJECT"; do
    if [[ -f "$candidate" ]]; then
      local version
      version="$(sed -n 's:.*<Version>\(.*\)</Version>.*:\1:p' "$candidate" | head -n1)"
      if [[ -n "$version" ]]; then
        echo "$version"
        return 0
      fi

      version="$(sed -n 's:.*<VersionPrefix>\(.*\)</VersionPrefix>.*:\1:p' "$candidate" | head -n1)"
      if [[ -n "$version" ]]; then
        echo "$version"
        return 0
      fi
    fi
  done
}

resolve_build_version() {
  if [[ -n "$BUILD_VERSION" ]]; then
    echo "$BUILD_VERSION"
    return 0
  fi

  local project_version
  project_version="$(resolve_project_version)"
  if [[ -n "$project_version" ]]; then
    if [[ "$project_version" == v* ]]; then
      echo "$project_version"
    else
      echo "v${project_version}"
    fi
    return 0
  fi

  if command -v git >/dev/null 2>&1 \
    && git -C "$ROOT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
    && git -C "$ROOT_DIR" rev-parse --verify HEAD >/dev/null 2>&1; then
    local short_sha
    short_sha="$(git -C "$ROOT_DIR" rev-parse --short HEAD)"
    echo "dev-${short_sha}"
    return 0
  fi

  echo "dev-$(date -u +%Y%m%d%H%M%S)"
}

write_placeholder_icon() {
  local path="$1"
  base64 -d > "$path" <<'ICON'
iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAoMBgNQAFD0AAAAASUVORK5CYII=
ICON
}

build_appimage() {
  local app_name="$1"
  local linux_publish_dir="$2"
  local out_file="$3"

  local app_dir
  app_dir="$(mktemp -d)"
  local status=0
  mkdir -p "$app_dir/usr/bin"
  cp -a "$linux_publish_dir"/. "$app_dir/usr/bin/"

  cat > "$app_dir/AppRun" <<EOF
#!/usr/bin/env bash
set -euo pipefail
HERE="\$(cd "\$(dirname "\$0")" && pwd)"
exec "\$HERE/usr/bin/${app_name}" "\$@"
EOF
  chmod +x "$app_dir/AppRun"

  cat > "$app_dir/${app_name}.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=${APP_DISPLAY_NAME}
Exec=${app_name}
Icon=${app_name}
Terminal=false
Categories=Utility;
EOF

  write_placeholder_icon "$app_dir/${app_name}.png"
  ln -s "${app_name}.png" "$app_dir/.DirIcon"

  if ARCH=x86_64 "$APPIMAGETOOL_BIN" "$app_dir" "$out_file"; then
    status=0
  else
    status=$?
  fi
  rm -rf "$app_dir"
  return "$status"
}

main() {
  ensure_tool dotnet
  export AVALONIA_TELEMETRY_OPTOUT

  if [[ -z "$GUI_PROJECT" ]]; then
    GUI_PROJECT="$(detect_gui_project)"
  fi

  if [[ "$GUI_PROJECT" != /* ]]; then
    GUI_PROJECT="$ROOT_DIR/$GUI_PROJECT"
  fi

  if [[ ! -f "$GUI_PROJECT" ]]; then
    fail "GUI project not found: $GUI_PROJECT"
  fi

  local version
  version="$(resolve_build_version)"

  local produce_appimage="0"
  if command -v "$APPIMAGETOOL_BIN" >/dev/null 2>&1; then
    produce_appimage="1"
  elif [[ "$APPIMAGE_REQUIRED" == "1" ]]; then
    fail "required tool not found: $APPIMAGETOOL_BIN"
  else
    warn "appimagetool not found; skipping AppImage artifact"
  fi

  local work_dir=""
  cleanup() {
    if [[ -n "${work_dir:-}" && -d "$work_dir" ]]; then
      rm -rf "$work_dir"
    fi
  }
  trap cleanup EXIT

  work_dir="$(mktemp -d)"
  local linux_publish_dir="$work_dir/publish-linux"
  local win_publish_dir="$work_dir/publish-win"

  if [[ "$CLEAN_ARTIFACTS" == "1" ]]; then
    rm -rf "$ARTIFACTS_DIR"
  fi
  mkdir -p "$ARTIFACTS_DIR"

  dotnet restore "$GUI_PROJECT"
  if [[ "$produce_appimage" == "1" ]]; then
    dotnet publish "$GUI_PROJECT" -c "$BUILD_CONFIGURATION" -r linux-x64 --self-contained true /p:PublishSingleFile=true /p:PublishTrimmed=false -o "$linux_publish_dir"
  fi
  dotnet publish "$GUI_PROJECT" -c "$BUILD_CONFIGURATION" -r win-x64 --self-contained true /p:PublishSingleFile=true /p:PublishTrimmed=false /p:IncludeNativeLibrariesForSelfExtract=true -o "$win_publish_dir"

  local win_sidecar_count
  win_sidecar_count="$(find "$win_publish_dir" -maxdepth 1 -type f \( -name "*.dll" -o -name "*.so" -o -name "*.dylib" \) | wc -l | tr -d '[:space:]')"
  if [[ "$win_sidecar_count" != "0" ]]; then
    fail "Windows single-file publish produced sidecar native libraries. Standalone .exe artifact would not launch by itself."
  fi

  local app_name
  app_name=""
  if [[ "$produce_appimage" == "1" ]]; then
    local app_binary
    app_binary="$(find "$linux_publish_dir" -maxdepth 1 -type f -executable ! -name '*.so' ! -name '*.dbg' ! -name 'createdump' | sort | head -n1)"
    if [[ -z "$app_binary" ]]; then
      if [[ "$APPIMAGE_REQUIRED" == "1" ]]; then
        fail "expected Linux executable missing in $linux_publish_dir"
      fi
      warn "Linux publish did not produce an executable; skipping AppImage artifact"
      produce_appimage="0"
    else
      app_name="$(basename "$app_binary")"
    fi
  fi

  local win_exe_src
  if [[ -n "$app_name" ]]; then
    win_exe_src="$(find "$win_publish_dir" -maxdepth 1 -type f -name "${app_name}.exe" | sort | head -n1)"
  else
    win_exe_src=""
  fi
  if [[ -z "$win_exe_src" ]]; then
    win_exe_src="$(find "$win_publish_dir" -maxdepth 1 -type f -name "*.exe" | sort | head -n1)"
  fi
  if [[ -z "$win_exe_src" ]]; then
    fail "Windows publish did not produce an .exe"
  fi
  if [[ -z "$app_name" ]]; then
    app_name="$(basename "${win_exe_src%.exe}")"
  fi

  cp "$win_exe_src" "$ARTIFACTS_DIR/${app_name}-win-x64-${version}.exe"

  if [[ "$produce_appimage" == "1" ]]; then
    local appimage_path="$ARTIFACTS_DIR/${app_name}-linux-x64-${version}.AppImage"
    if ! build_appimage "$app_name" "$linux_publish_dir" "$appimage_path"; then
      if [[ "$APPIMAGE_REQUIRED" == "1" ]]; then
        fail "failed to create AppImage artifact"
      fi
      warn "AppImage packaging failed; continuing without Linux artifact"
    fi
  fi

  echo "Artifacts created in $ARTIFACTS_DIR:"
  ls -1 "$ARTIFACTS_DIR"
}

main "$@"
