#import <AppKit/AppKit.h>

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
