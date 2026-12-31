from android_utils import R, run_on_ui_thread
from org.telegram.messenger import R as Resources
from org.telegram.ui import LaunchActivity
from org.telegram.ui.Components import BulletinFactory


class BulletinHelper:
    DURATION_SHORT = 1500
    DURATION_LONG = 2750
    DURATION_PROLONG = 5000

    @staticmethod
    def _show(create, fragment):
        def show():
            target = fragment if fragment is not None else LaunchActivity.getSafeLastFragment()
            if target is not None and target.getParentActivity() is not None:
                create(BulletinFactory.of(target)).show()

        run_on_ui_thread(show)

    @classmethod
    def show_info(cls, message, fragment=None):
        cls.show_simple(message, Resources.raw.chats_infotip, fragment)

    @classmethod
    def show_error(cls, message, fragment=None):
        cls._show(lambda factory: factory.createErrorBulletin(message), fragment)

    @classmethod
    def show_success(cls, message, fragment=None):
        cls._show(lambda factory: factory.createSuccessBulletin(message), fragment)

    @classmethod
    def show_simple(cls, text, icon_res_id, fragment=None):
        cls._show(lambda factory: factory.createSimpleBulletin(icon_res_id, text), fragment)

    @classmethod
    def show_two_line(cls, title, subtitle, icon_res_id, fragment=None):
        cls._show(lambda factory: factory.createSimpleBulletin(icon_res_id, title, subtitle), fragment)

    @classmethod
    def show_with_button(cls, text, icon_res_id, button_text, on_click, fragment=None, duration=DURATION_PROLONG):
        cls._show(lambda factory: factory.createSimpleBulletin(
            icon_res_id, text, button_text, R(on_click) if on_click is not None else None
        ).setDuration(duration), fragment)

    @classmethod
    def show_undo(cls, text, on_undo, on_action=None, subtitle=None, fragment=None):
        def create(factory):
            actions = (R(on_undo), R(on_action) if on_action else None)
            if subtitle:
                return factory.createUndoBulletin(text, subtitle, *actions)
            return factory.createUndoBulletin(text, *actions)
        cls._show(create, fragment)

    @classmethod
    def show_copied_to_clipboard(cls, message=None, fragment=None):
        from org.telegram.messenger import LocaleController
        cls._show(lambda f: f.createCopyBulletin(message or LocaleController.getString(Resources.string.TextCopied)), fragment)

    @classmethod
    def show_link_copied(cls, is_private_link_info=False, fragment=None):
        cls._show(lambda f: f.createCopyLinkBulletin(bool(is_private_link_info)), fragment)

    @classmethod
    def show_file_saved_to_gallery(cls, is_video=False, amount=1, fragment=None):
        name = ("VIDEO" if is_video else "PHOTO") + ("S" if amount > 1 else "")
        cls.show_file_saved_to_downloads(name, amount, fragment)

    @classmethod
    def show_file_saved_to_downloads(cls, file_type_enum_name="UNKNOWN", amount=1, fragment=None):
        kinds = BulletinFactory.FileType
        kind = getattr(kinds, file_type_enum_name.upper(), kinds.UNKNOWN)
        cls._show(lambda f: f.createDownloadBulletin(kind, amount, None), fragment)
