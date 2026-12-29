"""A big project keeps Dorico busy after the export: closing the copy must wait for it (no Dorico needed)."""
import os
import tempfile
import unittest
from unittest import mock

from dorico_bridge import workflows


class Slow:
    """Answers "which projects are open" only at the third try after the export, like Dorico with 48 layouts."""

    def __init__(self, dest):
        self.dest, self.busy, self.closed = dest, 0, False

    def projects(self):
        if self.busy:
            self.busy -= 1
            raise RuntimeError("TIMEOUT (job x still queued or running)")
        return ["Song"] if not self.closed and os.listdir(self.dest) else []

    def open(self, path):
        return True, "opened"

    def command(self, *c, **k):
        open(os.path.join(self.dest, "01 - Full score - Song.pdf"), "w").close()
        self.busy = 2
        return True, "done (remote) | log errors: 0"

    def close_all(self, discard=False):
        self.projects()
        self.closed = True
        return True, "closed"


class ExportPdfs(unittest.TestCase):
    def test_waits_until_dorico_answers_again(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("dorico_bridge.layout.copy_with_export_folder"), \
                mock.patch("dorico_bridge.workflows.time.sleep"):
            hs = Slow(d)
            r = workflows.export_pdfs(hs, "/x/Song.dorico", d, d)
            self.assertEqual((r["ok"], r["pdfs"], hs.closed), (True, ["01 - Full score - Song.pdf"], True))


if __name__ == "__main__":
    unittest.main()
