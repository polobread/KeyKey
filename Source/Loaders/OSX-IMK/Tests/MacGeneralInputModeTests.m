#import "../../../PreferenceApplications/OSX/TakaoGlobal.h"
#import "../../../PreferenceApplications/OSX/TakaoHelper.h"
#include <assert.h>
static NSString *testPath;
@implementation TakaoHelper
+ (NSString *)plistFilePath:(NSString *)filename { return testPath; }
@end
@interface QuietColorPopup : NSPopUpButton
- (void)setColorSelection:(NSString*)color;
@end
@implementation QuietColorPopup
- (void)setColorSelection:(NSString*)color {}
@end
@interface TestGlobal : TakaoGlobal
@end
@implementation TestGlobal
- (void)setKeyboardLayoutUI {}
- (void)setSoundUI {}
- (void)requestUpdateConsent:(NSNumber*)enabled {}
@end
@interface TestPane : NSView
@end
@implementation TestPane
- (void)drawRect:(NSRect)dirty { [[NSColor windowBackgroundColor] setFill]; NSRectFill(dirty); }
@end
static NSRect Frame(NSDictionary *entry) {
    NSArray *r = entry[@"rect"];
    return NSMakeRect([r[0] doubleValue], [r[1] doubleValue], [r[2] doubleValue], [r[3] doubleValue]);
}
static TestGlobal *Make(NSDictionary *layout, NSView **pane) {
    TestGlobal *controller = [[[TestGlobal alloc] init] autorelease];
    NSView *container = [[[TestPane alloc] initWithFrame:Frame(layout)] autorelease];
    NSMutableDictionary *views = [NSMutableDictionary dictionary];
    for (NSDictionary *child in layout[@"children"]) {
        NSRect rect = Frame(child);
        NSString *kind = child[@"kind"];
        NSView *view;
        if ([kind isEqual:@"button"]) {
            NSButton *button = [[[NSButton alloc] initWithFrame:rect] autorelease];
            button.buttonType = NSSwitchButton; button.title = child[@"title"] ?: @"";
            view = button;
        } else if ([kind isEqual:@"matrix"]) {
            NSButtonCell *cell = [[[NSButtonCell alloc] init] autorelease]; cell.buttonType = NSRadioButton;
            NSMatrix *matrix = [[[NSMatrix alloc] initWithFrame:rect mode:NSRadioModeMatrix prototype:cell numberOfRows:1 numberOfColumns:2] autorelease];
            [[matrix cellAtRow:0 column:0] setTitle:@"Vertical"]; [[matrix cellAtRow:0 column:1] setTitle:@"Horizontal"];
            view = matrix;
        } else if ([kind isEqual:@"scrollView"]) {
            NSScrollView *scroll = [[[NSScrollView alloc] initWithFrame:rect] autorelease];
            NSTableView *table = [[[NSTableView alloc] initWithFrame:NSMakeRect(0,0,rect.size.width,rect.size.height)] autorelease];
            scroll.documentView = table; views[child[@"table"]] = table; view = scroll;
        } else if ([kind isEqual:@"textField"]) {
            NSTextField *label = [[[NSTextField alloc] initWithFrame:rect] autorelease];
            label.bezeled = NO; label.drawsBackground = NO; label.editable = NO;
            label.font = [NSFont systemFontOfSize:13]; label.stringValue = child[@"title"] ?: @"";
            view = label;
        } else if ([kind isEqual:@"popUpButton"]) {
            NSPopUpButton *popup = [[[QuietColorPopup alloc] initWithFrame:rect pullsDown:NO] autorelease];
            [popup addItemWithTitle:child[@"title"] ?: @"Default"]; view = popup;
        } else { view = [[[NSView alloc] initWithFrame:rect] autorelease]; }
        views[child[@"id"]] = view; [container addSubview:view];
    }
    for (NSString *key in layout[@"outlets"]) {
        id view = views[layout[@"outlets"][key]];
        if (view) [controller setValue:view forKey:key];
    }
    [controller awakeFromNib];
    *pane = container;
    return controller;
}
int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc >= 4); [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        NSDictionary *layout = [NSJSONSerialization JSONObjectWithData:[NSData dataWithContentsOfFile:[NSString stringWithUTF8String:argv[1]]] options:0 error:nil];
        testPath = [NSString stringWithUTF8String:argv[2]];
        NSView *pane;
        TestGlobal *controller = Make(layout, &pane);
        NSButton *shift = [controller valueForKey:@"_useShiftToggleInputMode"];
        NSButton *keypad = [controller valueForKey:@"_useKeypadSelection"];
        NSButton *ignoreCaps = [controller valueForKey:@"_ignoreCapsLockInChinese"];
        NSButton *shiftFollowsCaps = [controller valueForKey:@"_shiftFollowsCapsLock"];
        assert(!ignoreCaps.intValue && !shiftFollowsCaps.intValue && !shiftFollowsCaps.enabled);
        [ignoreCaps setIntValue:1]; [controller writePreference:ignoreCaps];
        assert(shiftFollowsCaps.enabled);
        [shiftFollowsCaps setIntValue:1]; [controller writePreference:shiftFollowsCaps];
        [ignoreCaps setIntValue:0]; [controller writePreference:ignoreCaps];
        assert(shiftFollowsCaps.intValue == 1 && !shiftFollowsCaps.enabled);
        NSPopUpButton *startup = [controller valueForKey:@"_defaultInputModePopUpButton"];
        NSPopUpButton *timeout = [controller valueForKey:@"_shiftToggleTimePopUpButton"];
        assert(timeout.numberOfItems == 5 && timeout.indexOfSelectedItem == 0 && timeout.enabled);
        NSButton *ctrl = [controller valueForKey:@"_useCtrlBackSlashToggleInputMethod"];
        assert(shift.intValue == 1 && startup.indexOfSelectedItem == 0);
        assert(shift.target == controller && shift.action == @selector(writePreference:));
        assert(startup.target == controller && startup.action == @selector(writePreference:));
        assert(keypad.intValue == 0);
        assert(keypad.target == controller && keypad.action == @selector(writePreference:));
        assert(pane.frame.size.height == Frame(layout).size.height + 182);
        assert(![controller respondsToSelector:NSSelectorFromString(@"setInputCore:")]);
        assert(NSMaxY(keypad.frame) <= NSMinY(ctrl.frame));
        assert(NSMaxY(shift.frame) <= NSMinY(keypad.frame));
        assert(NSMaxY(startup.frame) <= NSMinY(timeout.frame));
        NSString *timeTitle = [[NSBundle mainBundle] localizedStringForKey:@"Shift time limit:" value:nil table:nil];
        NSTextField *timeLabel = nil;
        for (NSView *view in pane.subviews)
            if ([view isKindOfClass:[NSTextField class]] && [[(NSTextField *)view stringValue] isEqual:timeTitle])
                timeLabel = (NSTextField *)view;
        assert(timeLabel && NSMinX(timeLabel.frame) == NSMinX(timeout.frame));
        assert(timeLabel.alignment == NSLeftTextAlignment);
        assert(NSMaxY(timeout.frame) <= NSMinY(timeLabel.frame));
        assert(NSMaxY(timeLabel.frame) <= NSMinY(shift.frame));
        for (NSView *view in pane.subviews) {
            if (view != shift) assert(!NSIntersectsRect(view.frame, shift.frame));
            if (view != startup) assert(!NSIntersectsRect(view.frame, startup.frame));
            if (view != keypad) assert(!NSIntersectsRect(view.frame, keypad.frame));
        }
        NSRect before = pane.frame; [controller awakeFromNib]; assert(NSEqualRects(before, pane.frame));
        [keypad setIntValue:1]; [shift setIntValue:0]; [startup selectItemAtIndex:1]; [controller writePreference:shift];
        NSDictionary *saved = [NSDictionary dictionaryWithContentsOfFile:testPath];
        assert([saved[@"UseKeypadForCandidateSelection"] isEqual:@"true"]);
        assert([saved[@"ToggleInputModeWithShift"] isEqual:@"false"] && [saved[@"DefaultInputMode"] isEqual:@"English"]);
        controller = Make(layout, &pane); shift = [controller valueForKey:@"_useShiftToggleInputMode"]; startup = [controller valueForKey:@"_defaultInputModePopUpButton"];
        keypad = [controller valueForKey:@"_useKeypadSelection"];
        assert(keypad.intValue == 1);
        ignoreCaps = [controller valueForKey:@"_ignoreCapsLockInChinese"];
        shiftFollowsCaps = [controller valueForKey:@"_shiftFollowsCapsLock"];
        assert(!ignoreCaps.intValue && shiftFollowsCaps.intValue == 1 && !shiftFollowsCaps.enabled);
        assert(shift.intValue == 0 && startup.indexOfSelectedItem == 1);
        [shift setIntValue:1]; [controller writePreference:shift];
        saved = [NSDictionary dictionaryWithContentsOfFile:testPath];
        assert([saved[@"ToggleInputModeWithShift"] isEqual:@"true"] && [saved[@"DefaultInputMode"] isEqual:@"English"]);
        assert([[shift cell] cellSize].width <= NSWidth(shift.frame));
        assert([[keypad cell] cellSize].width <= NSWidth(keypad.frame));
        timeout = [controller valueForKey:@"_shiftToggleTimePopUpButton"];
        NSArray *values = @[@"300", @"500", @"1000", @"5000", @"unlimited"];
        for (NSUInteger i = 0; i < values.count; ++i) {
            [timeout selectItemAtIndex:i]; [controller writePreference:timeout];
            saved = [NSDictionary dictionaryWithContentsOfFile:testPath];
            assert([saved[@"ShiftToggleTimeoutMilliseconds"] isEqual:values[i]]);
            TestGlobal *reopened = Make(layout, &pane);
            NSPopUpButton *restored = [reopened valueForKey:@"_shiftToggleTimePopUpButton"];
            assert(restored.indexOfSelectedItem == i && restored.enabled);
        }
        [shift setIntValue:0]; [controller writePreference:shift];
        assert(!timeout.enabled && timeout.indexOfSelectedItem == 4);
        TestGlobal *disabled = Make(layout, &pane);
        NSPopUpButton *restored = [disabled valueForKey:@"_shiftToggleTimePopUpButton"];
        assert(!restored.enabled && restored.indexOfSelectedItem == 4);
        NSMutableDictionary *invalid = [NSMutableDictionary dictionaryWithDictionary:[NSDictionary dictionaryWithContentsOfFile:testPath]];
        invalid[@"ShiftToggleTimeoutMilliseconds"] = @"invalid";
        [invalid writeToFile:testPath atomically:YES];
        controller = Make(layout, &pane);
        shift = [controller valueForKey:@"_useShiftToggleInputMode"];
        timeout = [controller valueForKey:@"_shiftToggleTimePopUpButton"];
        startup = [controller valueForKey:@"_defaultInputModePopUpButton"];
        assert(timeout.indexOfSelectedItem == 0 && !timeout.enabled);
        [shift setIntValue:1]; [controller writePreference:shift];
        assert(timeout.enabled);
        [startup selectItemAtIndex:0];
        NSWindow *window = [[[NSWindow alloc] initWithContentRect:pane.bounds styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO] autorelease];
        [window setReleasedWhenClosed:NO];
        [window setAppearance:[NSAppearance appearanceNamed:NSAppearanceNameAqua]];
        [window setContentView:pane]; [window display];
        NSBitmapImageRep *bitmap = [pane bitmapImageRepForCachingDisplayInRect:pane.bounds];
        [pane cacheDisplayInRect:pane.bounds toBitmapImageRep:bitmap];
        [[bitmap representationUsingType:NSPNGFileType properties:@{}] writeToFile:[NSString stringWithUTF8String:argv[3]] atomically:YES];
        puts("PASS: general preferences persistence, single-core controls, Shift/startup input modes, localized layout");
    }
}
