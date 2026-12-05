"""Small release checks for persistence and batch import."""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_test_data = tempfile.TemporaryDirectory()
os.environ["LOCALAPPDATA"] = _test_data.name

from PySide6.QtWidgets import QApplication  # noqa: E402

from quickclip import BatchImportDialog, ClipStore, QuickClipWindow  # noqa: E402


class QuickClipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_store_persists_and_reorders(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clips.db"
            store = ClipStore(path)
            store.add_many(["first", "second", "third"])
            rows = store.all()
            store.reorder([rows[2]["id"], rows[0]["id"], rows[1]["id"]])
            store.mark_done(rows[0]["id"])
            store.close()

            reopened = ClipStore(path)
            self.assertEqual([row["content"] for row in reopened.all()], ["third", "first", "second"])
            reopened.clear_completed()
            self.assertEqual([row["content"] for row in reopened.all()], ["third", "second"])
            reopened.close()

    def test_batch_import_split_rules(self):
        dialog = BatchImportDialog()
        dialog.editor.setPlainText("one\ntwo\nthree")
        self.assertEqual(dialog.split_contents(), ["one", "two", "three"])
        dialog.rule.setCurrentIndex(1)
        dialog.editor.setPlainText("one\n\ntwo\n\nthree")
        self.assertEqual(dialog.split_contents(), ["one", "two", "three"])
        dialog.rule.setCurrentIndex(2)
        dialog.separator.setText("###")
        dialog.editor.setPlainText("one###two###three")
        self.assertEqual(dialog.split_contents(), ["one", "two", "three"])
        dialog.close()

    def test_clipboard_preview_appears_only_for_pending_text(self):
        window = QuickClipWindow()
        window.show()
        self.app.processEvents()
        self.assertFalse(window.settings_panel.isVisible())
        self.assertFalse(window.preview_panel.isVisible())

        QApplication.clipboard().setText("sample copied text")
        self.app.processEvents()
        self.assertTrue(window.preview_panel.isVisible())
        self.assertEqual(window.clipboard_preview.toPlainText(), "sample copied text")
        window.add_preview()
        self.assertFalse(window.preview_panel.isVisible())
        self.assertEqual(window.store.all()[-1]["content"], "sample copied text")
        window.store.close()
        window.close()


if __name__ == "__main__":
    unittest.main()

