# Nintendo Wii U hardware acceptance record

Compile success and Cemu are useful diagnostics, but neither replaces this
real-hardware record. Fill in the exact commit, console environment, and WUHB
hash used for release.

## Build identity

| Field | Value |
| --- | --- |
| Git commit | PENDING |
| WUHB SHA-256 | PENDING |
| Console firmware | PENDING |
| Aroma/version | PENDING |
| AppAssets SHA-256 | `12ba02478978819bd37407eb27bf54ed8b34a93ba814356ddbe2ad4c0c988c20` |

## Storage and bootstrap

| Test | Result | Evidence/notes |
| --- | --- | --- |
| Fresh account creates title SaveData | PENDING | |
| First launch validates bundled expanded AppAssets without extraction | PENDING | |
| Relaunch uses the same read-only AppAssets root | PENDING | |
| WUHB contains no legacy `AppAssets.zip` duplicate | PENDING | |
| Two Wii U users retain independent identity and state | PENDING | |
| Downloads are account-scoped; identity/state use title SaveData | PENDING | |
| Startup failure is readable rather than a black screen | PENDING | |

## Graphics, input, lifecycle, and audio

| Test | Result | Evidence/notes |
| --- | --- | --- |
| TV and GamePad render the complete title | PENDING | |
| Calibrated GamePad touch down/drag/up works | PENDING | |
| B/back and Plus/clean-exit work | PENDING | |
| Motion-backed engine queries return live values | PENDING | |
| Native software keyboard accepts normal and password text | PENDING | |
| HOME/resume x20 at title, home, live, and download | PENDING | |
| Touch is canceled on foreground release | PENDING | |
| Audio routes to TV and GamePad without underruns | PENDING | |
| Audio resumes cleanly after HOME and controller changes | PENDING | |

## Network and media

| Test | Result | Evidence/notes |
| --- | --- | --- |
| HTTPS login succeeds with certificate verification | PENDING | |
| Base and on-demand downloads publish atomically | PENDING | |
| Connectivity loss fails promptly and retry recovers | PENDING | |
| Movie playback renders and audio stays synchronized | PENDING | |
| Suspend during download leaves no partial final file | PENDING | |

## Release decision

- [ ] Every required row is PASS on real hardware.
- [ ] The final WUHB is rebuilt from a clean tree and its hash recorded.
- [ ] No AppAssets, console keys, generated RPX, or WUHB is committed.
- [ ] Cemu and hardware logs contain no assertion, SaveData, TLS, AX, or GX2
      failures.
