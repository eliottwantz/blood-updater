// The parts of macOS the updater needs. Texts are UTF-8 with their size, and a text that's returned is cut to `cap`.
#pragma once
#include <stddef.h>
#include <stdint.h>

// This program: the path of its executable, and the team that signed it, or nothing when no team did.
size_t bu_self(uint8_t *out, size_t cap);
size_t bu_team(uint8_t *out, size_t cap);
// A new value at each start of the Mac.
size_t bu_boot(uint8_t *out, size_t cap);

// SHA-256, as 64 lowercase hex digits.
void bu_sha256(const uint8_t *data, size_t n, uint8_t *out, size_t cap);

// The value of a text in the Info.plist of the app at `app`.
size_t bu_info(const uint8_t *app, size_t app_n, const uint8_t *key, size_t key_n, uint8_t *out, size_t cap);
// 0 when the app's signature is valid, covers all of it, and is from `team` for `bundle_id`. An empty team accepts
// any signature, even one made for this Mac only. Otherwise a code of macOS, with what it means in `why`.
int32_t bu_check_app(const uint8_t *app, size_t app_n, const uint8_t *bundle_id, size_t id_n, const uint8_t *team, size_t team_n, uint8_t *why, size_t cap);
uint32_t bu_macos_at_least(uint32_t major, uint32_t minor, uint32_t patch);
// Tells macOS that the app at this path changed, such as the links and files it opens.
void bu_register(const uint8_t *app, size_t app_n);

uint32_t bu_uid(void);
// Whether this user can change what's at `path`.
uint32_t bu_can_write(const uint8_t *path, size_t n);
// Whether `path` is a folder, not a link to one, that this user owns and nobody else can change.
uint32_t bu_is_ours(const uint8_t *path, size_t n);
// Whether the volume can exchange two folders in one step.
uint32_t bu_can_exchange(const uint8_t *path, size_t n);
uint64_t bu_free_space(const uint8_t *path, size_t n);
int32_t bu_set_mode(const uint8_t *path, size_t n, uint32_t mode);
// Copies a file or folder with everything about it. Instant on the same volume.
int32_t bu_copy(const uint8_t *from, size_t from_n, const uint8_t *to, size_t to_n);
// Takes the lock of a file until this program ends or lets go of it: a number for that, or 0 when another one has it,
// or -1.
int32_t bu_hold(const uint8_t *path, size_t n);
void bu_let_go(int32_t held);

// The programs that run from inside the folder `dir`, except this one and those started with `skip` as their first
// argument. Returns how many there are, even past `cap`.
size_t bu_programs(const uint8_t *dir, size_t n, const uint8_t *skip, size_t skip_n, int32_t *out, size_t cap);
// Waits for one of these programs to end, for `ms` at most.
void bu_wait_end(const int32_t *pids, size_t n, uint32_t ms);
// Starts a program that goes on when this one ends, with two arguments. Returns 0, or a code of macOS.
int32_t bu_spawn(const uint8_t *exe, size_t exe_n, const uint8_t *a, size_t a_n, const uint8_t *b, size_t b_n);

// Creates the empty file `path` once a window of this app shows, or it quits normally.
void bu_prove(const uint8_t *path, size_t n);
// Does it now.
void bu_proved(void);

// Starts a download, which is refused past `max` bytes.
uint64_t bu_fetch(const uint8_t *url, size_t url_n, uint64_t max);
// Waits for `ms` at most. 0 while it goes on, 1 when it's all there, 2 when it failed.
uint32_t bu_fetch_wait(uint64_t fetch, uint32_t ms);
uint64_t bu_fetch_got(uint64_t fetch);
// The HTTP status, or 0 when no answer came.
uint32_t bu_fetch_status(uint64_t fetch);
size_t bu_fetch_why(uint64_t fetch, uint8_t *out, size_t cap);
void bu_fetch_read(uint64_t fetch, uint8_t *out, size_t cap);
// Stops it if it goes on, and forgets it.
void bu_fetch_end(uint64_t fetch);
