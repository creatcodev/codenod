# CodeNod privacy policy

Last updated: 23 December 2026

CodeNod has two parts: the watch app, and the bridge program you run on your own computer.
Neither one sends anything to us. We run no servers, and there are no accounts, ads,
analytics or tracking.

## What the watch app handles

- **Your settings**: the bridge address, the pairing words and the alert setting. They are kept by
  Garmin on your watch and in the Garmin Connect app on your phone, like any Connect IQ app's
  settings.
- **What it shows**: names of the folders Claude Code is working in, your latest prompt,
  Claude's latest message and activity, and the full text of what Claude asks to run or
  change. The app fetches these from your bridge only while it is open and keeps them only in
  memory. Nothing is saved on the watch.
- **In the background** (if alerts are on), it asks your bridge only how many requests are
  waiting. No request text is fetched.

The watch talks only to the address you enter. Garmin's phone app carries these requests
over Bluetooth and your phone's internet connection, as it does for every Connect IQ app.

## What the bridge handles

The bridge receives Claude Code's events on your computer and serves them only to a client
that has your pairing words. It listens on 127.0.0.1 only. It keeps sessions and requests in memory
and forgets them when it stops. On disk it keeps only:

- `~/.codenod/watch_token` (your pairing words) and `~/.codenod/hook_token`, readable only
  by you;
- `~/.codenod/pair.html`, readable only by you: the page that shows your bridge address and
  pairing words when you run `/codenod:setup` or `/codenod:pair`. It is opened in your own
  browser from disk and sent nowhere;
- `~/.codenod/bridge.log`, readable only by you: the time, the decision and the tool name of
  each answer from the watch (for example `14:02:11  allow from watch: Bash`), never the
  command itself;
- without the plugin, a backup of your Claude Code settings file, made when you install or
  remove the hooks.

With the plugin, the pairing words are never shown in the Claude Code chat, so they are not
sent to Anthropic. The rest of what Claude Code sends to Anthropic is covered by its own terms.

## Third parties

You reach the bridge through [Tailscale](https://tailscale.com/privacy-policy), which you
install and sign in to yourself. Its traffic is end-to-end encrypted between your own
devices. Garmin's [privacy policy](https://www.garmin.com/privacy/) covers the Connect IQ
platform and the Garmin Connect app.

## Children

CodeNod is a developer tool and is not directed at children.

## Contact

Questions: creatcodev@gmail.com
