#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
: "${HOME:?HOME debe estar definido}"

tools_dir="$HOME/.local/share/nexus-green/tools"
applications_dir="$HOME/.local/share/applications"
config_dir="$HOME/.config/nexus-green"
weather_script="$tools_dir/nexus_weather_config.py"
desktop_template="$SCRIPT_DIR/data/nexus-weather.desktop"
desktop_target="$applications_dir/nexus-weather.desktop"

mkdir -p -- "$tools_dir" "$applications_dir" "$config_dir"
install -m 755 -- "$SCRIPT_DIR/tools/nexus_weather_config.py" "$weather_script"

desktop_tmp="$(mktemp "$applications_dir/.nexus-weather.desktop.XXXXXX")"
trap 'rm -f -- "$desktop_tmp"' EXIT
escaped_script="$(printf '%s' "$weather_script" | sed \
    -e 's/\\/\\\\/g' \
    -e 's/"/\\"/g' \
    -e 's/\$/\\$/g' \
    -e 's/`/\\`/g')"

while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == Exec=* ]]; then
        printf 'Exec=python3 "%s"\n' "$escaped_script"
    else
        printf '%s\n' "$line"
    fi
done < "$desktop_template" > "$desktop_tmp"

chmod 644 -- "$desktop_tmp"
mv -f -- "$desktop_tmp" "$desktop_target"
trap - EXIT

printf 'NEXUS Weather instalado para este usuario.\n'
printf 'Aplicación: %s\n' "$weather_script"
printf 'Lanzador: %s\n' "$desktop_target"
printf 'Directorio de configuración creado: %s\n' "$config_dir"
