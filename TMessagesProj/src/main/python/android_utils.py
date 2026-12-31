import logging
from extera_utils import lifecycle
from extera_utils.keywords import sdk_keywords

from android.view import View
from java import dynamic_proxy
from java.lang import Runnable
from org.telegram.messenger import AndroidUtilities


class R(dynamic_proxy(Runnable)):
    @sdk_keywords(fn="callback")
    def __init__(self, callback):
        super().__init__()
        self._callback = callback if isinstance(callback, lifecycle.ManagedCallback) else lifecycle.bind(callback)

    def run(self):
        try:
            self._callback()
        except Exception:
            logging.getLogger("AxGramPlugin").exception("Plugin UI callback failed")


class OnClickListener(dynamic_proxy(View.OnClickListener)):
    @sdk_keywords(fn="callback")
    def __init__(self, callback):
        super().__init__()
        self._callback = lifecycle.bind(callback)

    @sdk_keywords(_view="view")
    def onClick(self, view):
        self._callback(view)


class OnLongClickListener(dynamic_proxy(View.OnLongClickListener)):
    @sdk_keywords(fn="callback")
    def __init__(self, callback):
        super().__init__()
        self._callback = lifecycle.bind(callback)

    @sdk_keywords(_view="view")
    def onLongClick(self, view):
        return bool(self._callback(view))


def run_on_ui_thread(func, delay=0):
    task = lifecycle.bind_task(func, once=True)
    runnable = R(task)
    AndroidUtilities.runOnUIThread(runnable, max(0, int(delay)))
    task.set_cancel(lambda: AndroidUtilities.cancelRunOnUIThread(runnable))


def log(data):
    logging.getLogger("AxGramPlugin").debug("%s", data)


def copy_to_clipboard(text):
    run_on_ui_thread(lambda: AndroidUtilities.addToClipboard(str(text)))
