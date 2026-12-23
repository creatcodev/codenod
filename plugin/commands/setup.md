---
description: Set up CodeNod, to answer Claude Code from your Garmin watch
allowed-tools: Bash(sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" setup --plugin)
---
!`sh "${CLAUDE_PLUGIN_ROOT}/bin/codenod" setup --plugin`

Above is the output of CodeNod's setup, which has already done what it can on this computer.
Tell the user briefly, in plain words, what is now done and what the single "Next:" step asks
them to do, explaining it so someone new to Tailscale or Garmin Connect can follow. If the next
step is on their phone, say where to tap. Tell them to run /codenod:setup again after doing it,
until it says there is nothing left to do.

Only say that a page with the address and pairing words opened if the output above says so. That
page is the only place they are shown: they are deliberately not in this chat. Never ask the
user to paste the pairing words here, and don't try to read them from disk. Don't add anything the output
doesn't say.
