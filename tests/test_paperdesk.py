import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zotero_paperdesk import cli, config, importer, naming, notes, notion, zotero

ITEM = {
    "citekey": "doe2024",
    "title": 'A "Quoted" Study: Continual Learning/Edge',
    "container-title": "IEEE/CVF Conference on Computer Vision and Pattern Recognition",
    "issued": {"date-parts": [[2024]]},
    "DOI": "10.1/x",
    "author": [{"family": "Doe", "given": "Jane"}],
}


class Naming(unittest.TestCase):
    def test_folder_name(self):
        name, sure = naming.folder_name(ITEM)
        self.assertEqual(name, "2024-CVPR-A Quoted Study Continual Learning Edge")
        self.assertTrue(sure)

    def test_one_word_venue_is_not_an_initial(self):
        self.assertEqual(naming.venue_of({"container-title": "Sensors"}), ("Sensors", False))

    def test_user_alias_wins(self):
        self.assertEqual(naming.venue_of(ITEM, {"computer vision": "CV"})[0], "CV")

    def test_topics(self):
        matched, dropped = naming.match_topics(
            ["continual learning", "lll", "typo"], ["Continual Learning"], {"lll": "Continual Learning"}
        )
        self.assertEqual((matched, dropped), (["Continual Learning"], ["typo"]))


class Vault(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cli.init(str(self.root))
        self.cfg = config.load(str(self.root))
        self.cfg.topics = ["Continual Learning"]
        self.pdf = self.root / "src.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")
        for target, value in [
            ("load_library", lambda cfg: [ITEM]),
            ("load_meta", lambda: {"doe2024": {"key": "ABC", "tags": [], "collections": []}}),
            ("find_pdf", lambda ck: self.pdf),
        ]:
            patcher = mock.patch.object(zotero, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_import(self):
        importer.run(self.cfg, False, False, False, False)
        return list(notes.papers(self.cfg))

    def test_import_is_idempotent_and_valid(self):
        self.run_import()
        found = self.run_import()
        self.assertEqual(len(found), 1)
        path, fm, _ = found[0]
        self.assertEqual(fm["title"], ITEM["title"])
        self.assertEqual(fm["topics"], ["Continual Learning"])
        self.assertEqual(fm["status"], "to-read")
        self.assertTrue((path.parent / fm["pdf"]).is_file())
        self.assertEqual(cli.validate(self.cfg), 0)

    def test_dry_run_writes_nothing(self):
        importer.run(self.cfg, True, False, False, False)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["paperdesk.yaml", "src.pdf"])

    def test_set_value_keeps_body(self):
        text = "---\ntopics:\n- a\n- b\nx: 1\n---\nbody\n"
        self.assertEqual(notes.set_value(text, "topics", ["c"]), "---\ntopics:\n- c\nx: 1\n---\nbody\n")

    def test_prune_refuses_to_empty_the_vault(self):
        self.run_import()
        self.assertEqual(importer.prune(self.cfg, [], False), 0)
        self.assertEqual(importer.prune(self.cfg, [], False, force=True), 1)
        self.assertEqual(list(notes.papers(self.cfg)), [])

    def test_sync_never_archives_foreign_rows_by_default(self):
        self.run_import()
        self.cfg.notion = {"papers_data_source": "ds"}

        def row(i, path):
            return {"id": i, "properties": {
                "Vault Path": {"type": "rich_text", "rich_text": [{"plain_text": path}]}}}

        rows = [row("manual", ""), row("gone", "papers/old/summary.md"), row("other", "research/a.md")]
        schema = {"Name": "title", "Citation Key": "rich_text", "Vault Path": "rich_text"}
        with mock.patch.dict(os.environ, {"NOTION_TOKEN": "t"}), \
                mock.patch.object(notion.Notion, "schema", return_value=schema), \
                mock.patch.object(notion.Notion, "query", return_value=rows), \
                mock.patch.object(notion.Notion, "create", return_value={"id": "new"}), \
                mock.patch.object(notion.Notion, "update") as update:
            notion.sync(self.cfg, False, False)
            update.assert_not_called()
            rows.append(row("new", "papers/x/summary.md"))
            notion.sync(self.cfg, False, True)
            archived = [c.args[0] for c in update.call_args_list if c.kwargs.get("archived")]
            self.assertEqual(archived, ["gone"])


    def test_relink_after_readding_in_zotero(self):
        path, _, text = self.run_import()[0]
        path.write_text(text + "my notes\n", encoding="utf-8")
        readded = dict(ITEM, citekey="doe2024a")
        meta = {"doe2024a": {"key": "NEW"}}
        self.assertEqual(importer.reconnect(self.cfg, [readded], meta, False), 1)
        fm, text = notes.read(path)
        self.assertEqual(fm["citekey"], "doe2024a")
        self.assertIn("NEW", fm["zotero"])
        self.assertTrue(text.endswith("my notes\n"))

    def test_late_pdf_and_topics_are_backfilled(self):
        with mock.patch.object(zotero, "find_pdf", lambda ck: None), \
                mock.patch.object(zotero, "load_meta", lambda: {}):
            self.run_import()
        self.run_import()
        _, fm, _ = next(notes.papers(self.cfg))
        self.assertEqual(fm["topics"], ["Continual Learning"])
        self.assertTrue(fm["pdf"].endswith(".pdf"))

    def test_sync_archives_pruned_papers_once(self):
        self.run_import()
        importer.prune(self.cfg, [], False, force=True)
        self.cfg.notion = {"papers_data_source": "ds"}
        rows = [{"id": "r1", "properties": {
            "Citation Key": {"type": "rich_text", "rich_text": [{"plain_text": "doe2024"}]}}}]
        schema = {"Name": "title", "Citation Key": "rich_text", "Vault Path": "rich_text"}
        with mock.patch.dict(os.environ, {"NOTION_TOKEN": "t"}), \
                mock.patch.object(notion.Notion, "schema", return_value=schema), \
                mock.patch.object(notion.Notion, "query", return_value=rows), \
                mock.patch.object(notion.Notion, "update") as update:
            notion.sync(self.cfg, False, False)
            notion.sync(self.cfg, False, False)
            update.assert_called_once_with("r1", archived=True)

if __name__ == "__main__":
    unittest.main()
