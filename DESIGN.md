# blood-updater: design

A generic package that lets macOS apps written in Blood update themselves. Its first user is Oxblood
(`BloodyReview`), and other Blood apps will follow. It's fast because it downloads small patches in
the background, and safe because two independent checks have to pass.

## Decided with the user

- "packslip + patches": packslip for trust, mygo's approach for updating, and Apple's code signing check on top.
- packslip signs with an Ed25519 key on the user's Mac (`packslip create --key`), not in a GitHub Action.
  **One key per app**, each its own 1Password item. Never put a private key in a repository, a log or a chat.
- Folder `blood-updater`, package name `blood-updater`.
- Oxblood's first release **waits for this updater**. It then ships without Sparkle, so no copy with Sparkle exists and
  nothing has to migrate.
- How much work it takes to build is not a reason to choose or drop something.
- macOS (Apple silicon), GitHub Releases and English first.

## How an update goes

1. **Look.** Shortly after launch, then now and then, get the signed manifest of the latest release.
2. **Check the manifest** against the app's built-in public key, its project name, and a version newer than the running
   one. Never install an older version.
3. **Download** the patch from the running version, or the whole app when there's none or anything about it fails.
4. **Check the download**: size and SHA-256 from the signed manifest, then every file of the result, then macOS's
   Security framework: valid signature, the expected bundle id and the expected Apple team.
5. **Swap** once the app has quit, so that its Dock icon stays put, with the old one kept beside it. Then relaunch if asked.
6. **Prove itself.** The new version is good once it shows its first window, quits normally, or says so. If its first
   start ended before that, the next one puts the old version back, never offers the bad one again, and tells the app once.

## Learned from mygo

Read https://mygo.run/docs/updates, https://mygo.run/docs/plugins/updater, and `updater.go`, `updater_rollback.go` and
`internal/update/` in https://github.com/egoist/mygo (MIT).

- An app that reads files before its first window needs a call that judges the start before that. Oxblood does: it loads
  settings and drafts.
- Opening the app twice during the first start must not count as a crash (mygo holds a lock file).
- If a second update is installed before the restart, the version that ran is the one to keep.
- A signature must cover the app, the version, and the version a patch starts from, not just the bytes.
- Publish the manifest last. Show the notes of every version skipped, from `CHANGELOG.md`, and refuse to build a release
  without notes.
- The engine and the update window are separate: an app can draw its own. Oxblood keeps its sidebar row.
- Skip this version, remind me later, automatic install, and an optional beta channel.
- An app that can't write where it's installed, or a development build, says so and never tries.

Ours alone: before the first start of an update, back up the data files the app names, and put them back with the old
version. Otherwise it may not be able to read what the new one wrote.

## Measured (2026-12-28, M-series Mac, two real Oxblood builds a few hours of work apart)

| | |
|---|---|
| Whole app, `zstd -19` | 3.0 MB |
| Patch of the whole app as one tar, `zstd -19 --long=27 --patch-from` | 0.54 MB |
| Applying it with Blood's `std.compress.zstd` | about 5 ms; 14 ms for a 45 MB file |
| packslip's Rust crate, verify only, linked | 2.0 MB |
| Key-only checker (`prototype/checker`), linked | 0.32 MB, 0.13 MB compressed |
| Checking the 4.3 MB DMG | under 10 ms |

- Blood applies the patches byte for byte with `Dict.raw_content(old)` and `decompress_with_dict`. A wrong old file and
  a cut patch were refused.
- `packslip create --key K --no-log -m release.toml` signed a DMG and a patch together. The patch went in as
  `--resource "x-patch=asset:FILE"`, and `[extensions."develiott.com/updater"]` said which version it starts from.
- The prototype checker accepted packslip's bundles and refused another key, a changed DMG and another version.

`prototype/` holds that code. It's a sketch to learn from, not to ship.

## Watch out

- Blood's own cryptography and TLS are unaudited, and its guide says not to use them in production. Verify signatures
  with `ed25519-dalek` through the checker, and download with `NSURLSession` (Oxblood's `mac/oxblood_net.m` shows how).
- Ship the checker prebuilt, with its source and a reproducible way to build it, so that apps don't need Rust.
- A tar of an installed app may not equal the one made at release time (order, times, ownership, stapled ticket). Patch
  file by file, or rebuild the tar in a fixed way, and check every file of the result either way.
- Real releases are signed with `--log` (decided with the user): the signature and the project's name go to the public Rekor
  log for good, so one the user didn't make can be noticed. Tests always use `--no-log`.
- packslip's `install` refuses key-signed github.com projects. That doesn't matter here, as our updater does the installing.

## Built, and how

Steps 1 to 3 are done. `README.md` says how an app and a release use them.

- **The pack.** An app is packed as a tar made in a fixed way (sorted, no times or owners, two modes). Its SHA-256 is
  signed, a patch goes from one pack to another, and an installed app gives the same pack as at release time.
- **The swap** is one exchange of two folders (`RENAME_SWAP`), so there's always a whole app in place. Which version that
  is gets read from its Info.plist and never from notes, so a power cut can't make the two disagree.
- **The helper** is the app's own program, started with an argument that `begin` handles. It waits until every copy of
  the app has quit.
- **Before the swap** the new version is started once with an argument that only prints its version. One that can't
  start at all is refused while the old one is still in place.
- **A Mac that goes down** during the first start says nothing about the app, so that start gets one more try.
- **Sizes** aren't in packslip's statement, so they're in our extension of it, `develiott.com/updater`, with the notes,
  the patches' starting versions and the lowest macOS.
- **The checker** has no Rust standard library in it, which brought it down to about 0.1 MB in an app.

## Security review (2026-12-28)

By the same author as the code, of the checker and the swap. It isn't an outside audit.

**What holds.** Nothing from the network is unpacked, decompressed or patched before its SHA-256 matches one that the
app's key signed. The checker looks at nothing but the envelope before that signature is good, refuses weak keys, and
survives every cut and changed byte of a bundle. The Apple check asks for the Developer ID, team and bundle id, and was
tried with a real certificate. None of the checker's 37 libraries had a known advisory (osv.dev).

**Fixed.**

- The helper trusted `state.json` for what to install. A program of the same user could have it put in an old, really
  signed version with a known hole. It now checks the signed manifest again, and that the version is a later one.
- An app started with only `--blood-updater` opened as usual, but wasn't counted as open, so it could be replaced
  while it ran. That argument now never opens the app.
- When a data file couldn't be set aside in an undo, such as on a full disk, what the new version wrote was lost. It's
  now left where it is.
- A disk error right after the exchange could leave the new version in place without a way back.
- The hidden folder could be read by other users of the Mac.

**Accepted.**

- A server that keeps showing an old manifest can hide that there's an update. It can't make an app go back.
- The Apple check doesn't ask Apple whether the certificate was revoked, so that it works offline. It takes both keys to
  make an update, and a lost key means a new app.
- A program of the same user can forge an undo, which puts back an old version if the same team signed it. It could
  open that old version by itself anyway.

## Not tested yet

- A real power cut: the tests kill the helper at each step instead.
- `/Applications`, a second user account, and whether the Dock icon stays put.
- A real release: `gh`, 1Password, a notarized app, `--log`, and downloads from GitHub. The tests use a stand-in for `gh`, a
  throwaway key and a server on this Mac.

## Order of work

1. Checker, whole-app download, swap, relaunch and rollback, tested on a small dummy app: crash at first start, power loss
   in the middle of a swap, a full disk, a read-only folder, two copies open, a tampered download.
2. Patches, with the whole app as the way back.
3. A release command: builds the patches from the last three versions, signs, and uploads a draft. The user publishes it.
4. A security review of the checker and the swap.
5. Oxblood: switch it over and remove Sparkle (`scripts/sparkle.sh`, `appcast.sh`, `release-key.sh`, parts of `release.sh`,
   `package.sh` and `mac/oxblood_mac.m`, and the README). Its bundle id is `com.develiott.Oxblood`.

Ask the user before anything is pushed or published.
