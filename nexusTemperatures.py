#!/usr/bin/python3
"""Panel de temperaturas y pronóstico para NEXUS GREEN."""

import json
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk
from baseWindow import BaseWindow

LOCATION_FILE = Path.home() / ".config" / "nexus-green" / "weather.json"
POLL_SECONDS = 5
WEATHER_REFRESH_SECONDS = 900


def _weather_url(location):
    if not isinstance(location, dict):
        return None
    latitude = location.get("latitude")
    longitude = location.get("longitude")
    if latitude is None or longitude is None:
        return None

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": (
            "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "precipitation,weather_code,wind_speed_10m"
        ),
        "hourly": (
            "temperature_2m,apparent_temperature,precipitation_probability,"
            "weather_code"
        ),
        "daily": (
            "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max"
        ),
        "forecast_days": 3,
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "timezone": "auto",
    }
    return "https://api.open-meteo.com/v1/forecast?" + urlencode(params)


def _sensor_max(sensor_name):
    """Devuelve la mayor temperatura accesible del sensor indicado."""
    values = []
    root = Path("/sys/class/hwmon")

    try:
        devices = list(root.glob("hwmon*"))
    except OSError:
        return None

    for device in devices:
        try:
            name = (device / "name").read_text(encoding="utf-8").strip()
        except OSError:
            continue

        if name != sensor_name:
            continue

        for reading in device.glob("temp*_input"):
            try:
                value = int(reading.read_text().strip()) / 1000.0
                if -40 <= value <= 130:
                    values.append(value)
            except (OSError, ValueError):
                continue

    return max(values) if values else None


def _find_icon(names):
    """Busca un icono disponible en el tema de Linux Mint."""
    theme = Gtk.IconTheme.get_default()
    if theme is None:
        return None

    for name in names:
        try:
            if theme.has_icon(name):
                return name
        except Exception:
            continue

    return None


def _make_icon(names, fallback):
    name = _find_icon(names)

    if name:
        icon = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.DIALOG)
        icon.set_pixel_size(22)
    else:
        icon = Gtk.Label(label=fallback)

    icon.set_halign(Gtk.Align.CENTER)
    icon.get_style_context().add_class("nexus-temperature-icon")
    return icon


def _weather_icons(code):
    if code in (0, 1):
        return (("weather-clear-symbolic", "weather-clear"), "☀")
    if code in (2, 3, 45, 48):
        return (("weather-overcast-symbolic", "weather-overcast",
                 "weather-few-clouds-symbolic"), "☁")
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return (("weather-showers-symbolic", "weather-showers",
                 "weather-rain-symbolic"), "☂")
    if code in (71, 73, 75, 77, 85, 86):
        return (("weather-snow-symbolic", "weather-snow"), "❄")
    if code in (95, 96, 99):
        return (("weather-storm-symbolic", "weather-storm",
                 "weather-showers-symbolic"), "⚡")
    return (("weather-showers-symbolic", "weather-rain-symbolic"), "☂")


def _weather_description(code):
    descriptions = {
        0: "Despejado",
        1: "Mayormente despejado",
        2: "Parcialmente nublado",
        3: "Nublado",
        45: "Niebla",
        48: "Niebla con escarcha",
        51: "Llovizna ligera",
        53: "Llovizna moderada",
        55: "Llovizna intensa",
        56: "Llovizna helada ligera",
        57: "Llovizna helada intensa",
        61: "Lluvia ligera",
        63: "Lluvia moderada",
        65: "Lluvia intensa",
        66: "Lluvia helada ligera",
        67: "Lluvia helada intensa",
        71: "Nevada ligera",
        73: "Nevada moderada",
        75: "Nevada intensa",
        77: "Granos de nieve",
        80: "Chubascos ligeros",
        81: "Chubascos moderados",
        82: "Chubascos intensos",
        85: "Chubascos de nieve ligeros",
        86: "Chubascos de nieve intensos",
        95: "Tormenta eléctrica",
        96: "Tormenta con granizo ligero",
        99: "Tormenta con granizo intenso",
    }
    try:
        return descriptions.get(int(code), "Condición no disponible")
    except (TypeError, ValueError):
        return "Condición no disponible"


def _number(value, suffix=""):
    try:
        if value is None:
            return "—"
        return f"{int(round(float(value)))}{suffix}"
    except (TypeError, ValueError):
        return "—"


class TemperaturePanel(BaseWindow):
    """Panel térmico original con modal meteorológico horizontal integrado."""

    BASE_WIDTH = 520
    MODAL_WIDTH = 860

    def __init__(self):
        super(TemperaturePanel, self).__init__()

        # El contenedor exterior es transparente. El estilo original del panel
        # se aplica únicamente a base_panel, conservando su apariencia.
        self.set_size_request(self.BASE_WIDTH, -1)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.END)

        self._destroyed = False
        self._weather_pending = False
        self._last_weather_request = -WEATHER_REFRESH_SECONDS
        self._poll_id = None
        self._weather_data = None
        self._details_open = False
        self._stage = None
        self._stage_button_handler = None
        self._stage_key_handler = None
        self._stage_motion_handler = None
        self._details_idle_check_id = None
        self._details_last_activity = 0.0
        self._hour_scroll_animation_id = None
        self._hour_scroll_animation_from = 0.0
        self._hour_scroll_animation_to = 0.0
        self._hour_scroll_animation_start = 0.0
        self.current_location = self._load_location()

        self.content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8,
        )
        self.add(self.content)

        # El modal se coloca ANTES de la tarjeta permanente. Al expandirse,
        # Stage mantiene la tarjeta inferior en su posición habitual.
        self.details_revealer = Gtk.Revealer()
        self.details_revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_UP
        )
        self.details_revealer.set_transition_duration(220)
        self.details_revealer.set_reveal_child(False)

        self.details_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=9,
        )
        self.details_box.set_size_request(self.BASE_WIDTH, -1)
        self.details_box.set_halign(Gtk.Align.CENTER)
        self.details_box.get_style_context().add_class("nexus-weather-details")
        self.details_revealer.add(self.details_box)
        self.content.pack_start(self.details_revealer, False, False, 0)

        self.base_panel = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=9,
        )
        self.base_panel.set_size_request(self.BASE_WIDTH, -1)
        self.base_panel.set_halign(Gtk.Align.CENTER)
        self.base_panel.get_style_context().add_class("nexus-temperature-panel")
        self.content.pack_start(self.base_panel, False, False, 0)

        self._build_base_panel()
        self._build_details()

        self.connect("hide", self._on_panel_hide)
        self.connect("destroy", self._on_destroy)

        self._refresh_local_temperatures()
        self._maybe_request_weather(force=True)
        self._poll_id = GLib.timeout_add_seconds(POLL_SECONDS, self._tick)

    def _build_base_panel(self):
        heading = Gtk.Label(label="Temperaturas")
        heading.set_halign(Gtk.Align.CENTER)
        heading.get_style_context().add_class("nexus-temperature-title")
        self.base_panel.pack_start(heading, False, False, 0)

        cards = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
        )
        self.base_panel.pack_start(cards, False, False, 0)

        self.cpu_value, self.cpu_icon = self._make_tile(
            cards,
            "Procesador",
            ("cpu-symbolic", "computer-symbolic",
             "utilities-system-monitor-symbolic"),
            "▦",
        )

        self.disk_value, self.disk_icon = self._make_tile(
            cards,
            "SSD",
            ("drive-harddisk-solidstate-symbolic",
             "drive-harddisk-symbolic", "drive-harddisk"),
            "▤",
        )

        # La tarjeta sigue diciendo Ambiente y conserva las dimensiones y
        # estructura originales; solo se convierte en un botón invisible.
        self.weather_value, self.weather_icon = self._make_tile(
            cards,
            "Ambiente",
            ("weather-overcast-symbolic", "weather-clouds-symbolic",
             "weather-few-clouds-symbolic"),
            "☁",
            clickable=True,
        )

        self.source_label = Gtk.Label(
            label=""
        )
        self.source_label.set_halign(Gtk.Align.CENTER)
        self.source_label.get_style_context().add_class(
            "nexus-temperature-source"
        )
        self.base_panel.pack_start(self.source_label, False, False, 0)
        self._update_source_label()

    def _make_tile(self, parent, title, icon_names, fallback, clickable=False):
        tile = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4,
        )
        tile.set_size_request(148, 94)
        tile.set_halign(Gtk.Align.FILL)
        tile.set_valign(Gtk.Align.FILL)
        tile.get_style_context().add_class("nexus-temperature-tile")

        icon = _make_icon(icon_names, fallback)
        tile.pack_start(icon, False, False, 0)

        label = Gtk.Label(label=title)
        label.set_halign(Gtk.Align.CENTER)
        label.set_justify(Gtk.Justification.CENTER)
        label.get_style_context().add_class("nexus-temperature-label")
        tile.pack_start(label, False, False, 0)

        value = Gtk.Label(label="— °C")
        value.set_halign(Gtk.Align.CENTER)
        value.get_style_context().add_class("nexus-temperature-value")
        tile.pack_start(value, False, False, 0)

        if clickable:
            button = Gtk.Button()
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_focus_on_click(False)
            button.set_can_focus(False)
            button.set_tooltip_text("Abrir pronóstico meteorológico")
            button.get_style_context().add_class(
                "nexus-temperature-tile-button"
            )
            button.add(tile)
            button.connect("clicked", self._toggle_details)
            parent.pack_start(button, True, True, 0)
        else:
            parent.pack_start(tile, True, True, 0)

        return value, icon

    def _build_details(self):
        header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
        )
        self.details_box.pack_start(header, False, False, 0)

        title = Gtk.Label(label="NEXUS WEATHER")
        title.set_halign(Gtk.Align.START)
        title.get_style_context().add_class("nexus-weather-heading")
        header.pack_start(title, True, True, 0)

        self.close_button = Gtk.Button.new_with_label("×")
        self.close_button.set_relief(Gtk.ReliefStyle.NONE)
        self.close_button.set_focus_on_click(False)
        self.close_button.set_tooltip_text("Cerrar pronóstico")
        self.close_button.get_style_context().add_class(
            "nexus-weather-close"
        )
        self.close_button.connect(
            "clicked", lambda _button: self._set_details_open(False)
        )
        header.pack_end(self.close_button, False, False, 0)

        body = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
        )
        self.details_box.pack_start(body, True, True, 0)

        current_column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=7,
        )
        current_column.set_size_request(250, -1)
        current_column.get_style_context().add_class(
            "nexus-weather-current-column"
        )
        body.pack_start(current_column, False, False, 0)

        self.current_condition = Gtk.Label(
            label="Consultando condiciones…"
        )
        self.current_condition.set_halign(Gtk.Align.START)
        self.current_condition.set_line_wrap(True)
        self.current_condition.get_style_context().add_class(
            "nexus-weather-condition"
        )
        current_column.pack_start(self.current_condition, False, False, 0)

        current_values = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=7,
        )
        current_column.pack_start(current_values, False, False, 0)
        self.current_temperature = self._make_current_value(
            current_values, "Temperatura"
        )
        self.current_apparent = self._make_current_value(
            current_values, "Sensación térmica"
        )

        metrics = Gtk.Grid()
        metrics.set_column_spacing(7)
        metrics.set_row_spacing(6)
        current_column.pack_start(metrics, False, False, 0)
        self.humidity_value = self._make_metric(
            metrics, "Humedad", 0, 0
        )
        self.wind_value = self._make_metric(
            metrics, "Viento", 1, 0
        )
        self.precipitation_value = self._make_metric(
            metrics, "Precipitación", 0, 1
        )
        self.rain_probability_value = self._make_metric(
            metrics, "Prob. de lluvia", 1, 1
        )

        forecast_column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=6,
        )
        forecast_column.set_hexpand(True)
        body.pack_start(forecast_column, True, True, 0)

        hourly_title = Gtk.Label(label="PRÓXIMAS 24 HORAS")
        hourly_title.set_halign(Gtk.Align.START)
        hourly_title.get_style_context().add_class(
            "nexus-weather-section-title"
        )
        forecast_column.pack_start(hourly_title, False, False, 0)

        self.hourly_scroll = Gtk.ScrolledWindow()
        self.hourly_scroll.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER
        )
        self.hourly_scroll.set_shadow_type(Gtk.ShadowType.NONE)
        self.hourly_scroll.set_size_request(560, 91)
        self.hourly_scroll.get_style_context().add_class(
            "nexus-weather-hour-scroll"
        )
        forecast_column.pack_start(self.hourly_scroll, False, False, 0)

        self.hourly_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
        )
        self.hourly_scroll.add(self.hourly_box)
        self.hourly_scroll.add_events(Gdk.EventMask.SCROLL_MASK)
        self.hourly_scroll.connect(
            "scroll-event", self._on_hourly_scroll
        )

        daily_title = Gtk.Label(label="PRÓXIMOS 3 DÍAS")
        daily_title.set_halign(Gtk.Align.START)
        daily_title.get_style_context().add_class(
            "nexus-weather-section-title"
        )
        forecast_column.pack_start(daily_title, False, False, 0)

        self.daily_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=7,
        )
        forecast_column.pack_start(self.daily_box, False, False, 0)

        footer = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
        )
        self.details_box.pack_start(footer, False, False, 0)

        self.details_status = Gtk.Label(
            label="Pronóstico de las próximas 24 horas"
        )
        self.details_status.set_halign(Gtk.Align.START)
        self.details_status.get_style_context().add_class(
            "nexus-weather-status"
        )
        footer.pack_start(self.details_status, True, True, 0)

        attribution = Gtk.Label(label="Datos meteorológicos: Open-Meteo")
        attribution.set_halign(Gtk.Align.END)
        attribution.get_style_context().add_class(
            "nexus-weather-attribution"
        )
        footer.pack_end(attribution, False, False, 0)

    def _make_current_value(self, parent, title):
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
        )
        box.set_hexpand(True)
        box.get_style_context().add_class("nexus-weather-current-tile")
        parent.pack_start(box, True, True, 0)

        name = Gtk.Label(label=title)
        name.set_halign(Gtk.Align.START)
        name.set_line_wrap(True)
        name.get_style_context().add_class("nexus-weather-metric-title")
        box.pack_start(name, False, False, 0)

        value = Gtk.Label(label="— °C")
        value.set_halign(Gtk.Align.START)
        value.get_style_context().add_class(
            "nexus-weather-current-value"
        )
        box.pack_start(value, False, False, 0)
        return value

    def _make_metric(self, grid, title, column, row):
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
        )
        box.get_style_context().add_class("nexus-weather-metric")
        grid.attach(box, column, row, 1, 1)

        name = Gtk.Label(label=title)
        name.set_halign(Gtk.Align.START)
        name.get_style_context().add_class("nexus-weather-metric-title")
        box.pack_start(name, False, False, 0)

        value = Gtk.Label(label="—")
        value.set_halign(Gtk.Align.START)
        value.get_style_context().add_class("nexus-weather-metric-value")
        box.pack_start(value, False, False, 0)
        return value

    def _find_stage(self):
        parent = self.get_parent()
        while parent is not None:
            if (hasattr(parent, "event_handler") and
                    hasattr(parent, "position_overlay_child")):
                return parent
            parent = parent.get_parent()
        return None

    # NEXUS GREEN: cierre automático por inactividad del modal.
    def _note_details_activity(self):
        if self._details_open:
            self._details_last_activity = time.monotonic()

    def _start_details_idle_timer(self):
        self._details_last_activity = time.monotonic()
        if self._details_idle_check_id is None:
            self._details_idle_check_id = GLib.timeout_add_seconds(
                1, self._check_details_idle
            )

    def _stop_details_idle_timer(self):
        source_id = self._details_idle_check_id
        if source_id is not None:
            try:
                GLib.source_remove(source_id)
            except GLib.Error:
                pass
            self._details_idle_check_id = None

    def _check_details_idle(self):
        if self._destroyed or not self._details_open:
            self._details_idle_check_id = None
            return GLib.SOURCE_REMOVE

        if time.monotonic() - self._details_last_activity >= 30:
            self._details_idle_check_id = None
            self._set_details_open(False)
            return GLib.SOURCE_REMOVE

        return GLib.SOURCE_CONTINUE

    def _connect_stage_handlers(self):
        stage = self._find_stage()
        if stage is None:
            return
        if self._stage is stage:
            return
        self._disconnect_stage_handlers()
        try:
            self._stage = stage
            self._stage_button_handler = stage.connect(
                "button-press-event", self._on_stage_button_press
            )
            self._stage_key_handler = stage.connect(
                "key-press-event", self._on_stage_key_press
            )
            self._stage_motion_handler = stage.connect(
                "motion-notify-event", self._on_stage_motion
            )
        except Exception:
            self._disconnect_stage_handlers()

    def _disconnect_stage_handlers(self):
        stage = self._stage
        if stage is not None:
            for handler in (
                self._stage_button_handler,
                self._stage_key_handler,
                self._stage_motion_handler,
            ):
                if handler is not None:
                    try:
                        stage.disconnect(handler)
                    except (TypeError, RuntimeError):
                        pass
        self._stage = None
        self._stage_button_handler = None
        self._stage_key_handler = None
        self._stage_motion_handler = None

    def _on_stage_key_press(self, _stage, event):
        if not self._details_open:
            return False

        if event.keyval == Gdk.KEY_Escape:
            self._set_details_open(False)
            return True

        self._note_details_activity()
        return False

    def _on_stage_motion(self, stage, event):
        """Reinicia el contador solo al mover el cursor sobre el modal."""
        if not self._details_open:
            return False

        point = self._event_coordinates_in_stage(event, stage)
        if point is None:
            return False

        try:
            translated = self.details_box.translate_coordinates(
                stage, 0, 0
            )
            if not translated or not translated[0]:
                return False

            allocation = self.details_box.get_allocation()
            left = float(translated[1])
            top = float(translated[2])

            inside = (
                left <= point[0] <= left + allocation.width and
                top <= point[1] <= top + allocation.height
            )
        except Exception:
            return False

        if inside:
            self._note_details_activity()

        return False

    @staticmethod
    def _event_coordinates_in_stage(event, stage):
        try:
            result = event.get_root_coords()
            if result and len(result) == 3 and result[0]:
                window = stage.get_window()
                if window is not None:
                    origin = window.get_origin()
                    if origin and len(origin) >= 3 and origin[0]:
                        return (
                            float(result[1] - origin[1]),
                            float(result[2] - origin[2]),
                        )
        except Exception:
            pass
        return None

    def _on_stage_button_press(self, stage, event):
        if not self._details_open or getattr(event, "button", 0) != 1:
            return False

        point = self._event_coordinates_in_stage(event, stage)
        if point is None:
            # Si no podemos comprobar las coordenadas, no interceptamos el clic.
            return False

        try:
            translated = self.details_box.translate_coordinates(
                stage, 0, 0
            )
            if not translated or not translated[0]:
                return False
            allocation = self.details_box.get_allocation()
            left = float(translated[1])
            top = float(translated[2])
            inside = (
                left <= point[0] <= left + allocation.width and
                top <= point[1] <= top + allocation.height
            )
        except Exception:
            return False

        if inside:
            self._note_details_activity()
            return False

        self._set_details_open(False)
        return True

    # NEXUS GREEN: animación suave del pronóstico horario.
    def _stop_hourly_scroll_animation(self):
        source_id = self._hour_scroll_animation_id
        if source_id is not None:
            try:
                GLib.source_remove(source_id)
            except GLib.Error:
                pass
            self._hour_scroll_animation_id = None

    def _animate_hourly_scroll(self):
        if self._destroyed:
            self._hour_scroll_animation_id = None
            return GLib.SOURCE_REMOVE

        adjustment = self.hourly_scroll.get_hadjustment()
        duration = 0.26
        progress = (
            time.monotonic() - self._hour_scroll_animation_start
        ) / duration

        if progress >= 1.0:
            adjustment.set_value(self._hour_scroll_animation_to)
            self._hour_scroll_animation_id = None
            return GLib.SOURCE_REMOVE

        progress = max(0.0, min(1.0, progress))
        eased = progress * progress * (3.0 - 2.0 * progress)

        value = (
            self._hour_scroll_animation_from
            + (
                self._hour_scroll_animation_to
                - self._hour_scroll_animation_from
            ) * eased
        )

        adjustment.set_value(value)
        return GLib.SOURCE_CONTINUE

    def _on_hourly_scroll(self, widget, event):
        """Desplazamiento horizontal animado mediante la rueda."""
        self._note_details_activity()
        adjustment = widget.get_hadjustment()
        direction = event.direction
        amount = 0.0

        if direction == Gdk.ScrollDirection.SMOOTH:
            try:
                has_deltas, delta_x, delta_y = event.get_scroll_deltas()
            except (AttributeError, TypeError):
                return Gdk.EVENT_PROPAGATE

            if not has_deltas:
                return Gdk.EVENT_PROPAGATE

            delta = delta_x if abs(delta_x) > abs(delta_y) else delta_y
            if delta == 0:
                return Gdk.EVENT_PROPAGATE

            amount = delta * 54.0

        elif direction == Gdk.ScrollDirection.UP:
            amount = -54.0
        elif direction == Gdk.ScrollDirection.DOWN:
            amount = 54.0
        elif direction == Gdk.ScrollDirection.LEFT:
            amount = -54.0
        elif direction == Gdk.ScrollDirection.RIGHT:
            amount = 54.0
        else:
            return Gdk.EVENT_PROPAGATE

        lower = adjustment.get_lower()
        upper = max(
            lower,
            adjustment.get_upper() - adjustment.get_page_size()
        )
        current = adjustment.get_value()

        base = (
            self._hour_scroll_animation_to
            if self._hour_scroll_animation_id is not None
            else current
        )
        target = max(lower, min(upper, base + amount))

        if abs(target - current) < 0.5:
            self._stop_hourly_scroll_animation()
            return Gdk.EVENT_STOP

        self._hour_scroll_animation_from = current
        self._hour_scroll_animation_to = target
        self._hour_scroll_animation_start = time.monotonic()

        if self._hour_scroll_animation_id is None:
            self._hour_scroll_animation_id = GLib.timeout_add(
                16, self._animate_hourly_scroll
            )

        return Gdk.EVENT_STOP

    def _toggle_details(self, _button=None):
        self._set_details_open(not self._details_open)

    def _set_details_open(self, opened):
        opened = bool(opened)
        if opened == self._details_open:
            return

        self._details_open = opened
        if opened:
            self._start_details_idle_timer()
            self.details_box.set_size_request(self.MODAL_WIDTH, -1)
            self.set_size_request(self.MODAL_WIDTH, -1)
            self.queue_resize()
            self.details_revealer.set_reveal_child(True)
            self._connect_stage_handlers()
            if self._weather_data is None:
                self._maybe_request_weather(force=True)
        else:
            self._stop_details_idle_timer()
            self._stop_hourly_scroll_animation()
            self.details_revealer.set_reveal_child(False)
            self._disconnect_stage_handlers()
            self.details_box.set_size_request(self.BASE_WIDTH, -1)
            self.set_size_request(self.BASE_WIDTH, -1)
            self.queue_resize()

    def _load_location(self):
        try:
            payload = json.loads(LOCATION_FILE.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                return None
            favorites = payload.get("favorites")
            if not isinstance(favorites, list) or not favorites:
                return None

            favorite = favorites[0]
            if not isinstance(favorite, dict):
                return None

            name = favorite.get("name")
            latitude = favorite.get("latitude")
            longitude = favorite.get("longitude")
            timezone = favorite.get("timezone")
            if (
                not isinstance(name, str)
                or not name.strip()
                or isinstance(latitude, bool)
                or not isinstance(latitude, (int, float))
                or not -90 <= latitude <= 90
                or isinstance(longitude, bool)
                or not isinstance(longitude, (int, float))
                or not -180 <= longitude <= 180
                or not isinstance(timezone, str)
                or not timezone.strip()
            ):
                return None

            return {
                "name": name.strip(),
                "latitude": latitude,
                "longitude": longitude,
                "timezone": timezone.strip(),
            }
        except (OSError, UnicodeError, ValueError, TypeError):
            return None

    def _update_source_label(self):
        if self.current_location is None:
            self.source_label.set_text("")
            return
        name = self.current_location["name"].upper()
        self.source_label.set_text(f"{name} · HP G62-143CL")

    @staticmethod
    def _format_temperature(value):
        try:
            if value is None:
                return "— °C"
            return "{} °C".format(int(round(float(value))))
        except (TypeError, ValueError):
            return "— °C"

    def _refresh_local_temperatures(self):
        self.cpu_value.set_text(
            self._format_temperature(_sensor_max("coretemp"))
        )
        self.disk_value.set_text(
            self._format_temperature(_sensor_max("drivetemp"))
        )

    def _tick(self):
        if self._destroyed:
            return GLib.SOURCE_REMOVE
        self._refresh_local_temperatures()
        self._maybe_request_weather()
        return GLib.SOURCE_CONTINUE

    def _maybe_request_weather(self, force=False):
        if _weather_url(self.current_location) is None:
            self._weather_pending = False
            self.weather_value.set_text("Configura una ciudad")
            self.current_condition.set_text("Configura una ciudad")
            self.details_status.set_text("Configura una ciudad")
            return

        now = time.monotonic()
        if self._weather_pending:
            return
        if not force and now - self._last_weather_request < WEATHER_REFRESH_SECONDS:
            return

        self._last_weather_request = now
        self._weather_pending = True
        location = self.current_location
        threading.Thread(
            target=self._fetch_weather,
            args=(location,),
            name="nexus-weather",
            daemon=True,
        ).start()

    def _fetch_weather(self, location):
        try:
            request = Request(
                _weather_url(location),
                headers={
                    "User-Agent": "NEXUS-GREEN/1.0 (personal desktop widget)"
                },
            )
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))

            if not isinstance(payload.get("current"), dict):
                raise ValueError("La API no devolvió condiciones actuales")
            GLib.idle_add(self._apply_weather, payload, location)
        except Exception:
            GLib.idle_add(self._weather_failed, location)

    def _apply_weather(self, payload, location):
        self._weather_pending = False
        if self._destroyed:
            return GLib.SOURCE_REMOVE

        if location != self.current_location:
            self._maybe_request_weather(force=True)
            return GLib.SOURCE_REMOVE

        current = payload.get("current", {})
        temperature = current.get("temperature_2m")
        apparent = current.get("apparent_temperature")
        code = current.get("weather_code", -1)

        self.weather_value.set_text(self._format_temperature(temperature))
        icon_names, fallback = _weather_icons(code)
        if isinstance(self.weather_icon, Gtk.Image):
            name = _find_icon(icon_names)
            if name:
                self.weather_icon.set_from_icon_name(
                    name, Gtk.IconSize.DIALOG
                )
        elif isinstance(self.weather_icon, Gtk.Label):
            self.weather_icon.set_text(fallback)

        location_name = location["name"]
        self.current_condition.set_text(
            f"{_weather_description(code)} · {location_name}"
        )
        self.current_temperature.set_text(
            self._format_temperature(temperature)
        )
        self.current_apparent.set_text(
            self._format_temperature(apparent)
        )
        self.humidity_value.set_text(
            _number(current.get("relative_humidity_2m"), "%")
        )
        self.wind_value.set_text(
            _number(current.get("wind_speed_10m"), " km/h")
        )
        self.precipitation_value.set_text(
            _number(current.get("precipitation"), " mm")
        )

        daily_probability = payload.get("daily", {}).get(
            "precipitation_probability_max", []
        )
        self.rain_probability_value.set_text(
            _number(
                daily_probability[0] if daily_probability else None,
                "% máx. hoy",
            )
        )

        self._weather_data = payload
        self._render_hourly(payload.get("hourly", {}))
        self._render_daily(payload.get("daily", {}))
        self.details_status.set_text(
            "Actualizado a las {} · hora local".format(
                datetime.now().strftime("%H:%M")
            )
        )
        return GLib.SOURCE_REMOVE

    def _render_hourly(self, hourly):
        for child in self.hourly_box.get_children():
            self.hourly_box.remove(child)

        times = hourly.get("time", [])
        temperatures = hourly.get("temperature_2m", [])
        apparent = hourly.get("apparent_temperature", [])
        probabilities = hourly.get("precipitation_probability", [])
        codes = hourly.get("weather_code", [])

        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        end = now + timedelta(hours=24)
        count = 0

        for index, raw_time in enumerate(times):
            try:
                hour = datetime.fromisoformat(raw_time)
            except (TypeError, ValueError):
                continue
            if hour < now or hour >= end:
                continue

            card = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=3,
            )
            card.set_size_request(52, 76)
            card.get_style_context().add_class("nexus-weather-hour-card")

            time_label = Gtk.Label(label=hour.strftime("%H:%M"))
            time_label.get_style_context().add_class("nexus-weather-hour-time")
            card.pack_start(time_label, False, False, 0)

            code = codes[index] if index < len(codes) else -1
            _names, symbol = _weather_icons(code)
            icon = Gtk.Label(label=symbol)
            icon.get_style_context().add_class("nexus-weather-hour-icon")
            card.pack_start(icon, False, False, 0)

            temp = temperatures[index] if index < len(temperatures) else None
            temp_label = Gtk.Label(label=_number(temp, "°"))
            temp_label.get_style_context().add_class("nexus-weather-hour-temp")
            card.pack_start(temp_label, False, False, 0)

            chance = probabilities[index] if index < len(probabilities) else None
            rain_label = Gtk.Label(label=_number(chance, "%"))
            rain_label.get_style_context().add_class("nexus-weather-hour-rain")
            card.pack_start(rain_label, False, False, 0)

            self.hourly_box.pack_start(card, False, False, 0)
            count += 1

        if count == 0:
            empty = Gtk.Label(label="Pronóstico horario no disponible")
            empty.get_style_context().add_class("nexus-weather-status")
            self.hourly_box.pack_start(empty, False, False, 8)

        self.hourly_box.show_all()

    def _render_daily(self, daily):
        for child in self.daily_box.get_children():
            self.daily_box.remove(child)

        dates = daily.get("time", [])
        codes = daily.get("weather_code", [])
        highs = daily.get("temperature_2m_max", [])
        lows = daily.get("temperature_2m_min", [])
        rain = daily.get("precipitation_probability_max", [])
        today = date.today()
        weekdays = (
            "Lunes", "Martes", "Miércoles", "Jueves",
            "Viernes", "Sábado", "Domingo",
        )

        for index, raw_date in enumerate(dates[:3]):
            try:
                day = date.fromisoformat(raw_date)
            except (TypeError, ValueError):
                continue

            if day == today:
                day_name = "HOY"
            elif day == today + timedelta(days=1):
                day_name = "MAÑANA"
            else:
                day_name = weekdays[day.weekday()].upper()

            code = codes[index] if index < len(codes) else -1
            _names, symbol = _weather_icons(code)
            high = highs[index] if index < len(highs) else None
            low = lows[index] if index < len(lows) else None
            chance = rain[index] if index < len(rain) else None

            card = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL,
                spacing=3,
            )
            card.set_size_request(174, 62)
            card.get_style_context().add_class("nexus-weather-day-card")

            top = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL,
                spacing=6,
            )
            card.pack_start(top, False, False, 0)

            day_label = Gtk.Label(label=day_name)
            day_label.set_halign(Gtk.Align.START)
            day_label.get_style_context().add_class("nexus-weather-day-name")
            top.pack_start(day_label, True, True, 0)

            icon_label = Gtk.Label(label=symbol)
            icon_label.get_style_context().add_class("nexus-weather-day-icon")
            top.pack_end(icon_label, False, False, 0)

            temps = Gtk.Label(
                label="Máx. {}  ·  Mín. {}".format(
                    _number(high, "°"), _number(low, "°")
                )
            )
            temps.set_halign(Gtk.Align.START)
            temps.get_style_context().add_class("nexus-weather-day-temps")
            card.pack_start(temps, False, False, 0)

            rain_label = Gtk.Label(
                label="Lluvia: {}".format(_number(chance, "%"))
            )
            rain_label.set_halign(Gtk.Align.START)
            rain_label.get_style_context().add_class("nexus-weather-day-rain")
            card.pack_start(rain_label, False, False, 0)

            self.daily_box.pack_start(card, False, False, 0)

        if not dates:
            self.daily_box.pack_start(
                Gtk.Label(label="Pronóstico diario no disponible"),
                False, False, 0,
            )

        self.daily_box.show_all()

    def _weather_failed(self, location):
        self._weather_pending = False
        if self._destroyed:
            return GLib.SOURCE_REMOVE

        if location != self.current_location:
            self._maybe_request_weather(force=True)
            return GLib.SOURCE_REMOVE

        self.details_status.set_text(
            "No se pudo actualizar el clima; se reintentará automáticamente."
        )
        self._last_weather_request = (
            time.monotonic() - WEATHER_REFRESH_SECONDS + 120
        )
        return GLib.SOURCE_REMOVE

    def _on_panel_hide(self, _widget):
        self._set_details_open(False)

    def _on_destroy(self, _widget):
        self._destroyed = True
        self._stop_details_idle_timer()
        self._disconnect_stage_handlers()
        self._stop_hourly_scroll_animation()
        if self._poll_id is not None:
            try:
                GLib.source_remove(self._poll_id)
            except GLib.Error:
                pass
            self._poll_id = None
