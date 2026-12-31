# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in EXTERAGRAM_ADDITIONAL_TERMS.md at the root of the repository.
# AxGram adapter for account-scoped calls.
from __future__ import annotations
from functools import wraps
from typing import Optional, Any
import contextlib
from base_plugin import hook_account
from extera_utils import lifecycle
from extera_utils.keywords import sdk_keywords

STAGE_QUEUE = "stageQueue"
GLOBAL_QUEUE = "globalQueue"
SEARCH_QUEUE = "searchQueue"
PLUGINS_QUEUE = "pluginsQueue"


_ACCOUNT_HELPERS = {
    "get_messages_controller": "getMessagesController",
    "get_contacts_controller": "getContactsController",
    "get_media_data_controller": "getMediaDataController",
    "get_connections_manager": "getConnectionsManager",
    "get_location_controller": "getLocationController",
    "get_notifications_controller": "getNotificationsController",
    "get_messages_storage": "getMessagesStorage",
    "get_send_messages_helper": "getSendMessagesHelper",
    "get_file_loader": "getFileLoader",
    "get_secret_chat_helper": "getSecretChatHelper",
    "get_download_controller": "getDownloadController",
    "get_notifications_settings": "getNotificationsSettings",
    "get_notification_center": "getNotificationCenter",
    "get_user_config": "getUserConfig",
}

__all__ = ["account_scope", "get_hook_account", "get_selected_account", "get_last_fragment", "get_account_instance", "get_media_controller",
           "send_request", "send_message", "RequestCallback", "run_on_queue",
           "get_queue_by_name", "STAGE_QUEUE", "GLOBAL_QUEUE", "SEARCH_QUEUE",
           "PLUGINS_QUEUE", *_ACCOUNT_HELPERS]


def get_hook_account():
    return hook_account.get()


@contextlib.contextmanager
def account_scope(account):
    token = hook_account.set(account)
    try:
        yield
    finally:
        hook_account.reset(token)


def get_last_fragment():
    """Return the current fragment, if an AxGram activity is visible."""
    from org.telegram.ui import LaunchActivity

    return LaunchActivity.getSafeLastFragment()


def get_selected_account():
    account = hook_account.get()
    if account is None:
        from org.telegram.messenger import UserConfig
        return UserConfig.selectedAccount
    return account


def get_account_instance(account=None):
    from org.telegram.messenger import AccountInstance

    if account is None:
        account = get_selected_account()
    return AccountInstance.getInstance(account)


def get_media_controller():
    from org.telegram.messenger import MediaController

    return MediaController.getInstance()


@sdk_keywords(fn="callback")
def RequestCallback(callback, account=None):
    from java import dynamic_proxy
    from org.telegram.tgnet import RequestDelegate

    account = get_account_instance(account).getCurrentAccount()

    callback = lifecycle.bind_request(callback)

    class Callback(dynamic_proxy(RequestDelegate)):
        def run(self, response, error):
            token = hook_account.set(account)
            try:
                callback(response, error)
            finally:
                hook_account.reset(token)

    return Callback()


@sdk_keywords(fn="callback")
def send_request(request, callback=None, *, account=None):
    from org.telegram.tgnet import RequestDelegate

    instance = get_account_instance(account)
    delegate = callback
    if callback is not None and not isinstance(callback, RequestDelegate):
        delegate = RequestCallback(callback, instance.getCurrentAccount())
    return instance.getConnectionsManager().sendRequest(request, delegate)


def send_message(params, parse_mode=None, *, account=None):
    from android_utils import run_on_ui_thread
    from org.telegram.messenger import SendMessagesHelper

    if parse_mode and (not isinstance(params, dict) or parse_mode.lower() not in ("html", "markdown")):
        raise ValueError("Use html or markdown with a parameter dictionary")
    if isinstance(params, dict):
        fields = {"notify": True, "searchLinks": True, **params}
        if parse_mode:
            from extera_utils.text_formatting import parse_text
            for key in ("message", "caption"):
                if fields.get(key):
                    fields.update(parse_text(fields[key], parse_mode, key == "caption"))
                    break
        params = SendMessagesHelper.SendMessageParams()
        for key, value in fields.items():
            if key in ("entities", "richMessageInputUsers") and isinstance(value, (list, tuple)):
                from java.util import ArrayList
                items = ArrayList()
                for item in value:
                    items.add(item)
                value = items
            elif key == "params" and isinstance(value, dict):
                from java.util import HashMap
                mapping = HashMap()
                for k, v in value.items():
                    mapping.put(str(k), str(v))
                value = mapping
            if key == "notify":
                params.getClass().getField("notify").setBoolean(params, bool(value))
            else:
                setattr(params, key, value)
    helper = get_send_messages_helper(account)
    run_on_ui_thread(lambda: helper.sendMessage(params))


def get_queue_by_name(queue_name):
    from org.telegram.messenger import Utilities

    if queue_name == PLUGINS_QUEUE:
        from one.axgram.core.settings import AxPluginRuntime

        return AxPluginRuntime.getPluginQueue()
    if queue_name in (STAGE_QUEUE, GLOBAL_QUEUE, SEARCH_QUEUE, "cacheClearQueue", "phoneBookQueue", "themeQueue"):
        return getattr(Utilities, queue_name)
    return None


@sdk_keywords(fn="func")
def run_on_queue(func, queue_name=PLUGINS_QUEUE, delay=0):
    from java import dynamic_proxy
    from java.lang import Runnable

    queue = get_queue_by_name(queue_name)
    if queue is None:
        raise ValueError("Unknown Telegram queue: " + queue_name)
    account = hook_account.get()

    func = lifecycle.bind_task(func, once=True)

    class Task(dynamic_proxy(Runnable)):
        def run(self):
            token = hook_account.set(account)
            try:
                func()
            finally:
                hook_account.reset(token)

    task = Task()
    queue.postRunnable(task, delay)
    cancel = getattr(queue, "cancelRunnable", None)
    if cancel is not None:
        func.set_cancel(lambda: cancel(task))


def _account_helper(method_name):
    def get(account=None):
        return getattr(get_account_instance(account), method_name)()

    return get


for _helper, _method in _ACCOUNT_HELPERS.items():
    globals()[_helper] = _account_helper(_method)


class AccountClient:

    __slots__ = ("account",)

    def __init__(self, account: int):
        if account is None:
            raise ValueError("AccountClient requires an account; use the module level helpers for the selected one")
        self.account = int(account)

    def __repr__(self):
        return f"AccountClient(account={self.account})"

    def __eq__(self, other):
        return isinstance(other, AccountClient) and other.account == self.account

    def __hash__(self):
        return hash((AccountClient, self.account))

    def get_account_instance(self):
        return get_account_instance(self.account)

    def get_messages_controller(self):
        return get_messages_controller(self.account)

    def get_contacts_controller(self):
        return get_contacts_controller(self.account)

    def get_media_data_controller(self):
        return get_media_data_controller(self.account)

    def get_connections_manager(self):
        return get_connections_manager(self.account)

    def get_location_controller(self):
        return get_location_controller(self.account)

    def get_notifications_controller(self):
        return get_notifications_controller(self.account)

    def get_messages_storage(self):
        return get_messages_storage(self.account)

    def get_send_messages_helper(self):
        return get_send_messages_helper(self.account)

    def get_file_loader(self):
        return get_file_loader(self.account)

    def get_secret_chat_helper(self):
        return get_secret_chat_helper(self.account)

    def get_download_controller(self):
        return get_download_controller(self.account)

    def get_notifications_settings(self):
        return get_notifications_settings(self.account)

    def get_notification_center(self):
        return get_notification_center(self.account)

    def get_user_config(self):
        return get_user_config(self.account)

    def send_request(self, request: Any, fn: callable) -> int:
        return send_request(request, fn, account=self.account)

    def send_message(self, params: dict, parse_mode: str = None):
        return send_message(params, parse_mode, account=self.account)

    def send_text(self, peer: int, text: str, *, parse_mode: Optional[str] = None, **kwargs):
        return send_text(peer, text, account=self.account, parse_mode=parse_mode, **kwargs)

    def send_photo(self, peer: int, file_path: str, caption: str = "", high_quality: bool = False, *, parse_mode: Optional[str] = None, **kwargs):
        return send_photo(peer, file_path, caption, high_quality, account=self.account, parse_mode=parse_mode, **kwargs)

    def send_document(self, peer: int, file_path: str, caption: str = "", *, parse_mode: Optional[str] = None, **kwargs):
        return send_document(peer, file_path, caption, account=self.account, parse_mode=parse_mode, **kwargs)

    def send_video(self, peer: int, file_path: str, caption: str = "", *, parse_mode: Optional[str] = None, **kwargs):
        return send_video(peer, file_path, caption, account=self.account, parse_mode=parse_mode, **kwargs)

    def send_audio(self, peer: int, file_path: str, caption: str = "", *, parse_mode: Optional[str] = None, **kwargs):
        return send_audio(peer, file_path, caption, account=self.account, parse_mode=parse_mode, **kwargs)

    def edit_message(self, message_obj: Any, text: Optional[str] = None, file_path: Optional[str] = None, with_spoiler: bool = False, *, parse_mode: Optional[str] = None, **kwargs):
        return edit_message(message_obj, text, file_path, with_spoiler, account=self.account, parse_mode=parse_mode, **kwargs)


def send_text(peer: int, text: str, *, account: Optional[int] = None, parse_mode: Optional[str] = None, **kwargs):
    params = {
        "peer": peer,
        "message": text
    }
    params.update(kwargs)
    send_message(params, parse_mode, account=account)


def get_client(account=None):
    if account is None:
        account = get_hook_account()
    if account is None:
        account = get_selected_account()
    return AccountClient(account)


__all__ += ["AccountClient", "get_client", "send_text"]


__all__.append("NotificationCenterDelegate")


def __getattr__(name):
    if name != "NotificationCenterDelegate":
        raise AttributeError(name)
    from java import dynamic_proxy
    from org.telegram.messenger import NotificationCenter

    class NotificationCenterDelegate(dynamic_proxy(NotificationCenter.NotificationCenterDelegate)):
        def __init__(self, callback=None):
            super().__init__()
            self._callback = lifecycle.bind(callback) if callback is not None else None

        def didReceivedNotification(self, id, account, args):
            if self._callback is not None:
                with account_scope(account):
                    return self._callback(id, account, args)

    globals()[name] = NotificationCenterDelegate
    return NotificationCenterDelegate


# exteraGram media helpers use the same account for metadata, edits and sends.
def _resolve_account(account, helper):
    return get_selected_account() if account is None else int(account)


def _media_scope(fn):
    @wraps(fn)
    def scoped(*args, **kwargs):
        account = _resolve_account(kwargs.get("account"), fn.__name__)
        with account_scope(account):
            return fn(*args, **kwargs)
    return scoped


def _generate_photo_sizes(file_path: str, high_quality: bool = False) -> Optional[TLRPC.TL_photo]:
    from android_utils import log
    from android.graphics import Bitmap
    from org.telegram.messenger import ImageLoader, AndroidUtilities
    from java.util import ArrayList
    from org.telegram.tgnet import TLRPC
    from java import jarray, jbyte
    import traceback
    bitmap = None
    try:
        photo_size_limit = AndroidUtilities.getPhotoSize(high_quality)
        bitmap = ImageLoader.loadBitmap(file_path, None, photo_size_limit, photo_size_limit, True)
        if not bitmap:
            log(f"Failed to load bitmap from {file_path}")
            return None

        sizes = ArrayList()

        thumb_size = ImageLoader.scaleAndSaveImage(bitmap, 90, 90, 55, True)
        if thumb_size:
            sizes.add(thumb_size)

        if high_quality:
            main_size = ImageLoader.scaleAndSaveImage(None, bitmap, Bitmap.CompressFormat.JPEG, True, photo_size_limit, photo_size_limit, 99, False, 101, 101, False)
        else:
            main_size = ImageLoader.scaleAndSaveImage(bitmap, photo_size_limit, photo_size_limit, True, 80, False, 101, 101)

        if main_size:
            sizes.add(main_size)


        if sizes.isEmpty():
            return None

        photo = TLRPC.TL_photo()
        photo.date = get_connections_manager().getCurrentTime()
        photo.sizes = sizes
        photo.file_reference = jarray(jbyte)(0)
        return photo
    except Exception as e:
        log(f"Error generating photo sizes for '{file_path}': {e}\n{traceback.format_exc()}")
        return None
    finally:
        if bitmap is not None:
            bitmap.recycle()


def _prepare_document(file_path: str, mime_type_str: Optional[str] = None) -> Optional[TLRPC.TL_document]:
    from android_utils import log
    from java.io import File
    from android.webkit import MimeTypeMap
    from java.util import ArrayList
    from org.telegram.tgnet import TLRPC
    from java import jarray, jbyte
    try:
        file = File(file_path)
        if not file.exists():
            log(f"File not found: {file_path}")
            return None

        file_name = file.getName()

        if not mime_type_str:
            extension = ""
            dot_index = file_name.rfind('.')
            if dot_index != -1:
                extension = file_name[dot_index + 1:]
            mime_type_str = MimeTypeMap.getSingleton().getMimeTypeFromExtension(extension.lower())
            if not mime_type_str:
                mime_type_str = "application/octet-stream"

        doc = TLRPC.TL_document()
        doc.id = 0
        doc.access_hash = 0
        doc.file_reference = jarray(jbyte)(0)
        doc.date = get_connections_manager().getCurrentTime()
        doc.mime_type = mime_type_str
        doc.size = file.length()
        doc.dc_id = 0

        attr_file_name = TLRPC.TL_documentAttributeFilename()
        attr_file_name.file_name = file_name
        doc.attributes = ArrayList()
        doc.attributes.add(attr_file_name)

        doc.thumbs = ArrayList()
        return doc
    except Exception as e:
        log(f"Error preparing document for '{file_path}': {e}")
        return None


def _add_video_attributes(document: TLRPC.TL_document, file_path: str):
    from android_utils import log
    from android.media import MediaMetadataRetriever
    from org.telegram.tgnet import TLRPC
    from org.telegram.messenger import ImageLoader
    retriever = MediaMetadataRetriever()
    try:
        retriever.setDataSource(file_path)

        attr_video = TLRPC.TL_documentAttributeVideo()
        attr_video.w = int(
            retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH))
        attr_video.h = int(
            retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT))
        attr_video.duration = int(
            retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)) / 1000.0
        attr_video.supports_streaming = True

        document.attributes.add(attr_video)

        thumb_bitmap = retriever.getFrameAtTime()
        if thumb_bitmap:
            thumb_size = ImageLoader.scaleAndSaveImage(thumb_bitmap, 320, 320, 80, False)
            if thumb_size:
                document.thumbs.add(thumb_size)
            thumb_bitmap.recycle()
    except Exception as e:
        log(f"Could not get video metadata for '{file_path}': {e}")
    finally:
        retriever.release()


def _add_audio_attributes(document: TLRPC.TL_document, file_path: str):
    from android_utils import log
    from android.media import MediaMetadataRetriever
    from org.telegram.tgnet import TLRPC
    retriever = MediaMetadataRetriever()
    try:
        retriever.setDataSource(file_path)

        attr_audio = TLRPC.TL_documentAttributeAudio()
        attr_audio.duration = int(
            retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)) / 1000.0
        attr_audio.title = retriever.extractMetadata(
            MediaMetadataRetriever.METADATA_KEY_TITLE) or ""
        attr_audio.performer = retriever.extractMetadata(
            MediaMetadataRetriever.METADATA_KEY_ARTIST) or ""

        attr_audio.flags |= (1 if attr_audio.title else 0) | (2 if attr_audio.performer else 0)
        document.attributes.add(attr_audio)
    except Exception as e:
        log(f"Could not get audio metadata for '{file_path}': {e}")
    finally:
        retriever.release()


@_media_scope
def send_photo(peer: int, file_path: str, caption: str = "", high_quality: bool = False, *, account: Optional[int] = None, parse_mode: Optional[str] = None, **kwargs):
    from android_utils import log
    photo = _generate_photo_sizes(file_path, high_quality)
    if not photo:
        log(f"Failed to create photo object for {file_path}")
        return

    params = {
        "peer": peer,
        "photo": photo,
        "path": file_path,
        "caption": caption,
        "sendingHighQuality": high_quality
    }
    params.update(kwargs)
    send_message(params, parse_mode, account=_resolve_account(account, "send_photo"))


@_media_scope
def send_document(peer: int, file_path: str, caption: str = "", *, account: Optional[int] = None, parse_mode: Optional[str] = None, **kwargs):
    from android_utils import log
    document = _prepare_document(file_path)
    if not document:
        log(f"Failed to prepare document for {file_path}")
        return

    params = {
        "peer": peer,
        "document": document,
        "path": file_path,
        "caption": caption
    }
    params.update(kwargs)
    send_message(params, parse_mode, account=_resolve_account(account, "send_document"))


@_media_scope
def send_video(peer: int, file_path: str, caption: str = "", *, account: Optional[int] = None, parse_mode: Optional[str] = None, **kwargs):
    from android_utils import log
    document = _prepare_document(file_path, "video/mp4")
    if not document:
        log(f"Failed to prepare video document for {file_path}")
        return

    _add_video_attributes(document, file_path)

    params = {
        "peer": peer,
        "document": document,
        "path": file_path,
        "caption": caption
    }
    params.update(kwargs)
    send_message(params, parse_mode, account=_resolve_account(account, "send_video"))


@_media_scope
def send_audio(peer: int, file_path: str, caption: str = "", *, account: Optional[int] = None, parse_mode: Optional[str] = None, **kwargs):
    from android_utils import log
    document = _prepare_document(file_path, "audio/mpeg")
    if not document:
        log(f"Failed to prepare audio document for {file_path}")
        return

    _add_audio_attributes(document, file_path)

    params = {
        "peer": peer,
        "document": document,
        "path": file_path,
        "caption": caption
    }
    params.update(kwargs)
    send_message(params, parse_mode, account=_resolve_account(account, "send_audio"))


@_media_scope
def edit_message(
        message_obj: Any,
        text: Optional[str] = None,
        file_path: Optional[str] = None,
        with_spoiler: bool = False,
        *, account: Optional[int] = None,
        parse_mode: Optional[str] = None,
        **kwargs
):
    from android_utils import log
    import os, traceback
    from java.util import ArrayList, HashMap
    from org.telegram.messenger import MessageObject
    from android_utils import run_on_ui_thread
    from extera_utils.text_formatting import parse_text
    if not isinstance(message_obj, MessageObject):
        log("'message_obj' must be a valid MessageObject instance.")
        return

    if text is None and file_path is None:
        log("edit_message called with no changes (text or file_path). Cancelled.")
        return

    if file_path and not os.path.exists(file_path):
        log(f"Media file not found at path: {file_path}")
        return

    send_helper = get_send_messages_helper(_resolve_account(account, "edit_message"))

    if text is not None:
        if parse_mode:
            if parse_mode.lower() not in ["html", "markdown"]:
                raise ValueError(f"Invalid parse mode: {parse_mode}. Must be 'html' or 'markdown'.")

            parsed = parse_text(text, parse_mode)
        else:
            parsed = {"message": text, "entities": None}

        entities = None
        if parsed["entities"]:
            entities = ArrayList()
            for entity in parsed["entities"]:
                entities.add(entity)

    photo = None
    document = None
    video_info = None
    cover = None

    if file_path:
        ext = os.path.splitext(file_path)[1].lower()

        if ext in ['.jpg', '.jpeg', '.png', '.webp']:
            photo = _generate_photo_sizes(file_path)
            if not photo:
                log(f"Failed to generate photo sizes for: {file_path}")
                return

        elif ext in ['.mp4', '.mov', '.mkv']:
            document = _prepare_document(file_path, "video/mp4")
            if not document:
                log(f"Failed to prepare document for video: {file_path}")
                return
            _add_video_attributes(document, file_path)

        elif ext in ['.mp3', '.m4a', '.ogg', '.opus', '.flac']:
            document = _prepare_document(file_path)
            if not document:
                log(f"Failed to prepare document for audio: {file_path}")
                return
            _add_audio_attributes(document, file_path)

        else:
            document = _prepare_document(file_path)
            if not document:
                log(f"Failed to prepare document for file: {file_path}")
                return

    java_params = HashMap()
    for key, value in kwargs.items():
        java_params.put(str(key), str(value))

    def commit():
        if text is not None:
            message_obj.editingMessage = parsed["message"]
            message_obj.editingMessageEntities = entities
        send_helper.editMessage(message_obj, photo, video_info, document, file_path,
                                cover, java_params, False, with_spoiler, None)
    run_on_ui_thread(commit)


__all__ += ['send_photo', 'send_audio', 'send_video', 'send_document', 'edit_message']
