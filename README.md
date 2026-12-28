# CodeNod

Answer Claude Code from your Garmin watch. See what it is working on, read exactly what it
wants to run or change, and allow or deny it with a press.

```
Claude Code ──hooks──> CodeNod bridge on your computer <──HTTPS (Tailscale)── phone <──Bluetooth── watch
```

CodeNod works with Claude Code in the terminal and in VS Code. It is not made by or
affiliated with Anthropic.

## What you need

- A Garmin watch with Connect IQ 4.0 or newer (Forerunner 165/255/265/570/965/970, fēnix 7/8,
  epix 2, Venu 2/3/4/Sq 2/X1, vívoactive 5/6, Instinct 3 AMOLED, MARQ 2/3, and more). It must be
  paired with the Garmin Connect app on your phone.
- Claude Code on macOS or Linux, and Python 3.8 or newer (`python3 --version`). Windows isn't
  supported yet: there the plugin does nothing, and Claude Code asks on the computer as usual.
- [Tailscale](https://tailscale.com/download), free, on your computer and your phone.

## Set up (about 5 minutes)

For every step with what you should see, and fixes for common problems, see the
[setup and troubleshooting guide](SETUP.md).

1. **Install CodeNod on your watch** from the Connect IQ Store.
2. **Install [Tailscale](https://tailscale.com/download)** on your computer and your phone, and
   sign in to the same account on both. It is free, and it lets your phone reach your computer
   privately. Use a personal Tailscale account: on a shared one, such as a work network, other
   people's devices can reach your bridge too, and only the pairing words keep them out.
3. **Install the CodeNod plugin** in Claude Code (in the terminal or in VS Code):
   ```
   /plugin marketplace add creatcodev/codenod
   /plugin install codenod@codenod
   ```
4. **Run `/codenod:setup`** in Claude Code. It sets up everything it can on your computer
   and tells you the one next step, such as turning on HTTPS in Tailscale. Do that step and
   run `/codenod:setup` again, until it says nothing is left. When it is ready, a page opens
   on your computer with your **bridge address** and five **pairing words**. They are shown
   only in that page, never in the chat, so Claude never sees them.
5. **Enter them on your phone.** In the Garmin Connect app, tap your watch, then
   Activities & Apps > CodeNod > Settings. Enter the address and the five words (capitals and
   spaces don't matter).
6. **Open CodeNod on your watch** and run `/codenod:status` to check that it is connected.

The bridge starts by itself whenever Claude Code does, so there is nothing to keep running.

### Without the plugin

You can also use the bridge on its own. Download [`plugin/bridge/codenod.py`](plugin/bridge/codenod.py)
to a folder where it can stay, such as `~/codenod/`, and run
`python3 ~/codenod/codenod.py setup`. Without the plugin, setup adds CodeNod's hooks to
`~/.claude/settings.json` (keeping a backup) and shows the address and pairing words in the
terminal. `codenod.py autostart on` starts the bridge when you log in.

## Using it

| Button | While Claude works | When Claude asks |
| --- | --- | --- |
| START or tap | | Choose: Allow once, Deny, Deny and stop |
| UP / DOWN (or swipe) | Switch between sessions | Scroll through the request |
| BACK | Close the app | Close the app (the request keeps waiting) |

- **Run command** shows the full command. **Edit file** and **Replace file** show a diff: removed
  lines start with `-` in red, added lines with `+` in green.
- Yellow lines starting with `!` need a careful look: a file outside the project, or a command
  that runs outside Claude Code's sandbox.
- Long requests are cut at 2,000 characters. Then the watch says so, and allowing asks you to
  confirm. Check the full text on your computer first.
- Claude Code also shows its normal prompt on your computer. Whichever you answer first counts.
- Claude's questions and plans need typed answers, so the watch says "Needs you" and you answer
  them on the computer.

### Alerts when the app is closed

The watch buzzes for each request while CodeNod is open. When it is closed, the watch checks
every 5 minutes (Garmin's shortest interval) and offers to open CodeNod if something is
waiting. It keeps reminding you while the request waits. Turn this off in the app's settings.

## Good to know

- The watch is asked only when Claude Code would ask you. In auto mode that is rare.
- The computer must be awake, the bridge running, and the phone near the watch. Keep Tailscale
  connected on the phone: the watch reaches your computer through it.
- While Claude works or waits for you, the bridge keeps the computer from going to sleep by
  itself (macOS `caffeinate -i`, or `systemd-inhibit` on Linux). The screen can still turn off,
  and closing a laptop's lid still puts it to sleep. To turn this off, set
  `CODENOD_KEEP_AWAKE=0` for the bridge.
- While CodeNod is open it checks every 3 seconds when Claude is busy and every 10 seconds
  when nothing is going on.
- If the bridge is off or unreachable, Claude Code works as if CodeNod were not installed.
  **Nothing is ever approved automatically**: a request with no answer goes back to your
  computer's normal prompt.
- Keep the pairing words private. With them and your Tailscale access, someone could answer
  Claude Code's requests on your computer. To replace them, run `/codenod:new-token` and
  enter the new ones on your phone. The old ones stop working at once.

## Uninstall

In Claude Code, run `/plugin uninstall codenod@codenod`. Then, in a terminal:
```
pkill -f "codenod.py serve"        # stop the bridge (or log out)
tailscale serve --https=443 off    # stop sharing it with your phone
rm -r ~/.codenod                   # remove the pairing words and log
```
Then remove the app from your watch in the Garmin Connect app.

Without the plugin, run `codenod.py autostart off`, `codenod.py stop` and
`codenod.py uninstall` instead of the plugin uninstall and `pkill`.

## Privacy and security

See [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md). In short: no accounts, no
analytics, no servers of ours. Your code and commands go only from your computer to your own
watch.

## For developers

The Claude Code plugin is in `plugin/` (the marketplace file is `.claude-plugin/marketplace.json`).
Try it without installing: `claude --plugin-dir plugin`. Check it with `claude plugin validate plugin`.
Run the bridge tests with `python3 -m unittest discover -s plugin/bridge`.

## License

The plugin and bridge may be used with the CodeNod watch app, but not copied, shared or sold.
See [plugin/LICENSE](plugin/LICENSE).
