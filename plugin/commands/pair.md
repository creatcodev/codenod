---
description: Show the CodeNod bridge address and pairing words for your phone, in a local page
allowed-tools: Bash(sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" pair --plugin)
---
!`sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" pair --plugin`

Above is the result. If it says a page opened, the address and pairing words are in that page in
the user's browser, deliberately not here; if it says a browser couldn't be opened, pass on its
instruction. Tell the user to enter them in Garmin Connect on their phone: tap the watch, then
Activities & Apps (or Connect IQ Apps) > CodeNod > Settings. Then open CodeNod on the watch and
run /codenod:status. Never ask for the pairing words and don't try to read them from disk.
