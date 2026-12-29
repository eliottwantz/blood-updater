#include <CommonCrypto/CommonDigest.h>
#import <CoreServices/CoreServices.h>
#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <copyfile.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <mach-o/dyld.h>
#include <spawn.h>
#include <stdatomic.h>
#include <sys/attr.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include "bu_mac.h"

static NSString *text_of(const uint8_t *p, size_t n) {
    return n == 0 ? @"" : ([[NSString alloc] initWithBytes:p length:n encoding:NSUTF8StringEncoding] ?: @"");
}

static size_t give(NSString *s, uint8_t *out, size_t cap) {
    NSData *d = [s dataUsingEncoding:NSUTF8StringEncoding];
    size_t n = MIN(d.length, cap);
    if (n > 0) memcpy(out, d.bytes, n);
    return n;
}

// A C path, or an empty one for a path that can't be one.
typedef struct { char at[PATH_MAX]; } Path;
static Path path_of(const uint8_t *p, size_t n) {
    Path r = {{0}};
    if (n < sizeof r.at && !(n > 0 && memchr(p, 0, n))) memcpy(r.at, p, n);
    return r;
}

// ---- This program and this Mac

size_t bu_self(uint8_t *out, size_t cap) {
    @autoreleasepool {
        // The kernel's answer: unlike the one of dyld, it follows a folder that was renamed, and has no links in it.
        char at[PROC_PIDPATHINFO_MAXSIZE];
        int n = proc_pidpath(getpid(), at, sizeof at);
        if (n <= 0 || (size_t)n > cap) return 0;
        memcpy(out, at, (size_t)n);
        return (size_t)n;
    }
}

size_t bu_team(uint8_t *out, size_t cap) {
    @autoreleasepool {
        SecCodeRef me = NULL;
        SecStaticCodeRef code = NULL;
        CFDictionaryRef info = NULL;
        size_t n = 0;
        if (SecCodeCopySelf(kSecCSDefaultFlags, &me) == errSecSuccess && SecCodeCopyStaticCode(me, kSecCSDefaultFlags, &code) == errSecSuccess &&
            SecCodeCopySigningInformation(code, kSecCSSigningInformation, &info) == errSecSuccess) {
            NSString *team = ((__bridge NSDictionary *)info)[(__bridge NSString *)kSecCodeInfoTeamIdentifier];
            n = give(team, out, cap);
        }
        if (info) CFRelease(info);
        if (code) CFRelease(code);
        if (me) CFRelease(me);
        return n;
    }
}

size_t bu_boot(uint8_t *out, size_t cap) {
    char id[64] = {0};
    size_t n = sizeof id;
    if (sysctlbyname("kern.bootsessionuuid", id, &n, NULL, 0) != 0) return 0;
    n = strnlen(id, sizeof id);
    if (n > cap) return 0;
    memcpy(out, id, n);
    return n;
}

uint32_t bu_macos_at_least(uint32_t major, uint32_t minor, uint32_t patch) {
    return [NSProcessInfo.processInfo isOperatingSystemAtLeastVersion:(NSOperatingSystemVersion){major, minor, patch}];
}

void bu_sha256(const uint8_t *data, size_t n, uint8_t *out, size_t cap) {
    if (cap < 2 * CC_SHA256_DIGEST_LENGTH) return;
    CC_SHA256_CTX c;
    uint8_t sum[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Init(&c);
    // It takes 32-bit sizes.
    for (size_t at = 0; at < n;) {
        size_t part = MIN(n - at, (size_t)1 << 30);
        CC_SHA256_Update(&c, data + at, (CC_LONG)part);
        at += part;
    }
    CC_SHA256_Final(sum, &c);
    for (size_t i = 0; i < sizeof sum; i++) {
        out[2 * i] = (uint8_t)"0123456789abcdef"[sum[i] >> 4];
        out[2 * i + 1] = (uint8_t)"0123456789abcdef"[sum[i] & 15];
    }
}

// ---- Apps

size_t bu_info(const uint8_t *app, size_t app_n, const uint8_t *key, size_t key_n, uint8_t *out, size_t cap) {
    @autoreleasepool {
        // Not NSBundle, which remembers what it read before the app was replaced.
        NSString *at = [text_of(app, app_n) stringByAppendingPathComponent:@"Contents/Info.plist"];
        NSData *d = [NSData dataWithContentsOfFile:at];
        id all = d ? [NSPropertyListSerialization propertyListWithData:d options:0 format:nil error:nil] : nil;
        id value = [all isKindOfClass:NSDictionary.class] ? all[text_of(key, key_n)] : nil;
        return [value isKindOfClass:NSString.class] ? give(value, out, cap) : 0;
    }
}

int32_t bu_check_app(const uint8_t *app, size_t app_n, const uint8_t *bundle_id, size_t id_n, const uint8_t *team, size_t team_n, uint8_t *why, size_t cap) {
    @autoreleasepool {
        if (cap > 0) memset(why, 0, cap);
        NSString *ident = text_of(bundle_id, id_n), *by = text_of(team, team_n);
        // They're written into a requirement, so they can't have anything else in them.
        NSCharacterSet *odd = [NSCharacterSet characterSetWithCharactersInString:@"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-"].invertedSet;
        if (ident.length == 0 || [ident rangeOfCharacterFromSet:odd].length > 0 || [by rangeOfCharacterFromSet:odd].length > 0) {
            give(@"the bundle id or the team isn't valid", why, cap);
            return errSecParam;
        }
        NSString *want = [NSString stringWithFormat:@"identifier \"%@\"", ident];
        if (by.length > 0) {
            // Apple's own words for "signed with the Developer ID of this team".
            want = [want stringByAppendingFormat:@" and anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
                @" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate leaf[subject.OU] = \"%@\"", by];
        }
        SecStaticCodeRef code = NULL;
        SecRequirementRef must = NULL;
        CFErrorRef error = NULL;
        NSURL *url = [NSURL fileURLWithPath:text_of(app, app_n) isDirectory:YES];
        OSStatus r = SecRequirementCreateWithString((__bridge CFStringRef)want, kSecCSDefaultFlags, &must);
        if (r == errSecSuccess) r = SecStaticCodeCreateWithPath((__bridge CFURLRef)url, kSecCSDefaultFlags, &code);
        if (r == errSecSuccess) {
            SecCSFlags all = kSecCSCheckAllArchitectures | kSecCSCheckNestedCode | kSecCSStrictValidate | kSecCSRestrictSymlinks | kSecCSNoNetworkAccess;
            r = SecStaticCodeCheckValidityWithErrors(code, all, must, &error);
        }
        if (r != errSecSuccess) {
            NSString *say = CFBridgingRelease(SecCopyErrorMessageString(r, NULL));
            NSDictionary *more = error ? CFBridgingRelease(CFErrorCopyUserInfo(error)) : nil;
            id at = more[(__bridge NSString *)kSecCFErrorPath] ?: more[(__bridge NSString *)kSecCFErrorResourceAltered] ?: more[(__bridge NSString *)kSecCFErrorResourceAdded];
            give(at ? [NSString stringWithFormat:@"%@ (%@)", say, at] : say, why, cap);
        }
        if (error) CFRelease(error);
        if (must) CFRelease(must);
        if (code) CFRelease(code);
        return r;
    }
}

void bu_register(const uint8_t *app, size_t app_n) {
    @autoreleasepool {
        LSRegisterURL((__bridge CFURLRef)[NSURL fileURLWithPath:text_of(app, app_n) isDirectory:YES], true);
    }
}

// ---- Files

uint32_t bu_uid(void) { return geteuid(); }

uint32_t bu_can_write(const uint8_t *path, size_t n) {
    Path p = path_of(path, n);
    return p.at[0] && access(p.at, W_OK) == 0;
}

uint32_t bu_is_ours(const uint8_t *path, size_t n) {
    Path p = path_of(path, n);
    struct stat s;
    return p.at[0] && lstat(p.at, &s) == 0 && S_ISDIR(s.st_mode) && s.st_uid == geteuid() && !(s.st_mode & (S_IWGRP | S_IWOTH));
}

uint32_t bu_can_exchange(const uint8_t *path, size_t n) {
    Path p = path_of(path, n);
    struct statfs fs;
    if (!p.at[0] || statfs(p.at, &fs) != 0 || !(fs.f_flags & MNT_LOCAL)) return 0;
    struct attrlist ask = {.bitmapcount = ATTR_BIT_MAP_COUNT, .volattr = ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES};
    struct { uint32_t size; vol_capabilities_attr_t can; } __attribute__((aligned(4), packed)) got = {0};
    if (getattrlist(fs.f_mntonname, &ask, &got, sizeof got, 0) != 0) return 0;
    uint32_t i = VOL_CAPABILITIES_INTERFACES;
    return (got.can.valid[i] & got.can.capabilities[i] & VOL_CAP_INT_RENAME_SWAP) != 0;
}

uint64_t bu_free_space(const uint8_t *path, size_t n) {
    Path p = path_of(path, n);
    struct statfs fs;
    if (!p.at[0] || statfs(p.at, &fs) != 0) return 0;
    @autoreleasepool {
        // Counts what macOS can clear by itself, such as caches, where it knows it.
        NSNumber *more = nil;
        [[NSURL fileURLWithPath:@(p.at)] getResourceValue:&more forKey:NSURLVolumeAvailableCapacityForImportantUsageKey error:nil];
        return MAX((uint64_t)fs.f_bavail * fs.f_bsize, more.unsignedLongLongValue);
    }
}

int32_t bu_set_mode(const uint8_t *path, size_t n, uint32_t mode) {
    Path p = path_of(path, n);
    return p.at[0] && fchmodat(AT_FDCWD, p.at, (mode_t)mode, AT_SYMLINK_NOFOLLOW) == 0 ? 0 : -1;
}

int32_t bu_copy(const uint8_t *from, size_t from_n, const uint8_t *to, size_t to_n) {
    Path a = path_of(from, from_n), b = path_of(to, to_n);
    if (!a.at[0] || !b.at[0]) return ENOENT;
    return copyfile(a.at, b.at, NULL, COPYFILE_ALL | COPYFILE_RECURSIVE | COPYFILE_CLONE | COPYFILE_NOFOLLOW) == 0 ? 0 : errno;
}

int32_t bu_hold(const uint8_t *path, size_t n) {
    Path p = path_of(path, n);
    int fd = p.at[0] ? open(p.at, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0644) : -1;
    if (fd < 0) return -1;
    if (flock(fd, LOCK_EX | LOCK_NB) == 0) return fd;
    int e = errno;
    close(fd);
    return e == EWOULDBLOCK ? 0 : -1;
}

void bu_let_go(int32_t held) { if (held > 0) close(held); }

// ---- Programs

// Whether `text` is the first argument of a program, after its name. Unknown for another user's, so no.
static bool starts_with_argument(pid_t pid, const uint8_t *text, size_t n) {
    int ask[] = {CTL_KERN, KERN_PROCARGS2, pid};
    size_t size = 0;
    if (n == 0 || sysctl(ask, 3, NULL, &size, NULL, 0) != 0 || size < sizeof(int)) return false;
    char *all = calloc(size + 1, 1);
    if (!all) return false;
    bool same = false;
    if (sysctl(ask, 3, all, &size, NULL, 0) == 0 && size > sizeof(int)) {
        // How many arguments there are, the program's path, some zeros, its name, and the first argument.
        const char *at = all + sizeof(int), *end = all + size;
        at += strlen(at);
        while (at < end && !*at) at++;
        at += strlen(at) + 1;
        same = at < end && strlen(at) == n && memcmp(at, text, n) == 0;
    }
    free(all);
    return same;
}

size_t bu_programs(const uint8_t *dir, size_t n, const uint8_t *skip, size_t skip_n, int32_t *out, size_t cap) {
    Path p = path_of(dir, n);
    if (!p.at[0]) return 0;
    int room = proc_listallpids(NULL, 0) + 256;
    pid_t *all = calloc((size_t)room, sizeof *all);
    if (!all) return 0;
    int count = proc_listallpids(all, room * (int)sizeof *all);
    size_t found = 0;
    for (int i = 0; i < count; i++) {
        char at[PROC_PIDPATHINFO_MAXSIZE];
        if (all[i] == getpid() || proc_pidpath(all[i], at, sizeof at) <= 0) continue;
        if (strncmp(at, p.at, n) != 0 || at[n] != '/') continue;
        if (starts_with_argument(all[i], skip, skip_n)) continue;
        if (found < cap) out[found] = all[i];
        found++;
    }
    free(all);
    return found;
}

void bu_wait_end(const int32_t *pids, size_t n, uint32_t ms) {
    int q = kqueue();
    size_t watched = 0;
    for (size_t i = 0; q >= 0 && i < n; i++) {
        struct kevent e;
        EV_SET(&e, pids[i], EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
        // One that ended just now can't be watched any more.
        if (kevent(q, &e, 1, NULL, 0, NULL) != 0) { close(q); if (errno != ESRCH) usleep(200000); return; }
        watched++;
    }
    if (watched == 0) { usleep(200000); } else {
        struct kevent e;
        struct timespec t = {ms / 1000, (long)(ms % 1000) * 1000000};
        kevent(q, NULL, 0, &e, 1, &t);
    }
    if (q >= 0) close(q);
}

extern char **environ;

int32_t bu_spawn(const uint8_t *exe, size_t exe_n, const uint8_t *a, size_t a_n, const uint8_t *b, size_t b_n) {
    Path at = path_of(exe, exe_n), x = path_of(a, a_n), y = path_of(b, b_n);
    if (!at.at[0]) return ENOENT;
    posix_spawnattr_t how;
    posix_spawn_file_actions_t files;
    posix_spawnattr_init(&how);
    posix_spawn_file_actions_init(&files);
    // In a session of its own, and without this program's files: an inherited lock would stay taken.
    sigset_t none, all;
    sigemptyset(&none);
    sigfillset(&all);
    posix_spawnattr_setsigmask(&how, &none);
    posix_spawnattr_setsigdefault(&how, &all);
    posix_spawnattr_setflags(&how, POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF);
    posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0);
    posix_spawn_file_actions_addopen(&files, 1, "/dev/null", O_WRONLY, 0);
    posix_spawn_file_actions_addopen(&files, 2, "/dev/null", O_WRONLY, 0);
    // The app's folder may be on a disk the user wants to eject.
    posix_spawn_file_actions_addchdir_np(&files, "/");
    char *argv[] = {at.at, x.at, y.at, NULL};
    pid_t pid = 0;
    int r = posix_spawn(&pid, at.at, &files, &how, argv, environ);
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&how);
    return r;
}

// ---- The first start of a new version

static Path g_proof;
static _Atomic bool g_waits = false;

void bu_proved(void) {
    if (!atomic_exchange(&g_waits, false)) return;
    int fd = open(g_proof.at, O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0644);
    if (fd >= 0) close(fd);
}

void bu_prove(const uint8_t *path, size_t n) {
    g_proof = path_of(path, n);
    if (!g_proof.at[0]) return;
    atomic_store(&g_waits, true);
    // AppKit's names, written out so that an app without it can use this too.
    NSNotificationCenter *c = NSNotificationCenter.defaultCenter;
    for (NSString *name in @[@"NSWindowDidChangeOcclusionStateNotification", @"NSWindowDidBecomeKeyNotification", @"NSWindowDidBecomeMainNotification"]) {
        [c addObserverForName:name object:nil queue:nil usingBlock:^(NSNotification *note) {
            if ([[note.object valueForKey:@"visible"] boolValue]) bu_proved();
        }];
    }
    [c addObserverForName:@"NSApplicationWillTerminateNotification" object:nil queue:nil usingBlock:^(NSNotification *note) { bu_proved(); }];
}

// ---- Downloads

@interface BuFetch : NSObject <NSURLSessionDataDelegate>
@property NSURLSession *session;
@property NSMutableData *body;
@property (atomic, copy) NSString *why;
@property dispatch_semaphore_t end;
@end

@implementation BuFetch {
    @public
    uint64_t max;
    BOOL local;
    _Atomic uint64_t got;
    _Atomic uint32_t status, state;
}

- (void)refuse:(NSString *)why task:(NSURLSessionTask *)task {
    if (!self.why) self.why = why;
    [task cancel];
}

// Signatures decide what's trusted, not the server. This keeps others from seeing or slowing down what's fetched.
static BOOL allowed(NSURL *u, BOOL local) {
    NSString *scheme = u.scheme.lowercaseString;
    return [scheme isEqualToString:@"https"] || (local && [scheme isEqualToString:@"http"] && [u.host isEqualToString:@"127.0.0.1"]);
}

- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)task willPerformHTTPRedirection:(NSHTTPURLResponse *)r newRequest:(NSURLRequest *)next completionHandler:(void (^)(NSURLRequest *))go {
    go(allowed(next.URL, local) ? next : nil);
}

- (void)URLSession:(NSURLSession *)s dataTask:(NSURLSessionDataTask *)task didReceiveResponse:(NSURLResponse *)r completionHandler:(void (^)(NSURLSessionResponseDisposition))go {
    uint32_t code = [r isKindOfClass:NSHTTPURLResponse.class] ? (uint32_t)((NSHTTPURLResponse *)r).statusCode : 0;
    atomic_store(&status, code);
    if (code != 200) [self refuse:[NSString stringWithFormat:@"the server answered %u", code] task:task];
    else if (r.expectedContentLength > 0 && (uint64_t)r.expectedContentLength > max) [self refuse:@"it's larger than it should be" task:task];
    go(self.why ? NSURLSessionResponseCancel : NSURLSessionResponseAllow);
}

- (void)URLSession:(NSURLSession *)s dataTask:(NSURLSessionDataTask *)task didReceiveData:(NSData *)d {
    if (self.why) return;
    if (d.length > max - atomic_load(&got)) { [self refuse:@"it's larger than it should be" task:task]; return; }
    [self.body appendData:d];
    atomic_fetch_add(&got, d.length);
}

- (void)URLSession:(NSURLSession *)s task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)e {
    if (e && !self.why) self.why = e.localizedDescription;
    atomic_store(&state, self.why ? 2 : 1);
    [s finishTasksAndInvalidate];
    dispatch_semaphore_signal(self.end);
}
@end

uint64_t bu_fetch(const uint8_t *url, size_t url_n, uint64_t max) {
    @autoreleasepool {
        BuFetch *f = [BuFetch new];
        f->max = max;
        f.end = dispatch_semaphore_create(0);
        f.body = [NSMutableData new];
        NSURL *to = [NSURL URLWithString:text_of(url, url_n)];
        f->local = [to.scheme.lowercaseString isEqualToString:@"http"];
        if (!to || !allowed(to, f->local)) f.why = @"it isn't an https address";
        if (f.why) {
            atomic_store(&f->state, 2);
            dispatch_semaphore_signal(f.end);
        } else {
            // Ephemeral: no cookies, passwords or answers reach the disk.
            NSURLSessionConfiguration *c = NSURLSessionConfiguration.ephemeralSessionConfiguration;
            c.URLCache = nil;
            c.HTTPCookieStorage = nil;
            c.URLCredentialStorage = nil;
            // Of silence, not in all: a slow connection may still get there.
            c.timeoutIntervalForRequest = 30;
            c.requestCachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
            c.HTTPAdditionalHeaders = @{@"User-Agent": @"blood-updater", @"Accept-Encoding": @"identity"};
            f.session = [NSURLSession sessionWithConfiguration:c delegate:f delegateQueue:nil];
            [[f.session dataTaskWithURL:to] resume];
        }
        return (uint64_t)CFBridgingRetain(f);
    }
}

static BuFetch *fetch_of(uint64_t f) { return (__bridge BuFetch *)(void *)f; }

uint32_t bu_fetch_wait(uint64_t fetch, uint32_t ms) {
    BuFetch *f = fetch_of(fetch);
    if (atomic_load(&f->state) == 0) dispatch_semaphore_wait(f.end, dispatch_time(DISPATCH_TIME_NOW, (int64_t)ms * NSEC_PER_MSEC));
    return atomic_load(&f->state);
}

uint64_t bu_fetch_got(uint64_t fetch) { return atomic_load(&fetch_of(fetch)->got); }
uint32_t bu_fetch_status(uint64_t fetch) { return atomic_load(&fetch_of(fetch)->status); }
size_t bu_fetch_why(uint64_t fetch, uint8_t *out, size_t cap) {
    @autoreleasepool { return give(fetch_of(fetch).why, out, cap); }
}

void bu_fetch_read(uint64_t fetch, uint8_t *out, size_t cap) {
    NSData *d = fetch_of(fetch).body;
    if (d.length > 0) memcpy(out, d.bytes, MIN(cap, d.length));
}

void bu_fetch_end(uint64_t fetch) {
    @autoreleasepool {
        BuFetch *f = fetch_of(fetch);
        if (atomic_load(&f->state) == 0) [f.session invalidateAndCancel];
        CFRelease((void *)fetch);
    }
}
