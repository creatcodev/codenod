# Set up CodeNod, and fix problems

This guide takes about 10 minutes. You need your computer, your phone and your watch.

## Before you start

Check that you have:

- [ ] **A Garmin watch** that runs Connect IQ 4.0 or newer, paired with the **Garmin Connect** app
      on your phone.
- [ ] **Claude Code** on **macOS or Linux**, in the terminal or in VS Code. Windows isn't
      supported yet.
- [ ] **Python 3.8 or newer** on the computer. Check in a terminal: `python3 --version`.
      On a Mac without it, run `xcode-select --install`.
- [ ] A few minutes to install **Tailscale** (free) on the computer and the phone.

## How it fits together

```
Claude Code ──> CodeNod bridge on your computer <── Tailscale (private, HTTPS) ── phone <── Bluetooth ── watch
```

The bridge is a small program that runs on your computer while Claude Code does. Your watch
talks to it through your phone, over Tailscale, which only your own devices can use.

## Step by step

### 1. Install CodeNod on your watch

Get **CodeNod** from the Connect IQ Store (in the Connect IQ Store app on your phone, or on
the Garmin website) and send it to your watch.

**You should see:** CodeNod in your watch's apps list. If you open it now, it asks you to set it
up. That's expected.

### 2. Install Tailscale on your computer and your phone

1. Download Tailscale from [tailscale.com/download](https://tailscale.com/download) for your
   computer and for your phone.
2. Sign in to the **same account** on both, and switch Tailscale **on** on both.

Use a personal Tailscale account. On a shared one, such as a work network, other people's
devices can reach your bridge too, and only the pairing words keep them out.

**You should see:** in the Tailscale app, both your computer and your phone listed as connected.

### 3. Install the CodeNod plugin in Claude Code

In Claude Code, type these two lines, one at a time:

```
/plugin marketplace add creatcodev/codenod
/plugin install codenod@codenod
```

**You should see:** "Successfully installed plugin: codenod@codenod". Then quit Claude Code and
start it again, so the plugin is fully loaded.

### 4. Run the setup

In Claude Code, type:

```
/codenod:setup
```

It checks everything, fixes what it can by itself, and shows a list:

- Lines starting with `ok` are done.
- Lines starting with `--` are still to do. Lines starting with `!!` need your attention first.
- The **Next:** line at the bottom tells you the one thing to do now. Do it, then run
  `/codenod:setup` again.
- Repeat until it says **Next: Nothing**.

The step most people need is turning on **HTTPS in Tailscale**: open
[login.tailscale.com/admin/dns](https://login.tailscale.com/admin/dns), turn on **MagicDNS**
and **HTTPS Certificates**, then run `/codenod:setup` again.

On a new Tailscale account, setup may also say **Tailscale needs your OK** and show a link.
Open the link, click **Enable**, then run `/codenod:setup` again. The first time can take up to
a minute while Tailscale gets the HTTPS certificate for your address.

**You should see:** a page opens in your computer's browser with your **bridge address**
(it starts with `https://` and ends with `.ts.net`) and five **pairing words**. They are shown
only in that page, never in the chat, so Claude never sees them. If you close the page, type
`/codenod:pair` to open it again.

### 5. Enter the address and words on your phone

1. Open the **Garmin Connect** app on your phone.
2. Tap your watch, then **Activities & Apps** > **CodeNod** > **Settings**.
3. In **Bridge address**, enter the address from the page, for example
   `https://my-mac.tail1234.ts.net`.
4. In **Pairing words**, enter the five words. Capitals and spaces don't matter.
5. Save.

### 6. Open CodeNod on your watch

**You should see:** "Connecting...", then "Connected. Start a Claude Code session on your
computer." If you see a red message instead, find it under [Messages on the
watch](#messages-on-the-watch).

### 7. Check the connection

In Claude Code, type:

```
/codenod:status
```

**You should see:** `ok  Watch connected (checked in ... seconds ago)` and
**Next: Nothing**.

### 8. Try it

In Claude Code, ask: *Run the command `echo hello from CodeNod`*

1. Your watch buzzes and shows **Run command** with `echo hello from CodeNod`.
2. Press **START**, or tap the screen.
3. Choose **Allow once**.

Claude runs the command. You're set up. The bridge starts by itself whenever Claude Code does,
so there is nothing to keep running.

## Using it day to day

- **Keep CodeNod open on your watch while you're away.** Then it buzzes the moment Claude needs
  you. When it's closed, an alert can take up to 5 minutes (see the last point).
- **Leave your computer on, with the lid open.** While Claude works or waits for you, CodeNod
  keeps the computer from going to sleep by itself (the screen can still turn off). Closing a
  laptop's lid still puts it to sleep. Once Claude is done, the computer sleeps as usual.
- **Allow once** lets Claude do that one thing. **Deny** asks Claude to try something else.
  **Deny and stop** stops Claude.
- **UP / DOWN** or a swipe scrolls a long request, and switches between sessions when nothing is
  waiting. **BACK** closes the app; the request keeps waiting.
- Red lines starting with `-` are removed, green lines starting with `+` are added. Yellow lines
  starting with `!` need a careful look.
- Claude Code still asks on your computer too. Whichever you answer first counts.
- **Needs you** means Claude asked a question that needs a typed answer. Answer it on the
  computer.
- When CodeNod is closed, the watch checks every 5 minutes and offers to open CodeNod if
  something is waiting. You can turn this off in the app's settings on your phone.

## Troubleshooting

When something doesn't work, start by typing `/codenod:status` in Claude Code. It checks every
part and tells you what to do next.

### Messages on the watch

| The watch says | What it means | What to do |
| --- | --- | --- |
| Set up: run /codenod:setup in Claude Code... | The address or the words are missing on the watch. | Do steps 4 and 5. |
| The address must start with https | The address was typed with `http://`, or wrong. | Enter it again exactly as the page shows it, starting with `https://`. |
| Wrong pairing words. Check them in the phone app. | The words don't match the ones on your computer. | Type `/codenod:pair` to see them again and re-enter them on your phone. If you made new words, the old ones no longer work. |
| Phone not connected | The watch can't reach your phone. | Keep the phone near the watch with Bluetooth on, and check that the Garmin Connect app is running and connected to the watch. |
| Your computer isn't answering. Is it awake? | The request didn't get through in time. | Wake the computer. Check that Tailscale is on on **both** the phone and the computer. |
| The bridge isn't running on your computer | Tailscale reached your computer, but CodeNod's bridge isn't running. | Start Claude Code (the bridge starts with it), or run `/codenod:setup`. |
| No CodeNod bridge found. Is it running, and is the address right? | Something answered at that address, but not CodeNod. | Check the address on your phone against the one `/codenod:pair` shows. |
| Too much to show on this watch. Answer on your computer. | The request is too big for this watch's memory. | Answer it on the computer. |
| Can't reach your computer (number) | Another connection problem. The number is Garmin's error code. | Check Tailscale on both devices, the computer is awake and the phone is near. Then run `/codenod:status`. Include the number if you contact support. |
| Not sent. Try again. | Your answer didn't reach the computer. | Answer again on the watch, or on the computer. |
| Already answered | You or someone else answered on the computer first. | Nothing to do. |

### Lines from /codenod:setup or /codenod:status

Each line marked `--` or `!!` comes with a **Next:** step. The most common ones:

| It says | What to do |
| --- | --- |
| Tailscale isn't installed | Do step 2, then run `/codenod:setup` again. |
| Tailscale isn't connected on this computer | Open Tailscale on the computer, sign in and switch it on. |
| HTTPS certificates are off in Tailscale | Turn on **MagicDNS** and **HTTPS Certificates** at [login.tailscale.com/admin/dns](https://login.tailscale.com/admin/dns). |
| No phone found on your Tailscale | Install Tailscale on your phone, sign in with the **same** account and switch it on. |
| Bridge not running | Run `/codenod:setup` again, or start a new Claude Code session. |
| Watch hasn't connected yet | Do steps 5 and 6. |
| Tailscale already shares ... at ... | Another program uses your Tailscale address. Run `tailscale serve status` in a terminal to see what. If you don't need it, run `tailscale serve reset`, then `/codenod:setup`. |
| Tailscale needs your OK to share this computer's address | Open the link it shows, click **Enable**, then run `/codenod:setup` again. |
| ... doesn't answer over HTTPS from this computer | Wait a minute and run `/codenod:setup` again: the first time, Tailscale needs a moment to get the HTTPS certificate. If it keeps happening, quit Tailscale on the computer, open it again and run `/codenod:setup`. |
| Couldn't run "tailscale serve" | Run the command it shows in a terminal. On **Linux**, if it says access denied, first run `sudo tailscale set --operator=$USER` once, then run `/codenod:setup` again. |
| Something else is using port 8787 | Another program uses CodeNod's port. Close it, or ask support how to use another port. |
| Old CodeNod hooks in ... would answer twice | You once set CodeNod up without the plugin. Run `/codenod:setup` again: it removes the old hooks. |
| Tailscale Funnel is ON | Your bridge could be reached from the internet. Run `tailscale funnel reset` in a terminal **now**, then `/codenod:setup`. |

### Other problems

**Claude asks on the computer, but the watch shows nothing.**
- Open CodeNod on the watch: it checks every few seconds while open.
- If you just installed the plugin, quit Claude Code and start it again.
- The watch is only asked when Claude Code would ask you. In auto mode, or for things you
  already allowed, Claude doesn't ask at all.
- Run `/codenod:status` and do what it says.

**The watch doesn't buzz when CodeNod is closed.**
That alert comes at most every 5 minutes (Garmin's limit), so it can take a while. Check that
**Alert me when the app is closed** is on in the app's settings on your phone. Some watches
also hold alerts back during sleep mode or Do Not Disturb.

**It worked yesterday, today it doesn't.**
Usually one of these: the computer went to sleep (or its lid was closed), Tailscale got switched off on the phone, the
phone's battery saver closed the Garmin Connect app, or the phone is too far away. Check them,
then open CodeNod again.

**"CodeNod needs Python 3" in Claude Code.**
On a Mac, run `xcode-select --install` in a terminal and try again. On Linux, install
`python3` with your package manager.

**I use Windows.**
CodeNod doesn't support Windows yet. The plugin does nothing there, and Claude Code asks you on
the computer as usual.

**My phone or watch was lost, or someone saw the pairing words.**
Type `/codenod:new-token` in Claude Code. The old words stop working at once. Enter the new ones
on your phone.

### Start over

1. Type `/codenod:new-token` in Claude Code to make new pairing words.
2. Type `/codenod:setup` and work through the steps until nothing is left.
3. Enter the address and the new words on your phone (step 5), and open CodeNod on the watch.

### Still stuck?

Email **creatcodev@gmail.com** with:

- your watch model, your phone (iPhone or Android), and your computer (macOS or Linux);
- what the watch says;
- the output of `/codenod:status`.

Never send your pairing words: we will never ask for them.
