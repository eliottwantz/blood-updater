# blood-updater

Lets a macOS app written in Blood update itself: small patches in the background, two signatures that both have to be
right, and the old version back if the new one doesn't start.

It's for Apple silicon and macOS 15 or later. Releases are on GitHub, or at any address.

**It's new, and only one app uses it so far:** [Oxblood](https://github.com/eliottwantz/Oxblood), which has shipped several
releases with it and really updated through them. The tests update a small app in temporary folders.

## How it works

1. **Look.** It gets the signed manifest of the latest release, and checks it with the public key built into the app.
   An older version is never installed.
2. **Download.** It gets a patch from the version that runs, or the whole app when no patch fits.
3. **Check.** The size and SHA-256 have to match what was signed, and macOS has to accept the app as made by the same
   Apple team.
4. **Swap.** Once the app has quit, the two versions change places in one step, so a power cut leaves one or the other.
5. **Prove itself.** If the new version's first start doesn't go well, the next one puts the old version back, with
   the data it had, and never offers the bad one again.

Releases are signed with [packslip](https://packslip.dev). The way updates work owes a lot to
[mygo](https://mygo.run/docs/updates).

## In an app

Add it to `package.blood`, and run `blood pkg lock`. It works with Blood 0.0.26 to 0.0.30:

```blood
Dep { name: "updater", source: .Git { url: "https://github.com/eliottwantz/blood-updater.git", tag: "v0.4.3", path: "updater" }, caps: [.Fs, .Process, .Env, .Clock, .Stdio], allow_ffi: true }
```

Then call `begin` before anything else in `main`:

```blood
let u = match move updater.begin(updater.Config {
    project: "github.com/you/App", key: PUBLIC_KEY, bundle_id: "com.you.App", version: VERSION
    signer: .Team { id: "YOURTEAM01" }
    data: ["$support/settings.json", "$support/drafts"]
}) {
    .Go { updater } => move updater
    .Exit { code } => return code
}
```

- `key` is the text of the `.pub` file, and `version` has to equal `CFBundleShortVersionString`.
- `data` is what the app writes and couldn't do without. It's copied before a new version first starts, and put back with
  the old version. Leave out caches.
- **A new version is good once it shows a window or quits normally through AppKit.** An app that returns from `main`
  without either has to call `u.confirm()` first. Otherwise the next start takes it for a crash and undoes the update.

Then run `watch` in a task. It looks, downloads and says what happens; the app draws it. `show` runs
on that task, so it should pass the event on to the one that draws.

```blood
let orders = std.sync.Channel.unbounded<updater.Order>()
let t = fork { u.watch(updater.Habits {}, orders) { event => show(event) } }
```

Send `Look`, `Install`, `Stop`, `Skip`, `Later` or `Change` through `orders`, and close it when the app quits. An update
that's ready is put in place after the app quits. To open the app again right after, call `u.relaunch(args)` and quit; if
it doesn't quit after all, call `u.stay()`. `u.blocked()` says why a copy can't update itself, such as a development build.

It looks every six hours, and the time the app was closed counts too, so opening the app again doesn't always look. With
`Habits { at_open: true }`, it does.

An app with a schedule of its own can call `u.check`, `u.install` and `u.settle` instead of `watch`.

## Its toast and notes

`updater_ui` draws all of that for an app made with Blood's `ui`: what's found, the download, the restart, what went
wrong, and the notes of the new version. It shows them with [`toast`](https://github.com/eliottwantz/blood-kin/tree/main/toast),
beside the app's own toasts. An app that wants its own look leaves it out, and draws the events of `watch` itself.

![A new version, its download, and the restart](updater_ui/toasts.png)

It needs three more lines in `package.blood`. The tag of `updater_ui` has to be the one of `updater`, and `toast` the
version shown here: `blood pkg lock` refuses two versions of one package. It's given the same permissions as `updater`,
which it uses, and does nothing with them itself.

```blood
Dep { name: "updater_ui", source: .Git { url: "https://github.com/eliottwantz/blood-updater.git", tag: "v0.4.3", path: "updater_ui" }, caps: [.Fs, .Process, .Env, .Clock, .Stdio], allow_ffi: true }
Dep { name: "toast", source: .Git { url: "https://github.com/eliottwantz/blood-kin.git", tag: "v0.2.2", path: "toast" }, allow_ffi: true }
Dep { name: "ui", source: .Blood, allow_ffi: true, allow_callbacks: ["blood_ui_live_relayout_cb"] }
```

The state has an `Updates` and the toasts, and one message for each. `take` returns what the app has to do:

```blood
namespace app

pub enum Msg {
    Update(updater_ui.Event)
    Toast(toast.Event)
}

pub struct State {
    pub updates: updater_ui.Updates = updater_ui.Updates.new("App", "1.0.0")
    pub toasts: toast.Toasts<Msg> = toast.Toasts.new<Msg>()
    pub orders: Vec<updater.Order> = []
    pub restart: bool = false
    pub h: f32 = 500.0
}

pub fn update(mut s: State, move msg: Msg, mut cmds: ui.Cmds<Msg>) {
    match move msg {
        .Update(e) => for need in s.updates.take(e) {
            match need {
                .Send { order } => s.orders.push(order)
                // If something would be lost, take `.Held { why: "Finish what you're writing first" }` instead.
                .Restart => s.restart = true
                // Open the page of this version's release.
                .Page { .. } => {}
            }
        }
        .Toast(e) => s.toasts.take(e)
    }
    s.updates.show(mut s.toasts) { move e => .Update(move e) }
    s.toasts.run(mut cmds) { move e => .Toast(move e) }
}

pub fn draw(s: State, mut v: ui.View<Msg>) {
    v.stack("root", ui.Box { h: .Fill }) { mut v =>
        v.button("look", "Check for updates", .Update(.Look))
        s.toasts.draw(mut v, toast.Look.dark(), toast.Place {}) { move e => .Toast(move e) }
        s.updates.draw_notes(mut v, toast.Look.dark(), s.h) { move e => .Update(move e) }
    }
}
```

After each message, the app's loop sends `orders` to `watch`, and passes on what `watch` says as
`.Update(.Updater { event })`. For `restart`, it calls `u.relaunch(args)` and quits, or takes `.Held { why }` if that
failed.

- `Habits { installs: false }` goes with it: the toast asks before it downloads.
- Set `updates.stuck` to what `u.blocked()` says, so that looking for an update explains why there can't be one.
- For a shortcut, send `.Next`: it does what the toast offers. For the settings, `said()` and `button()` have the text
  and the button.
- `greet(ran)` says "Updated to 1.0.0" after an update. `ran` is the version that ran the last time, which the app remembers.
- `draw_notes_with` leaves the text of the notes to the app, such as for its own Markdown.

## A release

`mise run build` makes `build/release`. It needs `packslip`, `zstd`, `gh` and Xcode's tools.

```sh
build/release make --app App.app --project github.com/you/App --public-key update-key.pub --team YOURTEAM01 \
    --key-command 'op document get "App update key" --vault Private' --draft "$(git rev-parse HEAD)"
```

Give it the finished app: signed, notarized and stapled. It needs notes for the version in `CHANGELOG.md` (`## 1.2.0`).
It makes patches from the last three published versions, tries each one, signs, checks the result as an app would, and
uploads a draft. Nothing reaches an app until you publish that draft. Without `--draft`, it uploads nothing.

`--also` adds an installer or archive for people to download, such as a DMG. It doesn't take a checksum file: the signed
manifest already has the SHA-256 of each file.

Every release goes to a public log for good, with the project's name. Only `--rehearse`, for tests, stays out of it, and it
can't be uploaded.

## The key

One per app. Whoever has it can sign updates, and an app only ever accepts the key it was built with, so losing it means
no installed copy can be updated any more. In bash or zsh:

```sh
dir=$(mktemp -d)
packslip keygen --out "$dir/update-key.key"
op document create "$dir/update-key.key" --title "App update key" --vault Private
op document get "App update key" --vault Private | cmp - "$dir/update-key.key" && echo same
cp "$dir/update-key.pub" path/to/app/      # public: it belongs in the app and its repository
rm "$dir/update-key.key"                   # only after it said "same"
```

## Security

Two things have to be right: a signature by the app's own key, and Apple's code signing by the same team. Nothing
downloaded is unpacked or patched before it matches what the key signed. Signatures are checked by `ed25519-dalek`, and
hashes and downloads are left to macOS.

What it doesn't protect against:

- A server that keeps showing an old manifest can hide that there's an update. It can't make an app go back.
- Apps don't check the public log. Somebody who has both your key and your team's certificate could sign an update without
  this command, and it wouldn't be in the log.
- It doesn't ask Apple whether a certificate was revoked, so that it works offline.
- A program that already runs as the same user can have the previous version put back.

Nobody else has audited it yet.

## Working on it

```sh
mise run check          # types and style
mise run test           # the parts
mise run test:checker   # the signature checker, and that the prebuilt one matches its source (needs Rust)
mise run test:apps      # updates a dummy app for real, in temporary folders
DEVELOPER_ID=YOURTEAM01 mise run test:apps Teams   # the same, signed with a real certificate
OLD_BUILD=path/to/build mise run test:apps         # the same, from an app built with an earlier version's `mise run build`
```

- `updater/`: the package apps use. `updater_ui/`: its toast and notes. `checker/`: its signature checker, in Rust, prebuilt in `updater/lib`.
- `release/`: the release command. `dummy/` and `tests/`: the app the tests update, and the tests.

## License

MIT. The prebuilt checker contains Rust libraries by others, whose licenses are in
`updater/lib/LICENSES.txt`. An app that uses this package has to come with that text too.
