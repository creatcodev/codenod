# CodeNod plugin for Claude Code

Answer Claude Code's permission requests from your Garmin watch. The watch shows exactly
what Claude wants to run or change (commands in full, edits as diffs), and you choose Allow
once, Deny, or Deny and stop.

This plugin is the computer side. You also need the CodeNod app from the Garmin Connect IQ
Store, and Tailscale (free) on this computer and your phone.

## Install

In Claude Code, run:

    /plugin marketplace add creatcodev/codenod
    /plugin install codenod@codenod

Then run `/codenod:setup`.

## Commands

- `/codenod:setup`: sets up everything it can and tells you the next step. Run it until it
  says nothing is left.
- `/codenod:status`: checks the connection without changing anything.
- `/codenod:pair`: shows the address and the five pairing words for your phone, in a page
  on your computer.
- `/codenod:new-token`: replaces the pairing words. The old ones stop working at once.

The pairing words are never shown in the chat, so they never reach Claude.

## What it does

The hooks send Claude Code's status and permission requests to a small bridge on this
computer (`bridge/codenod.py`, Python standard library only, listening on 127.0.0.1). The
bridge starts by itself with Claude Code. Your phone reaches it through `tailscale serve`, so
only your own devices can. Nothing is ever approved automatically: if anything goes wrong,
Claude Code asks you on the computer as usual.

Needs Python 3.8 or newer, on macOS or Linux. Windows isn't supported yet: there the plugin
does nothing, and Claude Code asks on the computer as usual.

## Uninstall

    /plugin uninstall codenod@codenod

Then stop the bridge (`pkill -f "codenod.py serve"`, or log out), and if you like remove
`~/.codenod` and turn off `tailscale serve` (`tailscale serve --https=443 off`).
