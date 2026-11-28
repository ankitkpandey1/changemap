# Prototype

Throwaway scripts that prove the idea. Python only. Do not extend them; build from `SPEC.md`.

- `index.py`: reads one source tree with `ast`: definitions, calls, entry points.
- `page.py`: compares two trees and writes the page (layout by Graphviz `dot`).
- `run.sh`: prepares the two trees from git and runs `page.py`.

Known faults are listed in SPEC.md section 9.
