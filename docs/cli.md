# Commands

Run each one with `uv run hrct <command> --help` to see every option.

| Command | What it does | Network |
|---|---|---|
| `fetch` | Shows what would be downloaded. With `--execute` it really downloads, one request every 5 s | Only with `--execute` |
| `parse` | Checks the captures and splits each act into blocks | No |
| `sheet-new` | Creates an empty annotation sheet. It never overwrites one. `--test` for the test acts | No |
| `sheet-convert` | Converts the sheet into reviewed changes. `--test` for the test acts | No |
| `extract` | Finds changes with rules. It leaves the test acts out | No |
| `evaluate` | Compares the rules with the annotations. `--final` measures the test acts, once | No |
| `site-data` | Gathers the reviewed changes and their evidence in `data/site.json` | No |
| `site` | Builds the pages from `data/site.json` | No |

`parse`, `sheet-new`, `sheet-convert`, `extract`, `evaluate` and `site-data` need the captured pages, which are not in the
repository. `site` does not.

The site is published by hand with the `Publish site` workflow, from `main`.
