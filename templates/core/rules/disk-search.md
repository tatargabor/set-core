# Never search the whole disk for a file

The owner, 2026-12-25, verbatim: „oké egész lemez egyetlen fileert nem szabad vegigkeresni SOSEM”.

No `find`, `fd`, `du` or recursive `grep`/`rg` starting at `/`, a home folder, `/home`, `/usr`, `/var`, `/data` or a
mount point. It loads the disk for every other agent on the machine. Instead:

- a program → `command -v <program>`
- a package's files → `dpkg -L <package>`; which package owns a file → `dpkg -S <path>`
- a file in a repository → `git ls-files | grep <name>`
- anything else → a named narrow folder, a sibling repository from `~/.config/set-core/projects.json`, `set-kb search`
- still not found → ask the owner where it is

`set-hook-disk-scan` refuses these commands. A headless coder that starts with empty setting sources loads no hook:
whoever starts one passes it in `--settings` (`hooks.PreToolUse`, matcher `Bash`, command `set-hook-disk-scan`).
