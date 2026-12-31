import logging
from extera_utils import lifecycle

from android.content import DialogInterface
from android.os import Looper
from java import dynamic_proxy, jarray, jint
from java.lang import CharSequence
from org.telegram.ui.ActionBar import AlertDialog

from android_utils import run_on_ui_thread


def _invoke(callback, *args):
    try:
        callback(*args)
    except Exception:
        logging.getLogger(__name__).exception("Plugin dialog action failed")


class _ButtonListener(dynamic_proxy(AlertDialog.OnButtonClickListener)):
    def __init__(self, callback):
        super().__init__()
        self.callback = lifecycle.bind(callback)

    def onClick(self, dialog, which):
        _invoke(self.callback, which)


class _ItemListener(dynamic_proxy(DialogInterface.OnClickListener)):
    def __init__(self, callback):
        super().__init__()
        self.callback = lifecycle.bind(callback)

    def onClick(self, dialog, which):
        _invoke(self.callback, which)


class _Dismiss(dynamic_proxy(DialogInterface.OnDismissListener)):
    def __init__(self, fn):
        super().__init__()
        self.fn = lifecycle.bind(fn)

    def onDismiss(self, dialog):
        _invoke(self.fn)


class _Cancel(dynamic_proxy(DialogInterface.OnCancelListener)):
    def __init__(self, fn):
        super().__init__()
        self.fn = lifecycle.bind(fn)

    def onCancel(self, dialog):
        _invoke(self.fn)


class AlertDialogBuilder:
    ALERT_TYPE_MESSAGE = 0
    ALERT_TYPE_LOADING = 2
    ALERT_TYPE_SPINNER = 3
    BUTTON_POSITIVE = -1
    BUTTON_NEGATIVE = -2
    BUTTON_NEUTRAL = -3

    def __init__(self, context, progress_style=ALERT_TYPE_MESSAGE, resources_provider=None):
        self._context = context
        self._style = progress_style
        self._resources = resources_provider
        self._options = []
        self._dialog = None
        self._cancelable = True
        self._cancel_on_touch_outside = None
        self._progress = None
        self._red = set()
        self._blur = None
        self._scope = lifecycle.capture_scope()

    def get_context(self):
        return self._context

    def set_message_text_view_clickable(self, clickable):
        return self._configure("setMessageTextViewClickable", bool(clickable))

    def set_on_back_button_listener(self, listener=None):
        return self._button("setOnBackButtonListener", None, listener, back=True)

    def set_on_cancel_listener(self, listener=None):
        return self._configure("setOnCancelListener", _Cancel(lambda: listener(self)) if listener else None)

    def set_on_dismiss_listener(self, listener=None):
        return self._configure("setOnDismissListener", _Dismiss(lambda: listener(self)) if listener else None)

    def set_top_image(self, res_id, background_color):
        return self._configure("setTopImage", res_id, background_color)

    def set_top_drawable(self, drawable, background_color):
        return self._configure("setTopImage", drawable, background_color)

    def set_top_animation(self, res_id, size, auto_repeat, background_color, layer_colors=None):
        if layer_colors is None:
            return self._configure("setTopAnimation", res_id, size, auto_repeat, background_color)
        from java.util import HashMap
        from java.lang import Integer
        colors = HashMap()
        for key, value in layer_colors.items():
            colors.put(key, Integer(int(value)))
        return self._configure("setTopAnimation", res_id, size, auto_repeat, background_color, colors)

    def set_top_animation_is_new(self, is_new):
        return self._configure("setTopAnimationIsNew", is_new)

    def set_dim_enabled(self, enabled):
        return self._configure("setDimEnabled", enabled)

    def set_dialog_button_color_key(self, theme_key):
        return self._configure("setDialogButtonColorKey", theme_key)

    def set_blurred_background(self, blur, blur_behind_if_possible=True):
        self._blur = bool(blur), bool(blur_behind_if_possible)
        if self._dialog is not None:
            run_on_ui_thread(lambda: self._dialog.setBlurParams(0.8, self._blur[1], self._blur[0]))
            return self
        return self._configure("setBlurredBackground", bool(blur))

    def make_button_red(self, button_type):
        self._red.add(button_type)
        if self._dialog is not None:
            run_on_ui_thread(self._apply_red_buttons)
        return self

    def _apply_red_buttons(self):
        from org.telegram.ui.ActionBar import Theme
        for button_type in self._red:
            button = self.get_button(button_type)
            if button is not None:
                button.setTextColor(Theme.getColor(Theme.key_text_RedBold, self._resources))


    def _configure(self, name, *args):
        if self._dialog is not None:
            raise RuntimeError("Configure the dialog before calling create or show")
        self._options.append((name, args))
        return self

    def set_title(self, title):
        return self._configure("setTitle", title)

    def set_message(self, message):
        return self._configure("setMessage", message)

    def set_view(self, view, height=-2):
        return self._configure("setView", view, height)

    def set_items(self, items, listener=None, icons=None):
        items = tuple(items)
        callback = _ItemListener(lambda which: listener(self, which)) if listener is not None else None
        labels = jarray(CharSequence)(items)
        if icons is None:
            return self._configure("setItems", labels, callback)
        if len(icons) != len(items):
            raise ValueError("Provide one icon per dialog item")
        return self._configure("setItems", labels, jarray(jint)(icons), callback)

    def _button(self, method, text, listener, back=False):
        callback = _ButtonListener(lambda which: listener(self, which)) if listener is not None else None
        return self._configure(method, callback) if back else self._configure(method, text, callback)

    def set_positive_button(self, text, listener=None):
        return self._button("setPositiveButton", text, listener)

    def set_negative_button(self, text, listener=None):
        return self._button("setNegativeButton", text, listener)

    def set_neutral_button(self, text, listener=None):
        return self._button("setNeutralButton", text, listener)

    def create(self):
        if Looper.myLooper() != Looper.getMainLooper():
            raise RuntimeError("Use show() or call create() on the Android UI thread")
        if self._dialog is None:
            builder = AlertDialog.Builder(self._context, self._style, self._resources)
            for name, args in self._options:
                getattr(builder, name)(*args)
            self._dialog = builder.create()
            if self._blur and self._blur[0]:
                self._dialog.setBlurParams(0.8, self._blur[1], True)
            if self._scope is not None:
                self._scope.register_cleanup(self.dismiss)
            self._dialog.setCancelable(self._cancelable)
            if self._cancel_on_touch_outside is not None:
                self._dialog.setCanceledOnTouchOutside(self._cancel_on_touch_outside)
            if self._progress is not None:
                self._dialog.setProgress(self._progress)
        return self

    def show(self):
        def display():
            if self._scope is not None and self._scope.stop_event.is_set():
                return
            self.create()._dialog.show()
            if self._red:
                self._apply_red_buttons()
        run_on_ui_thread(lambda: _invoke(display))
        return self

    def dismiss(self):
        run_on_ui_thread(lambda: self._dialog.dismiss() if self._dialog is not None else None)

    def set_cancelable(self, cancelable):
        self._cancelable = bool(cancelable)
        run_on_ui_thread(lambda: self._dialog.setCancelable(self._cancelable) if self._dialog is not None else None)
        return self

    def set_canceled_on_touch_outside(self, cancelable):
        self._cancel_on_touch_outside = bool(cancelable)
        def update():
            if self._dialog is not None:
                self._dialog.setCanceledOnTouchOutside(self._cancel_on_touch_outside)
        run_on_ui_thread(update)
        return self

    def set_progress(self, progress):
        self._progress = min(100, max(0, int(progress)))
        run_on_ui_thread(lambda: self._dialog.setProgress(self._progress) if self._dialog is not None else None)
        return self

    def get_dialog(self):
        return self._dialog

    def get_button(self, button_type):
        return self._dialog.getButton(button_type) if self._dialog is not None else None
