#import <AppKit/AppKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <dlfcn.h>

// Shows a small window for a moment, and quits as an app does.
void dm_window(uint32_t ms) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        app.activationPolicy = NSApplicationActivationPolicyAccessory;
        NSWindow *w = [[NSWindow alloc] initWithContentRect:NSMakeRect(40, 40, 160, 40) styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
        w.title = @"Dummy";
        [w orderFrontRegardless];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)ms * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ [app terminate:nil]; });
        [app run];
    }
}

// ---- For the test of `updater_window`: the window that's open, and its buttons

static NSWindow *update_window(void) {
    for (NSWindow *w in NSApp.windows) if (w.visible && [w.title isEqual:@"Software Update"]) return w;
    return nil;
}

// Lets AppKit work for so long, as the app's loop does.
void dm_pump(uint32_t ms) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        static bool started;
        if (!started) { started = true; app.activationPolicy = NSApplicationActivationPolicyAccessory; [app finishLaunching]; }
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:ms / 1000.0];
        NSEvent *e;
        while ((e = [app nextEventMatchingMask:NSEventMaskAny untilDate:end inMode:NSDefaultRunLoopMode dequeue:YES])) [app sendEvent:e];
    }
}

static void buttons_in(NSView *v, NSMutableArray<NSButton *> *out) {
    if (v.hidden) return;
    if ([v isKindOfClass:NSButton.class] && ((NSButton *)v).action && ((NSButton *)v).title.length) { [out addObject:(NSButton *)v]; return; }
    for (NSView *s in v.subviews) buttons_in(s, out);
}

// Presses the button with this label. 0 when there's none.
uint32_t dm_press(const uint8_t *p, size_t n) {
    @autoreleasepool {
        NSString *label = [[NSString alloc] initWithBytes:p length:n encoding:NSUTF8StringEncoding];
        NSMutableArray<NSButton *> *all = [NSMutableArray array];
        buttons_in(update_window().contentView, all);
        for (NSButton *b in all) if ([b.title isEqual:label]) { [b performClick:nil]; return 1; }
        return 0;
    }
}

// Puts it in the Dock, and 1 when it's there.
uint32_t dm_hide(void) { @autoreleasepool { NSWindow *w = update_window(); [w miniaturize:nil]; dm_pump(900); return w.miniaturized; } }

void dm_close(void) { @autoreleasepool { [update_window() performClose:nil]; } }

// What becoming the app in front does, without taking the front from what the user does.
void dm_front(void) { @autoreleasepool { [NSNotificationCenter.defaultCenter postNotificationName:NSApplicationDidBecomeActiveNotification object:NSApp]; } }

// The labels of its buttons, with "|" between them, or nothing when it isn't open.
size_t dm_buttons(uint8_t *out, size_t cap) {
    @autoreleasepool {
        NSMutableArray<NSButton *> *all = [NSMutableArray array];
        buttons_in(update_window().contentView, all);
        NSData *d = [[[all valueForKey:@"title"] componentsJoinedByString:@"|"] dataUsingEncoding:NSUTF8StringEncoding];
        size_t n = MIN(d.length, cap);
        if (n > 0) memcpy(out, d.bytes, n);
        return n;
    }
}

// This program has no icon of its own.
static void app_icon(void) {
    for (NSWindow *w in NSApp.windows) {
        NSMutableArray<NSView *> *all = [NSMutableArray arrayWithObject:w.contentView];
        while (all.count) {
            NSView *v = all.lastObject;
            [all removeLastObject];
            if ([v isKindOfClass:NSImageView.class] && v.frame.size.width == 64) ((NSImageView *)v).image = [NSWorkspace.sharedWorkspace iconForContentType:UTTypeApplicationBundle];
            [all addObjectsFromArray:v.subviews];
        }
    }
}

// A picture of it as the screen shows it. Glass is only drawn there.
uint32_t dm_shot(const uint8_t *p, size_t n, uint32_t light) {
    @autoreleasepool {
        NSWindow *w = update_window();
        if (!w) return 0;
        // The SDK has hidden it, but it still works for an app's own windows.
        CGImageRef (*take)(CGRect, uint32_t, uint32_t, uint32_t) = dlsym(RTLD_DEFAULT, "CGWindowListCreateImage");
        w.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
        // An active window, as the user has it.
        app_icon();
        NSApp.activationPolicy = NSApplicationActivationPolicyRegular;
        [NSApp activateIgnoringOtherApps:YES];
        [w makeKeyAndOrderFront:nil];
        dm_pump(500);
        CGImageRef image = take ? take(CGRectNull, 1 << 3, (uint32_t)w.windowNumber, 1 << 0) : NULL;
        if (!image) return 0;
        NSData *png = [[[NSBitmapImageRep alloc] initWithCGImage:image] representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        CGImageRelease(image);
        return [png writeToFile:[[NSString alloc] initWithBytes:p length:n encoding:NSUTF8StringEncoding] atomically:YES];
    }
}
