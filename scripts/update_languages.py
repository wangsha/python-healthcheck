"""Refresh the static language directory from Chrome Translate's target list."""

import json
from pathlib import Path
from urllib.request import urlopen

SOURCE = "https://translate.googleapis.com/translate_a/l?client=chrome&hl=en"
HOME = "https://wangsha-python-healthcheck.docs7.io/"
INTRO = """---
title: "Languages"
description: "Find a Chrome Translate language or open the guide in Google Translate."
---

## Translate the current page in Chrome

Right-click the guide you want to read, select **Translate**, then use the
translation menu to choose another language. You can also use the Translate
icon in the address bar. [Chrome instructions](https://support.google.com/chrome/answer/173424)

## Choose a language

These {count} languages come from [Chrome Translate's target list]({source}).
Use **Ctrl+F** or **⌘F** to find a language. Availability can vary by browser.

English opens the original guide. Other links open the public documentation
homepage in Google Translate. Check the original before copying commands.

"""


def directory(targets):
    links = []
    for code, label in sorted(targets.items(), key=lambda item: item[1].casefold()):
        url = (
            HOME
            if code == "en"
            else f"https://translate.google.com/translate?sl=en&tl={code}&u={HOME}"
        )
        links.append(f"[{label}]({url})")
    # Read down each column in alphabetical order.
    height = (len(links) + 2) // 3
    links.extend([""] * (height * 3 - len(links)))
    columns = [links[i : i + height] for i in range(0, len(links), height)]
    headings = [
        f"{column[0][1]}–{next(s for s in reversed(column) if s)[1]}" for column in columns
    ]
    lines = [" | ".join(headings), "--- | --- | ---"]
    lines.extend(" | ".join(row).rstrip() for row in zip(*columns, strict=True))
    return INTRO.format(count=len(targets), source=SOURCE) + "\n".join(lines) + "\n"


if __name__ == "__main__":
    with urlopen(SOURCE, timeout=15) as response:
        targets = json.load(response)["tl"]
    path = Path(__file__).resolve().parents[1] / "docs7" / "languages.mdx"
    path.write_text(directory(targets), encoding="utf-8")
