import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import file_utils
import plugin_manager as manager
from base_plugin import BasePlugin, MenuItemData, MenuItemType, hook_account


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(manager._unload_all)
        self.plugin = BasePlugin()
        manager._active["example"] = self.plugin

    def test_scoped_actions_and_account(self):
        values = []
        message = SimpleNamespace(isMusic=lambda: True, getId=lambda: 17, getDialogId=lambda: -92)
        def click(context):
            values.append((hook_account.get(), context["dialog_id"], context["message_id"]))
        kind = MenuItemType.MESSAGE_CONTEXT_MENU
        key = self.plugin.add_menu_item(MenuItemData(kind, "Play", click,
            condition="message != null && message.isMusic() || message.isVoice()"))
        self.assertEqual(json.loads(manager.menu_entries(kind.value)), [])
        self.assertEqual(len(json.loads(manager.menu_entries(kind.value, message=message))), 1)
        args = ("example", key, kind.value, None, None, 2, None, None, message)
        manager.click_context_menu(*args)
        self.plugin.remove_menu_item(key)
        manager.click_context_menu(*args)
        self.assertEqual(values, [(2, -92, 17)])
        self.assertIsNone(hook_account.get())

    def test_forum_and_unknown_conditions(self):
        kind = MenuItemType.CHAT_ACTION_MENU
        for expression in ("chat != null && chat.forum == true", "chat.delete()"):
            self.plugin.add_menu_item(MenuItemData(kind, expression, str, condition=expression))
        self.assertEqual(json.loads(manager.menu_entries(kind.value)), [])
        visible = json.loads(manager.menu_entries(kind.value, chat=SimpleNamespace(forum=True)))
        self.assertEqual([row["title"] for row in visible], ["chat != null && chat.forum == true"])

    def test_drawer_does_not_duplicate_main_menu(self):
        for kind in (MenuItemType.MAIN_MENU, MenuItemType.DRAWER_MENU):
            self.plugin.add_menu_item(MenuItemData(kind, kind.name, str))
        self.assertEqual(len(json.loads(manager.menu_entries("ax_navigation"))), 2)
        for key in ("drawer_menu", "main_menu"):
            self.assertEqual([x["title"] for x in json.loads(manager.menu_entries(key))], [key.upper()])

    def test_android_context_and_revalidation(self):
        seen = []
        chat = SimpleNamespace(id=42)
        kind = MenuItemType.MESSAGE_CONTEXT_MENU
        message = SimpleNamespace(getId=lambda: 19, getDialogId=lambda: -42)
        extra = dict(account=1, groupedMessages=object(), chatFull=object(), unrecognized=object())
        key = self.plugin.add_menu_item(MenuItemData(kind, "Title", seen.append,
            icon="msg_copy", subtext="Subtitle", condition=(
                "account == 1 && chat.id == 42L && dialog_id < 0 && message_id >= 19 "
                "&& chatFull != null && groupedMessages != null")))
        row, = json.loads(manager.menu_entries(kind.value, None, chat, message, extra))
        self.assertEqual((row["icon"], row["subtext"]), ("msg_copy", "Subtitle"))
        args = ("example", key, kind.value, None, None)
        for account in (2, 1):
            manager.click_context_menu(*args, account, None, chat, message, False, extra)
        self.assertEqual(len(seen), 1)
        self.assertIs(seen[0]["groupedMessages"], extra["groupedMessages"])
        self.assertNotIn("unrecognized", seen[0])

    def test_text_settings_positional_callbacks(self):
        from ui.settings import Text
        page = lambda: []
        held = lambda view: True
        item = Text("Page", "", "", False, False, None, page, held)
        self.assertIs(item.create_sub_fragment, page)
        self.assertIs(item.on_long_click, held)

    def test_file_helpers(self):
        with tempfile.TemporaryDirectory() as root, patch.object(file_utils, "get_files_dir", return_value=root), \
                patch.object(file_utils, "get_cache_dir", return_value=root + "/cache"):
            folder = Path(file_utils.get_plugins_dir())
            file_utils.write_file(folder / "prefs.json", "{}")
            file_utils.write_file(folder / "readme.txt", "notes")
            self.assertEqual(file_utils.list_dir(folder, [".json"]), ["prefs.json"])
            self.assertEqual(file_utils.read_file(folder / "prefs.json"), "{}")
            with self.assertRaises(ValueError):
                file_utils.write_file(folder / "../runtime.json", "{}")
