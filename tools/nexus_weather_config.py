#!/usr/bin/env python3
"""Configuración independiente de favoritos del clima para NEXUS GREEN."""

import json
import math
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlencode
from urllib.request import Request, urlopen


CONFIG_PATH = Path.home() / ".config" / "nexus-green" / "weather.json"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
USER_AGENT = "NEXUS-GREEN/1.0 (personal desktop widget)"


def build_favorite(result):
    """Normaliza un resultado en los cuatro campos guardados por la app."""
    if not isinstance(result, dict):
        raise ValueError("El resultado debe ser un objeto")

    name = result.get("name")
    latitude = result.get("latitude")
    longitude = result.get("longitude")
    timezone = result.get("timezone")

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Falta el nombre del resultado")
    if (
        isinstance(latitude, bool)
        or not isinstance(latitude, (int, float))
        or not math.isfinite(float(latitude))
        or not -90 <= latitude <= 90
    ):
        raise ValueError("La latitud no es válida")
    if (
        isinstance(longitude, bool)
        or not isinstance(longitude, (int, float))
        or not math.isfinite(float(longitude))
        or not -180 <= longitude <= 180
    ):
        raise ValueError("La longitud no es válida")
    if not isinstance(timezone, str) or not timezone.strip():
        timezone = "auto"

    return {
        "name": name.strip(),
        "latitude": float(latitude),
        "longitude": float(longitude),
        "timezone": timezone.strip(),
    }


def _read_favorites(path):
    """Devuelve favoritos normalizados y si el archivo existente es inválido."""
    config_path = Path(path)
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], False
    except (OSError, UnicodeError, json.JSONDecodeError):
        return [], True

    if not isinstance(payload, dict):
        return [], True
    stored = payload.get("favorites")
    if not isinstance(stored, list):
        return [], True

    favorites = []
    invalid = False
    for item in stored:
        try:
            favorites.append(build_favorite(item))
        except (TypeError, ValueError, OverflowError):
            invalid = True
    return favorites, invalid


def load_favorites(path):
    """Lee favoritos; ante un archivo ausente o inválido devuelve una lista vacía."""
    favorites, _invalid = _read_favorites(path)
    return favorites


def save_favorites(path, favorites):
    """Guarda los favoritos mediante reemplazo atómico en el mismo directorio."""
    config_path = Path(path)
    normalized = [build_favorite(favorite) for favorite in favorites]
    config_path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(config_path.parent),
            prefix=f".{config_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(
                {"favorites": normalized},
                temporary_file,
                ensure_ascii=False,
                indent=2,
            )
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, config_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _same_place(first, second):
    return (
        first["latitude"] == second["latitude"]
        and first["longitude"] == second["longitude"]
    )


def toggle_favorite(favorites, result):
    """Quita un favorito existente o añade el resultado al final."""
    favorite = build_favorite(result)
    updated = [build_favorite(item) for item in favorites]
    for index, existing in enumerate(updated):
        if _same_place(existing, favorite):
            del updated[index]
            return updated
    updated.append(favorite)
    return updated


class WeatherConfigWindow:
    """Ventana GTK independiente para buscar y ordenar favoritos del clima."""

    def __init__(self, config_path=None):
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk

        self.GLib = GLib
        self.Gtk = Gtk
        self.config_path = Path(config_path) if config_path else CONFIG_PATH
        self.favorites, invalid_config = _read_favorites(self.config_path)
        self._config_invalid = invalid_config
        self._overwrite_confirmed = False
        self.search_results = []
        self.search_generation = 0

        self.window = Gtk.Window(title="NEXUS Weather (beta)")
        self.window.set_default_size(620, 720)
        self.window.set_border_width(14)

        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
        )
        self.window.add(content)

        search_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
        )
        content.pack_start(search_row, False, False, 0)

        self.search_entry = Gtk.Entry()
        self.search_entry.set_placeholder_text("Nombre de ciudad")
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("activate", self._start_search)
        search_row.pack_start(self.search_entry, True, True, 0)

        self.search_button = Gtk.Button.new_with_label("Buscar")
        self.search_button.connect("clicked", self._start_search)
        search_row.pack_start(self.search_button, False, False, 0)

        self.warning_label = Gtk.Label(label="")
        self.warning_label.set_halign(Gtk.Align.START)
        self.warning_label.set_line_wrap(True)
        content.pack_start(self.warning_label, False, False, 0)
        if invalid_config:
            self.warning_label.set_text(
                "La configuración existente contiene datos inválidos."
            )

        self.status_label = Gtk.Label(label="")
        self.status_label.set_halign(Gtk.Align.START)
        content.pack_start(self.status_label, False, False, 0)

        results_title = Gtk.Label(label="Resultados")
        results_title.set_halign(Gtk.Align.START)
        content.pack_start(results_title, False, False, 0)
        self.results_list = self._make_list(content, 230)

        favorites_title = Gtk.Label(label="Favoritos")
        favorites_title.set_halign(Gtk.Align.START)
        content.pack_start(favorites_title, False, False, 0)
        self.favorites_list = self._make_list(content, 220)
        self._render_favorites()

    def _make_list(self, parent, min_height):
        Gtk = self.Gtk
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC,
            Gtk.PolicyType.AUTOMATIC,
        )
        scroller.set_min_content_height(min_height)
        list_box = Gtk.ListBox()
        list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        scroller.add(list_box)
        parent.pack_start(scroller, True, True, 0)
        return list_box

    @staticmethod
    def _clear_list(list_box):
        for child in list_box.get_children():
            list_box.remove(child)

    @staticmethod
    def _result_label(result):
        parts = []
        for key in ("name", "admin1", "country"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        return " · ".join(parts)

    def _is_favorite(self, result):
        try:
            candidate = build_favorite(result)
        except (TypeError, ValueError, OverflowError):
            return False
        return any(_same_place(item, candidate) for item in self.favorites)

    def _start_search(self, *_args):
        query = self.search_entry.get_text().strip()
        if not query:
            self.status_label.set_text("Escribe un término de búsqueda")
            return

        self.search_generation += 1
        generation = self.search_generation
        self.search_button.set_sensitive(False)
        self.status_label.set_text("Buscando…")
        thread = threading.Thread(
            target=self._search_worker,
            args=(query, generation),
            name="nexus-weather-geocoding",
            daemon=True,
        )
        thread.start()

    def _search_worker(self, query, generation):
        try:
            query_url = GEOCODING_URL + "?" + urlencode(
                {
                    "name": query,
                    "count": 10,
                    "language": "es",
                    "format": "json",
                }
            )
            request = Request(query_url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            results = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(results, list):
                results = []
            valid_results = []
            for result in results:
                if not isinstance(result, dict):
                    continue
                try:
                    build_favorite(result)
                except (TypeError, ValueError, OverflowError):
                    continue
                valid_results.append(result)
            status = "" if valid_results else "Sin resultados"
        except Exception:
            valid_results = []
            status = "Sin conexión"

        self.GLib.idle_add(
            self._finish_search,
            generation,
            valid_results,
            status,
        )

    def _finish_search(self, generation, results, status):
        if generation != self.search_generation:
            return False

        self.search_button.set_sensitive(True)
        self.search_results = results
        self.status_label.set_text(status)
        self._render_results()
        return False

    def _render_results(self):
        self._clear_list(self.results_list)
        Gtk = self.Gtk
        for result in self.search_results:
            row = Gtk.ListBoxRow()
            row_content = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL,
                spacing=8,
            )
            row_content.set_border_width(4)
            row.add(row_content)

            label = Gtk.Label(label=self._result_label(result))
            label.set_halign(Gtk.Align.START)
            label.set_line_wrap(True)
            label.set_xalign(0.0)
            label.set_hexpand(True)
            row_content.pack_start(label, True, True, 0)

            star = Gtk.Button.new_with_label(
                "★" if self._is_favorite(result) else "☆"
            )
            star.set_tooltip_text(
                "Quitar de favoritos"
                if self._is_favorite(result)
                else "Añadir a favoritos"
            )
            star.connect("clicked", self._toggle_result, result)
            row_content.pack_end(star, False, False, 0)
            self.results_list.add(row)

        self.results_list.show_all()

    def _toggle_result(self, _button, result):
        try:
            updated = toggle_favorite(self.favorites, result)
        except (TypeError, ValueError, OverflowError):
            self.status_label.set_text("No se pudo actualizar el favorito")
            return
        self._save_change(updated)

    def _remove_favorite(self, _button, favorite):
        try:
            updated = toggle_favorite(self.favorites, favorite)
        except (TypeError, ValueError, OverflowError):
            self.status_label.set_text("No se pudo quitar el favorito")
            return
        self._save_change(updated)

    def _save_change(self, updated):
        if self._config_invalid and not self._overwrite_confirmed:
            dialog = self.Gtk.MessageDialog(
                transient_for=self.window,
                flags=self.Gtk.DialogFlags.MODAL,
                message_type=self.Gtk.MessageType.WARNING,
                buttons=self.Gtk.ButtonsType.YES_NO,
                text="La configuración existente contiene datos inválidos.",
            )
            dialog.format_secondary_text(
                "Al guardar se reemplazará el archivo existente. ¿Deseas continuar?"
            )
            response = dialog.run()
            dialog.destroy()
            if response != self.Gtk.ResponseType.YES:
                self.status_label.set_text(
                    "Cambio cancelado: no se reemplazó la configuración"
                )
                return
            self._overwrite_confirmed = True

        try:
            save_favorites(self.config_path, updated)
        except (OSError, TypeError, ValueError, OverflowError):
            self.status_label.set_text("No se pudieron guardar los favoritos")
            return

        self.favorites = updated
        self._config_invalid = False
        self.warning_label.set_text("")
        self.status_label.set_text("Favoritos guardados")
        self._render_favorites()
        self._render_results()

    def _render_favorites(self):
        Gtk = self.Gtk
        self._clear_list(self.favorites_list)
        for index, favorite in enumerate(self.favorites):
            row = Gtk.ListBoxRow()
            row_content = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL,
                spacing=8,
            )
            row_content.set_border_width(4)
            row.add(row_content)

            name = favorite["name"]
            if index == 0:
                name += " (principal)"
            label = Gtk.Label(label=name)
            label.set_halign(Gtk.Align.START)
            label.set_line_wrap(True)
            label.set_xalign(0.0)
            label.set_hexpand(True)
            row_content.pack_start(label, True, True, 0)

            remove_button = Gtk.Button.new_with_label("Quitar")
            remove_button.connect("clicked", self._remove_favorite, favorite)
            row_content.pack_end(remove_button, False, False, 0)
            self.favorites_list.add(row)
        self.favorites_list.show_all()

    def show(self):
        self.window.show_all()


def main():
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    app = WeatherConfigWindow()
    app.window.connect("destroy", lambda *_args: Gtk.main_quit())
    app.show()
    Gtk.main()


if __name__ == "__main__":
    main()
