# CodeNod security

CodeNod lets a watch approve actions on a computer, so it is built to fail closed: when
anything is wrong, nothing is approved and Claude Code shows its normal prompt.

## Design

| Risk | What CodeNod does |
| --- | --- |
| Someone else reaches the bridge | It listens on 127.0.0.1 only. You expose it with `tailscale serve`, which only devices on your Tailscale network can reach, over HTTPS with a real certificate. On a shared Tailscale network, such as a work one, that includes other people's devices: the pairing words still protect the bridge, but a personal Tailscale account is best. Setup shares the port only once the CodeNod bridge answers on it, and never replaces something Tailscale already shares at your address. The watch app refuses plain http addresses, except 127.0.0.1 for testing in the simulator. |
| Someone guesses the pairing words | The watch token is five words picked at random from 1,024 (50 bits), compared in constant time. Wrong guesses are answered one at a time, each after a 1-second delay, so trying them all would take over 30 million years, and only devices on your Tailscale network can reach the bridge to try. The hook token is 128 bits and never leaves the computer. |
| The watch token leaks | It can only read status and answer waiting requests. It cannot create requests or fake Claude Code events: those need a separate hook token that never leaves the computer. `/codenod:new-token` replaces the watch token at once, without a restart. |
| Token files are read by other users | `~/.codenod` is mode 700 and the tokens, the pairing page and the log are mode 600. Tokens are never passed on a command line. |
| The pairing words reach the AI | With the plugin, `/codenod:setup`, `/codenod:pair` and `/codenod:new-token` never print the pairing words. They open a page on your computer instead, so the words are never in the chat or sent to Anthropic. |
| The bridge starts when you did not want it | The plugin starts the bridge only after you have run `/codenod:setup`, only on 127.0.0.1, and only when Claude Code sends it an event. |
| The watch shows one thing while another runs | Approval text is limited to printable ASCII. Look-alike letters, zero-width characters, right-to-left overrides and emoji are shown as escapes such as `\u0430`. Edits are shown as diffs against the text being replaced, and full writes against the file on disk. When a long line wraps, its continuation is drawn after a grey triangle that no character can draw, so it never looks like a new line, and a space at the break stays visible. |
| A dangerous part is hidden in a long request | Requests are cut at 2,000 characters. The watch then says how much was not shown, and allowing asks for a second confirmation. Allowing before every page has been on screen also asks for a second confirmation. |
| Claude approves its own requests | The plugin's commands may run only their own exact command without asking, nothing else. Requests that touch CodeNod's own files, tokens or bridge get a yellow `!` warning: allowing one could let Claude answer its own requests. |
| An action is riskier than it looks | Files outside the project folder and commands that run outside Claude Code's sandbox get a yellow `!` warning line. |
| An old answer approves a new request | Every request has its own random ID. An answer counts only for that ID while it is still waiting. The menu closes if the request is answered on the computer, and a repeated answer cannot change a decision. |
| Approval by accident | Nothing is approved in one press: START or a tap opens a menu, and you then pick Allow. |
| Approval by default | A request with no answer, a timeout, a lost connection or any error means no decision, so Claude Code asks on the computer as usual. |
| Requests flood the watch | At most 20 requests wait at once; any more go straight to the normal prompt. Request bodies are size-limited and slow clients are dropped after 30 seconds. |
| Your settings file is damaged | `install` and `uninstall` refuse to change a settings file they cannot read. They keep a backup, keep your other hooks, write atomically and keep the file's permissions. |
| Data leaves your devices | Nothing is sent to the developer or any third party apart from Tailscale and Garmin, which carry the encrypted traffic. See [PRIVACY.md](PRIVACY.md). |

## Limits

- Anyone who holds your unlocked watch while CodeNod is open can answer a waiting request.
  Use your watch's PIN lock if that matters to you.
- Anyone with both your pairing words and access to your Tailscale network can answer requests.
  Keep both private, and remove devices you no longer use from Tailscale.
- The watch can only show what Claude Code passes to its permission hook. Decide on the
  computer when you are unsure.
- `tailscale funnel` would make the bridge public. Do not use it with CodeNod.
- If you let Claude Code run commands without asking (auto mode, or broad allow rules), it could
  read the pairing words and answer its own requests. CodeNod warns about requests that touch its
  files, but a command can hide what it does. Keep CodeNod for sessions where Claude asks first.

## Reporting a problem

Please report security problems privately to: creatcodev@gmail.com.
Do not open a public issue for them.
