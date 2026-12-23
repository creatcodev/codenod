---
description: Replace the CodeNod pairing words (the old ones stop working at once)
allowed-tools: Bash(sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" new-token --plugin)
disable-model-invocation: true
---
!`sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" new-token --plugin`

Above is the result: new pairing words were made and the old ones no longer work. If it says a
page opened, the new words are in that page in the user's browser, deliberately not here; if it
says a browser couldn't be opened, pass on its instruction. Tell the user to enter the new words
in Garmin Connect on their phone (tap the watch, then Activities & Apps > CodeNod > Settings).
Never ask for the pairing words and don't try to read them from disk.
