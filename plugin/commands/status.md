---
description: Check whether CodeNod and your watch are connected
allowed-tools: Bash(sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" status --plugin)
---
!`sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" status --plugin`

Above is CodeNod's status check; it changed nothing. Summarise it for the user in one or two
sentences: whether everything works, and if not, the "Next:" step in plain words. Never ask for
the pairing words and don't try to read them from disk.
