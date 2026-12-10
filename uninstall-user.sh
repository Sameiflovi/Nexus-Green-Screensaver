#!/usr/bin/env bash
set -euo pipefail

: "${HOME:?HOME debe estar definido}"

tools_dir="$HOME/.local/share/nexus-green/tools"
weather_script="$tools_dir/nexus_weather_config.py"
desktop_file="$HOME/.local/share/applications/nexus-weather.desktop"
config_dir="$HOME/.config/nexus-green"

rm -f -- "$desktop_file" "$weather_script"
rmdir -- "$tools_dir" 2>/dev/null || true

printf 'NEXUS Weather desinstalado para este usuario.\n'
printf 'Se eliminaron el lanzador y el archivo de la aplicación.\n'
printf 'Se conserva el directorio de configuración: %s\n' "$config_dir"
