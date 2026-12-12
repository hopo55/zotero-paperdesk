# zotero-paperdesk

Turn your Zotero library into **one plain folder per paper**, with an optional Notion index.

```
papers/2024-CVPR-Title of the paper/
├── 2024-CVPR-Title of the paper.pdf   # a copy; Zotero keeps its own
└── summary.md                         # your notes, with frontmatter from Zotero
```

It runs outside any editor, so the result works with Obsidian, VS Code, `grep`, or an AI coding agent.

## Example

Output for two papers tagged in Zotero, with those tags listed under `topics:` in `paperdesk.yaml`:

```console
$ paperdesk import
2 items in the library
  + 2017-NeurIPS-Attention Is All You Need
  + 2016-CVPR-Deep Residual Learning for Image Recognition
done: created 2, skipped 0, duplicates 0, no pdf 0, pdfs added 0, topics added 0
$ paperdesk validate
2 notes, 0 errors, 0 warnings
```

Frontmatter of one `summary.md` (shortened):

```yaml
title: Attention Is All You Need
type: paper
citekey: vaswani2017
topics:
- Natural Language Processing
authors:
- Vaswani, Ashish
venue: NeurIPS
year: 2017
status: to-read
zotero: zotero://select/library/items/AB12CD34
pdf: 2017-NeurIPS-Attention Is All You Need.pdf
```

## How it differs

| Tool | What it does | What paperdesk does instead |
|---|---|---|
| [Notero](https://github.com/dvanoni/notero) | Zotero items to Notion | Makes local folders; Notion is only an index of them. The two can share a database. |
| [ZotLit](https://github.com/aidenlx/zotlit), [Zotero Integration](https://github.com/community-archive/obsidian-zotero-integration) | Obsidian plugins that write notes and annotations | A command line tool that also keeps the PDF next to the note. It does not import annotations. |

## Install

```bash
pipx install git+https://github.com/hopo55/zotero-paperdesk
```

You need Python 3.9+, [Zotero](https://www.zotero.org) with [Better BibTeX](https://retorque.re/zotero-better-bibtex/), and,
for tags, *Settings → Advanced → Allow other applications on this computer to communicate with Zotero*.

## Use

```bash
cd ~/my-vault
paperdesk init               # writes paperdesk.yaml
paperdesk check              # tests the connections
paperdesk import --dry-run   # shows what would be created
paperdesk import
paperdesk validate
```

Running `import` again only adds what is new. It also fills in PDFs and topics that arrived late.
To run it automatically, put it in cron, launchd or Task Scheduler.

## What is safe to rely on

- Note bodies are never overwritten.
- Nothing is deleted. `import --prune` moves papers that left Zotero into `papers/_removed/`,
  and stops if more than half of them look removed.
- A deleted folder is not recreated unless you pass `--all`.
- `--prune` is only as accurate as the library listing. Set `export_file` (see Limits) before using it.

## Topics

List your topics in `paperdesk.yaml`. Zotero tags and collection names that match (or are listed in
`topic_aliases`) go into each note's `topics`. Unknown tags never create new topics.

## Notion index (optional)

1. Create a database with a title property, and text properties `Citation Key` and `Vault Path`.
   `Topic` (multi-select or relation), `Venue` (select), `Year` (number) and `Status` (select) are used if present.
2. Create an [integration](https://www.notion.so/my-integrations), connect it to the database, and set `NOTION_TOKEN`
   (environment variable or `<vault>/.env`).
3. Put the data source ID under `notion:` in `paperdesk.yaml`.

```bash
paperdesk sync --dry-run
paperdesk sync
```

Only the index is sent: title, citekey, path, topics, venue, year and status. Never the note body or the PDF.
Rows of papers you pruned are moved to Notion's trash. `--archive-orphans` does the same for rows whose note
no longer exists; try it with `--dry-run` first.

## Limits

- `import` was tested on macOS against a real library. Notion writes are covered by mocked tests and a dry run only.
- On Linux only the unit tests have been run (Python 3.9 and 3.12), not against a real Zotero. Windows is untested.
- Without `export_file`, the library is read through Better BibTeX search, which is best effort.
  For an exact list, set up a *Better CSL JSON* auto-export and point `export_file` at it.
- My Library only, not group libraries.

## Development

```bash
pip install -e .
python -m unittest discover -s tests
```

MIT License.
