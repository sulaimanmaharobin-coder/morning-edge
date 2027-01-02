# Morning Edge: notes for Claude

## One command runs every test

    python3 -m unittest discover -s scan/tests

On Windows use `python`. It needs Python 3.12, node and Playwright. Set up once, from the repository root:

    npm install --no-save playwright@1.63.0
    npx playwright install chromium

## Rules

- Run it before and after any change under `scan/`.
- A failing test means the app is wrong until shown otherwise. Do not weaken, skip or delete a test to get green.
- `scan/tests/test_flows.py` opens the built page in a real browser and covers five flows: publishing, share sizing,
  search and pins, read ticks, and refresh on reopen. A change to one of them needs its test there.
- Tests use made-up feeds and a server on this machine. Never point them at a real account, token or order.
- This file stays in `.claude/`: the publish step copies other root files to the public site.
