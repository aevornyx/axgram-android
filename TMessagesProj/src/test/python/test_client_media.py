import sys
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
import client_utils as client


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.ui = []
        self.android = SimpleNamespace(log=Mock(), run_on_ui_thread=self.ui.append)
        mock_modules = {
            "android_utils": self.android,
            "org.telegram.messenger": SimpleNamespace(MessageObject=SimpleNamespace),
            "java.util": SimpleNamespace(ArrayList=list, HashMap=dict),
            "extera_utils.text_formatting": SimpleNamespace(parse_text=Mock()),
        }
        m = patch.dict(sys.modules, mock_modules)
        m.start()
        self.addCleanup(m.stop)

    def test_scoped_media_dispatch(self):
        captured = []
        def send(params, mode, account):
            captured.append((account, client.get_hook_account(), params, mode))
        with client.account_scope(7), patch.object(client,"send_message",send), \
                patch.object(client,"_prepare_document",return_value="doc"), \
                patch.object(client,"_generate_photo_sizes",return_value="photo"), \
                patch.object(client,"_add_audio_attributes") as audio, \
                patch.object(client,"_add_video_attributes") as video:
            for name in ("send_audio","send_video","send_photo","send_document"):
                getattr(client.get_client(0), name)(42,"test.dat","caption", parse_mode="html",notify=False)
                self.assertEqual(client.get_hook_account(), 7)
            self.assertEqual(len(captured),4)
            for account, scope, params, mode in captured:
                self.assertEqual((account,scope,params["peer"],mode,params["notify"]), (0,0,42,"html",False))
            self.assertEqual(captured[2][2]["photo"], "photo")
            audio.assert_called_once()
            video.assert_called_once()

    def test_no_dispatch_on_preparation_failure(self):
        with patch.object(client,"send_message") as sender, patch.object(client,"_prepare_document",return_value=None):
            client.send_document(42,"missing",account=1)
            sender.assert_not_called()
        self.assertIsNone(client.get_hook_account())

    def test_edit_is_committed_on_ui_only(self):
        message = SimpleNamespace(editingMessage="before")
        with patch.object(client,"get_send_messages_helper") as helper:
            client.get_client(3).edit_message(message,"after")
            helper.assert_called_once_with(3)
            self.assertEqual(message.editingMessage,"before")
            self.ui.pop()()
            self.assertEqual(message.editingMessage,"after")
            helper.return_value.editMessage.assert_called_once()
        self.assertIsNone(client.get_hook_account())
