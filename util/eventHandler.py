#!/usr/bin/python3

from gi.repository import Gdk, GLib

import status
from util.keybindings import KeyBindings

MOTION_THRESHOLD = 100

class EventHandler:
    """
    The EventHandler receives all user key, button and motion events
    for the application.  At various points it can be receiving them
    from the Stage window, an offscreen window, or the root GdkWindow.

    All events are stopped from passing beyond this point, to prevent
    any unintended events from propagating to Cinnamon or Muffin.
    """
    def __init__(self, manager):
        self.manager = manager
        self.keybindings_handler = KeyBindings(manager)

        self.last_x = -1
        self.last_y = -1
        self.cursor_hide_source = None


    def on_user_activity(self):
        """
        Any user event is a 'wake' event, and is propagated to the stage
        in order to reset our unlock cancellation timer.
        """
        self.manager.simulate_user_activity()

    def _cancel_cursor_hide_timeout(self):
        if self.cursor_hide_source is not None:
            try:
                GLib.source_remove(self.cursor_hide_source)
            except GLib.Error:
                pass
            self.cursor_hide_source = None

    def _hide_cursor_after_idle(self):
        self.cursor_hide_source = None
        if status.Active and status.Locked and not status.Awake:
            self.manager.grab_stage()
        return GLib.SOURCE_REMOVE

    def _reset_cursor_hide_timeout(self):
        self._cancel_cursor_hide_timeout()
        self.cursor_hide_source = GLib.timeout_add_seconds(
            30, self._hide_cursor_after_idle
        )

    def on_motion_event(self, event):
        """
        Any mouse movement is sent here - there is a threshold to reach when
        asleep, so that inadvertent motion doesn't wake the system unintentionally.
        """
        # NEXUS GREEN: mostrar el puntero sin cambiar a la vista de contraseña.
        if status.Active and status.Locked and not status.Awake:
            self.last_x = event.x
            self.last_y = event.y
            try:
                self.manager.grab_helper.release_mouse()
            except Exception as error:
                print("NEXUS GREEN: no se pudo mostrar el puntero:", error)
            self._reset_cursor_hide_timeout()
            return Gdk.EVENT_PROPAGATE

        if status.Awake:
            self.on_user_activity()
            return Gdk.EVENT_PROPAGATE

        if self.last_x == -1 or self.last_y == -1:
            self.last_x = event.x
            self.last_y = event.y
            return Gdk.EVENT_PROPAGATE

        distance = max(abs(self.last_x - event.x), abs(self.last_y - event.y))

        if distance > MOTION_THRESHOLD:
            self.on_user_activity()

        return Gdk.EVENT_PROPAGATE

    def on_button_press_event(self, event):
        """
        Any button presses are swallowed after interacting
        with their receiving widgets (in the case of buttons, entry, etc...)
        """
        self._cancel_cursor_hide_timeout()
        self.on_user_activity()

        return Gdk.EVENT_STOP

    def on_key_press_event(self, event):
        """
        Any key events are checked with the KeybindingHandler in case
        a media shortcut is being used, or it's a special keystroke such
        as Escape or tab.

        Any other presses are sent to the password entry or swallowed.
        """
        if self.keybindings_handler.maybe_handle_event(event):
            if event.keyval == Gdk.KEY_Escape:
                self._cancel_cursor_hide_timeout()
            return Gdk.EVENT_STOP

        # NEXUS GREEN: el primer Enter abre la vista de contraseña.
        if (status.Active and status.Locked and not status.Awake and
                event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)):
            self._cancel_cursor_hide_timeout()
            self.on_user_activity()
            return Gdk.EVENT_STOP

        if status.Active:
            if status.Locked:
                self.manager.queue_dialog_key_event(event)

        self.on_user_activity()

        return Gdk.EVENT_STOP
