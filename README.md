# blood-updater

Lets a macOS app written in Blood update itself: small patches in the background, two signatures that both have to be
right, and the old version back if the new one doesn't start. `DESIGN.md` says why it works the way it does.

It's for Apple silicon and macOS 15 or later. Releases are on GitHub, or at any address.

## In an app

Add `updater/` as a dependency, then call `begin` before anything else in `main`:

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

An app with a schedule of its own can call `u.check`, `u.install` and `u.settle` instead of `watch`.

## A release

`mise run build` makes `build/release`. It needs `packslip`, `zstd`, `gh` and Xcode's tools.

```sh
build/release make --app App.app --project github.com/you/App --public-key update-key.pub --team YOURTEAM01 \
    --key-command 'op document get "App update key" --vault Private' --log --draft "$(git rev-parse HEAD)"
```

Give it the finished app: signed, notarized and stapled. It needs notes for the version in `CHANGELOG.md` (`## 1.2.0`).
It makes patches from the last three published versions, tries each one, signs, checks the result as an app would, and
uploads a draft. Nothing reaches an app until you publish that draft. Without `--draft`, it uploads nothing.

Use `--log` for a real release: the signature and the project's name go to a public log for good, so a signature you didn't
make can be noticed. `--no-log` is for tests.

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

## Working on it

```sh
mise run check          # types and style
mise run test           # the parts
mise run test:checker   # the signature checker, and that the prebuilt one matches its source (needs Rust)
mise run test:apps      # updates a dummy app for real, in temporary folders
DEVELOPER_ID=YOURTEAM01 mise run test:apps Teams   # the same, signed with a real certificate
```

- `updater/`: the package apps use. `checker/`: its signature checker, in Rust, prebuilt in `updater/lib`.
- `release/`: the release command. `dummy/` and `tests/`: the app the tests update, and the tests.
