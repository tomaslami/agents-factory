# Board page

This folder holds the page of the Agents Factory board (SPEC section 16).

- `index.html`: the whole page in one file, in Spanish. It draws the data files the engine writes under
  `.agentfactory/board/` of a workspace (`version.js`, `workspace.js`, `c/<client>/state.js`, the agent
  files and the week files). It opens from the file system with no server and needs no network; the
  only outside request is the Geist font stylesheet, with system fonts as fallback.
- `demo.py`: writes an invented workspace and its board, so the page can be seen without real clients.

The engine copies the page into each board. To open the board of a workspace:

```
agentfactory dashboard --open
```

## See the demo

From the repository root:

```
py -3 dashboard/demo.py --out "$env:TEMP\agencia-boreal"
```

It prints `{dir, page, url}`; open `url` in a browser. The output folder must be empty, missing or an
earlier demo. To write the same data files again for that folder:

```
py -3 cli/agentfactory.py board rebuild --workspace "$env:TEMP\agencia-boreal"
```

## Tests

```
py -3 -m unittest discover -s tests -p "test_dashboard*.py"
```

`tests/test_dashboard_page.py` checks the file statically (one file, no HTML sinks, no external script,
every route, a Spanish wording for every engine id) and opens every route of the demo board headless in
Edge or Chrome. The browser part is skipped, with the reason, when neither browser is installed; set
`AGENTFACTORY_TEST_BROWSER` to point at another Chromium executable.
