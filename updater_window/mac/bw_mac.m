// The window: an offer with the notes of the new version, or a small one that says how far it is. Blood decides what it
// shows and what a button means; this only draws it, and passes on the number of what was pressed. All on the main thread.
#import <AppKit/AppKit.h>
#include <fcntl.h>
#include <unistd.h>

// As in `Updates.answers`.
enum { CLOSE = 3, AUTO_ON = 4, AUTO_OFF = 5 };

static int g_pipe[2] = {-1, -1};

static void answer(uint8_t what) {
    if (g_pipe[1] >= 0) { ssize_t n = write(g_pipe[1], &what, 1); (void)n; }
}

int32_t bw_wake(void) {
    if (g_pipe[0] >= 0) return g_pipe[0];
    if (pipe(g_pipe) != 0) { g_pipe[0] = g_pipe[1] = -1; return -1; }
    for (int i = 0; i < 2; i++) { fcntl(g_pipe[i], F_SETFL, O_NONBLOCK); fcntl(g_pipe[i], F_SETFD, FD_CLOEXEC); }
    return g_pipe[0];
}

int32_t bw_answer(void) {
    uint8_t what = 0;
    return g_pipe[0] >= 0 && read(g_pipe[0], &what, 1) == 1 ? what : 0;
}

@interface BWWindow : NSObject <NSWindowDelegate>
@end

@implementation BWWindow {
    NSWindow *_window;
    NSString *_kind;
    NSTextField *_title, *_text;
    NSProgressIndicator *_bar;
    NSTextView *_notes;
    NSButton *_auto;
    NSStackView *_left, *_right;
    NSArray *_buttons, *_shownNotes;
    NSInteger _looks;
    bool _waits;
}

- (instancetype)init {
    self = [super init];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(cameToFront:) name:NSApplicationDidBecomeActiveNotification object:nil];
    return self;
}

// What nobody asked for doesn't come up over another app.
- (void)cameToFront:(NSNotification *)n { if (_waits) { _waits = false; [_window makeKeyAndOrderFront:nil]; } }

- (BOOL)windowShouldClose:(NSWindow *)w { answer(CLOSE); return NO; }
- (void)press:(NSButton *)b { answer((uint8_t)b.tag); }
- (void)pressAuto:(NSButton *)b { answer(b.state == NSControlStateValueOn ? AUTO_ON : AUTO_OFF); }

static NSTextField *label(NSFont *font, bool wraps) {
    NSTextField *t = wraps ? [NSTextField wrappingLabelWithString:@""] : [NSTextField labelWithString:@""];
    t.font = font;
    t.selectable = NO;
    [t setContentCompressionResistancePriority:NSLayoutPriorityDefaultLow forOrientation:NSLayoutConstraintOrientationHorizontal];
    [t setContentHuggingPriority:NSLayoutPriorityDefaultLow forOrientation:NSLayoutConstraintOrientationHorizontal];
    return t;
}

static NSStackView *stack(NSUserInterfaceLayoutOrientation way, CGFloat gap, NSArray<NSView *> *views) {
    NSStackView *s = [NSStackView stackViewWithViews:views];
    s.orientation = way;
    s.spacing = gap;
    s.alignment = way == NSUserInterfaceLayoutOrientationVertical ? NSLayoutAttributeLeading : NSLayoutAttributeCenterY;
    s.translatesAutoresizingMaskIntoConstraints = NO;
    return s;
}

- (NSButton *)button:(NSDictionary *)d {
    NSButton *b = [NSButton buttonWithTitle:d[@"label"] target:self action:@selector(press:)];
    b.tag = [d[@"answer"] integerValue];
    bool strong = [d[@"strong"] boolValue];
    if (![d[@"keys"] boolValue]) b.bezelColor = strong ? NSColor.controlAccentColor : nil;
    else if (strong) b.keyEquivalent = @"\r";
    else if (b.tag == CLOSE) b.keyEquivalent = @"\033";
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
    if (@available(macOS 26, *)) {
        b.bezelStyle = NSBezelStyleGlass;
        b.controlSize = NSControlSizeLarge;
        if (strong) b.tintProminence = NSTintProminencePrimary;
    }
#endif
    [b setContentCompressionResistancePriority:NSLayoutPriorityRequired forOrientation:NSLayoutConstraintOrientationHorizontal];
    return b;
}

// The window without anything in it yet, where the last one was.
- (void)make:(NSString *)kind {
    bool offer = [kind isEqual:@"offer"];
    NSRect last = _window ? _window.frame : NSZeroRect;
    bool was = _window.visible;
    [_window orderOut:nil];
    _kind = kind;
    _buttons = _shownNotes = nil;
    _bar = nil; _notes = nil; _auto = nil;

    NSWindowStyleMask mask = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskFullSizeContentView | (offer ? NSWindowStyleMaskResizable : 0);
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, offer ? 580 : 440, offer ? 410 : 150) styleMask:mask backing:NSBackingStoreBuffered defer:NO];
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
    // For VoiceOver and the Window menu.
    _window.title = @"Software Update";
    _window.titleVisibility = NSWindowTitleHidden;
    _window.titlebarAppearsTransparent = YES;
    _window.movableByWindowBackground = YES;
    _window.collectionBehavior = NSWindowCollectionBehaviorFullScreenAuxiliary;

    NSImageView *icon = [NSImageView imageViewWithImage:NSApp.applicationIconImage ?: [NSImage imageNamed:NSImageNameApplicationIcon]];
    icon.imageScaling = NSImageScaleProportionallyUpOrDown;
    icon.accessibilityElement = NO;
    _title = label([NSFont boldSystemFontOfSize:NSFont.systemFontSize], false);
    _text = label([NSFont monospacedDigitSystemFontOfSize:NSFont.systemFontSize weight:NSFontWeightRegular], true);
    NSStackView *words = stack(NSUserInterfaceLayoutOrientationVertical, 6, @[_title, _text]);
    NSStackView *top = stack(NSUserInterfaceLayoutOrientationHorizontal, 12, @[icon, words]);
    _left = stack(NSUserInterfaceLayoutOrientationHorizontal, 10, @[]);
    _right = stack(NSUserInterfaceLayoutOrientationHorizontal, 10, @[]);
    NSView *gap = [NSView new];
    [gap setContentHuggingPriority:1 forOrientation:NSLayoutConstraintOrientationHorizontal];
    NSStackView *row = stack(NSUserInterfaceLayoutOrientationHorizontal, 10, @[_left, gap, _right]);
    NSMutableArray<NSView *> *all = [NSMutableArray arrayWithObject:top];

    if (offer) {
        NSScrollView *scroll = [NSTextView scrollableTextView];
        _notes = scroll.documentView;
        _notes.editable = NO;
        _notes.textContainerInset = NSMakeSize(8, 10);
        _notes.accessibilityLabel = @"What's new";
        NSBox *page = [NSBox new];
        page.boxType = NSBoxCustom;
        page.cornerRadius = 10;
        page.borderColor = NSColor.separatorColor;
        page.fillColor = NSColor.textBackgroundColor;
        page.contentViewMargins = NSZeroSize;
        page.contentView = scroll;
        scroll.wantsLayer = YES;
        scroll.layer.cornerRadius = 9;
        scroll.layer.masksToBounds = YES;
        [page.heightAnchor constraintGreaterThanOrEqualToConstant:90].active = YES;
        _auto = [NSButton checkboxWithTitle:@"Automatically download updates in the future" target:self action:@selector(pressAuto:)];
        [all addObjectsFromArray:@[page, _auto]];
    } else {
        _bar = [NSProgressIndicator new];
        _bar.style = NSProgressIndicatorStyleBar;
        [words insertArrangedSubview:_bar atIndex:1];
        [_bar.widthAnchor constraintEqualToAnchor:words.widthAnchor].active = YES;
        NSView *fill = [NSView new];
        [fill setContentHuggingPriority:1 forOrientation:NSLayoutConstraintOrientationVertical];
        [all addObject:fill];
    }
    [all addObject:row];

    NSStackView *page = stack(NSUserInterfaceLayoutOrientationVertical, 14, all);
    NSView *content = _window.contentView;
    [content addSubview:page];
    NSMutableArray *rules = [NSMutableArray arrayWithArray:@[
        [icon.widthAnchor constraintEqualToConstant:64], [icon.heightAnchor constraintEqualToConstant:64],
        [page.topAnchor constraintEqualToAnchor:content.topAnchor constant:36], [page.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-20],
        [page.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:20], [page.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-20],
    ]];
    for (NSView *v in all) if (v != _auto) [rules addObject:[v.widthAnchor constraintEqualToAnchor:page.widthAnchor]];
    [rules addObject:[words.widthAnchor constraintEqualToAnchor:top.widthAnchor constant:-76]];
    [NSLayoutConstraint activateConstraints:rules];
    _window.contentMinSize = NSMakeSize(offer ? 500 : 440, offer ? 320 : 150);

    if (was) [_window setFrameOrigin:NSMakePoint(NSMidX(last) - NSWidth(_window.frame) / 2, NSMidY(last) - NSHeight(_window.frame) / 2)];
    else [_window center];
}

// One line of Markdown: headings, lists, and what's inside a line.
static NSAttributedString *line_of(NSString *s) {
    NSFont *font = [NSFont systemFontOfSize:NSFont.systemFontSize];
    NSMutableParagraphStyle *p = [NSMutableParagraphStyle new];
    p.paragraphSpacing = 3;
    NSString *t = [s stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
    NSUInteger marks = 0;
    while (marks < t.length && [t characterAtIndex:marks] == '#') marks++;
    NSString *lead = @"";
    if (marks > 0 && marks < t.length && [t characterAtIndex:marks] == ' ') {
        t = [t substringFromIndex:marks + 1];
        font = [NSFont boldSystemFontOfSize:NSFont.systemFontSize];
        p.paragraphSpacingBefore = 4;
    } else if ([t hasPrefix:@"- "] || [t hasPrefix:@"* "]) {
        // A list in a list is further in.
        CGFloat in_ = [s hasPrefix:@"  "] || [s hasPrefix:@"\t"] ? 16 : 0;
        t = [t substringFromIndex:2];
        lead = @"•\t";
        p.firstLineHeadIndent = in_;
        p.headIndent = in_ + 14;
        p.tabStops = @[[[NSTextTab alloc] initWithTextAlignment:NSTextAlignmentLeft location:in_ + 14 options:@{}]];
    }
    NSAttributedStringMarkdownParsingOptions *o = [NSAttributedStringMarkdownParsingOptions new];
    o.interpretedSyntax = NSAttributedStringMarkdownInterpretedSyntaxInlineOnlyPreservingWhitespace;
    NSMutableAttributedString *out = [[NSMutableAttributedString alloc] initWithString:lead];
    [out appendAttributedString:[[NSAttributedString alloc] initWithMarkdownString:t options:o baseURL:nil error:nil] ?: [[NSAttributedString alloc] initWithString:t]];
    NSRange whole = NSMakeRange(0, out.length);
    [out addAttributes:@{NSFontAttributeName: font, NSForegroundColorAttributeName: NSColor.textColor, NSParagraphStyleAttributeName: p} range:whole];
    [out enumerateAttribute:NSInlinePresentationIntentAttributeName inRange:whole options:0 usingBlock:^(NSNumber *n, NSRange r, BOOL *) {
        NSUInteger how = n.unsignedIntegerValue;
        NSFont *f = font;
        if (how & NSInlinePresentationIntentCode) f = [NSFont monospacedSystemFontOfSize:NSFont.systemFontSize - 1 weight:NSFontWeightRegular];
        if (how & NSInlinePresentationIntentStronglyEmphasized) f = [NSFontManager.sharedFontManager convertFont:f toHaveTrait:NSBoldFontMask];
        if (how & NSInlinePresentationIntentEmphasized) f = [NSFontManager.sharedFontManager convertFont:f toHaveTrait:NSItalicFontMask];
        if (f != font) [out addAttribute:NSFontAttributeName value:f range:r];
    }];
    return out;
}

- (void)fillNotes:(NSArray<NSDictionary *> *)notes {
    if ([notes isEqual:_shownNotes]) return;
    _shownNotes = notes;
    NSMutableAttributedString *all = [NSMutableAttributedString new];
    NSAttributedString *end = [[NSAttributedString alloc] initWithString:@"\n"];
    for (NSDictionary *n in notes) {
        NSMutableParagraphStyle *p = [NSMutableParagraphStyle new];
        p.paragraphSpacing = 5;
        p.paragraphSpacingBefore = all.length ? 14 : 0;
        [all appendAttributedString:[[NSAttributedString alloc] initWithString:[NSString stringWithFormat:@"What's new in %@\n", n[@"version"]]
            attributes:@{NSFontAttributeName: [NSFont boldSystemFontOfSize:NSFont.systemFontSize + 1], NSForegroundColorAttributeName: NSColor.textColor, NSParagraphStyleAttributeName: p}]];
        for (NSString *s in [n[@"text"] componentsSeparatedByString:@"\n"]) {
            if (s.length == 0) continue;
            [all appendAttributedString:line_of(s)];
            [all appendAttributedString:end];
        }
    }
    if (!all.length) [all appendAttributedString:line_of(@"This version has no notes.")];
    [_notes.textStorage setAttributedString:all];
    [_notes scrollToBeginningOfDocument:nil];
}

- (void)show:(NSDictionary *)d {
    NSString *kind = d[@"kind"];
    if (!kind.length) { _waits = false; [_window orderOut:nil]; _window = nil; _kind = nil; return; }
    bool fresh = ![kind isEqual:_kind];
    bool open = _window.visible || _window.miniaturized;
    // The user asked again: it may be in the Dock, or behind another window.
    bool again = _looks != [d[@"looks"] integerValue];
    _looks = [d[@"looks"] integerValue];
    if (fresh) [self make:kind];
    NSString *look = d[@"look"];
    _window.appearance = look.length ? [NSAppearance appearanceNamed:[look isEqual:@"light"] ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua] : nil;
    bool news = ![_title.stringValue isEqual:d[@"title"]];
    _title.stringValue = d[@"title"];
    _text.stringValue = d[@"text"];
    _text.hidden = _text.stringValue.length == 0;
    if (_notes) [self fillNotes:d[@"notes"]];
    if (_auto) {
        NSInteger on = [d[@"auto"] integerValue];
        _auto.hidden = on < 0;
        _auto.state = on > 0 ? NSControlStateValueOn : NSControlStateValueOff;
    }
    if (_bar) {
        double part = [d[@"part"] doubleValue];
        _bar.hidden = part < -1.5;
        _bar.indeterminate = part < 0;
        _bar.maxValue = 1;
        if (part >= 0) _bar.doubleValue = part;
        if (part < 0 && !_bar.hidden) [_bar startAnimation:nil]; else [_bar stopAnimation:nil];
    }
    // A button that's being pressed stays the same while only the numbers change.
    if (![d[@"buttons"] isEqual:_buttons]) {
        _buttons = d[@"buttons"];
        for (NSStackView *s in @[_left, _right]) for (NSView *v in s.arrangedSubviews.copy) [v removeFromSuperview];
        for (NSDictionary *b in _buttons) [[b[@"left"] boolValue] ? _left : _right addArrangedSubview:[self button:b]];
    }
    if (fresh || news || again) {
        if (!open && ![d[@"asked"] boolValue] && !NSApp.active) { _waits = true; return; }
        _waits = false;
        if (fresh || !open || again) [_window makeKeyAndOrderFront:nil];
        if (!fresh) NSAccessibilityPostNotificationWithUserInfo(_window, NSAccessibilityAnnouncementRequestedNotification, @{NSAccessibilityAnnouncementKey: _title.stringValue, NSAccessibilityPriorityKey: @(NSAccessibilityPriorityMedium)});
    }
}
@end

void bw_show(const uint8_t *json, size_t n) {
    @autoreleasepool {
        static BWWindow *w;
        if (!w) { [NSApplication sharedApplication]; bw_wake(); w = [BWWindow new]; }
        NSDictionary *d = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:json length:n] options:0 error:nil];
        if ([d isKindOfClass:NSDictionary.class]) [w show:d];
    }
}
