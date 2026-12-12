// [AUTO_HEADER]

#import "OpenVanillaController.h"
#import "CVApplicationController.h"
#import "CVNotifyController.h"
#import "CVCandidateWindowScale.h"
#import "IMKInputMode.h"
#import "GuanyinmaMacAdapter.h"
#include "../../Shared/KeypadCandidateSelection.h"
#import <AudioToolbox/AudioToolbox.h>
#import "NSStringExtension.h"


#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
	#import "CVKeyboardHelper.h"
#endif

#import "LFUtilities.h"

static OpenVanillaController* OVCActiveContext = nil;
static id OVCActiveContextSender = nil;
static NSUInteger OVCActiveContextGeneration = 0;
// Internal English mode is transient and follows this input-method process.
// The selected Chinese module and the startup preference are never rewritten.
static IMKInputMode OVCInputMode;

// The Ctrl combinations that belong to the input method, all defined in
// Source/DataTables/bpmf-punctuations.cin: _ctrl_opt_* for symbols, _ctrl_* for
// full-width punctuation, and Ctrl-0/Ctrl-1 for the punctuation list. Ctrl with
// a letter is deliberately absent -- the table has no such entry, and macOS uses
// those for its own text bindings (Ctrl-A, Ctrl-E, Ctrl-K and friends).
//
// Platform limit: macOS never hands an input method the shifted variant of a
// Ctrl-punctuation chord. Ctrl-, and Ctrl-Shift-, both arrive as ',', and
// -charactersIgnoringModifiers reports the same, so the table's _ctrl_:
// _ctrl_" _ctrl_< _ctrl_> and _ctrl_? entries cannot be reached from here.
// Ctrl-[ and Ctrl-] do not arrive at all. Every one of them stays usable on
// Windows, where the TSF loader derives the character from the virtual key
// rather than from a translated string. Only the chords that do arrive are
// listed below.
static BOOL OVCIsInputMethodCtrlKey(const OVKey& key)
{
    unsigned int keyCode = key.keyCode();

    if (key.isOptPressed() || key.isAltPressed()) {
        if (keyCode >= 'a' && keyCode <= 'z')
            return YES;

        switch (keyCode) {
            case '\'': case ',': case '.': case '/': case ';':
                return YES;
        }

        return NO;
    }

    switch (keyCode) {
        // _ctrl_<punctuation>
        case '\'': case ',': case '.': case ';':
        // the punctuation list
        case '0': case '1':
            return YES;
    }

    return NO;
}

// Decides whether a key event is ours before the engine sees it. Returning NO
// leaves the reading, composing buffer and candidate panel exactly as they are
// and lets the client have the key, which is what a client shortcut expects.
static BOOL OVCShouldEnterEngine(const OVKey& key)
{
    if (key.isCommandPressed())
        return NO;

    if (key.isCtrlPressed())
        return OVCIsInputMethodCtrlKey(key);

    // Option composes characters of its own and macOS uses it for word-wise
    // navigation; neither belongs to us.
    if (key.isOptPressed() || key.isAltPressed())
        return NO;

    return YES;
}

static float OVCCandidateWindowScale(const string& value)
{
	NSString *setting = CVNormalizedCandidateWindowScale(
		[NSString stringWithUTF8String:value.c_str()]);
	return [setting isEqualToString:@"system"] ? 1.0f : [setting floatValue] / 100.0f;
}

static void OVCLaunchApplication(const string& value)
{
	NSString *launchValue = [NSString stringWithUTF8String:value.c_str()];
	if (![launchValue length])
		return;

	NSArray *components = [launchValue componentsSeparatedByString:@"\t"];
	NSString *applicationName = [[components objectAtIndex:0]
		stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
	if (![applicationName length])
		return;

	NSWorkspace *workspace = [NSWorkspace sharedWorkspace];
	NSString *expandedPath = [applicationName stringByExpandingTildeInPath];
	NSURL *applicationURL = nil;
	if ([[NSFileManager defaultManager] fileExistsAtPath:expandedPath]) {
		applicationURL = [NSURL fileURLWithPath:expandedPath];
	}
	else {
		applicationURL = [workspace URLForApplicationWithBundleIdentifier:applicationName];
		if (!applicationURL) {
			NSString *applicationPath = [workspace fullPathForApplication:applicationName];
			if ([applicationPath length])
				applicationURL = [NSURL fileURLWithPath:applicationPath];
		}
	}

	if (!applicationURL)
		return;

	NSMutableArray *arguments = [NSMutableArray array];
	for (NSUInteger index = 1; index < [components count]; ++index) {
		NSString *argument = [components objectAtIndex:index];
		if ([argument length])
			[arguments addObject:argument];
	}

	NSWorkspaceOpenConfiguration *configuration =
		[NSWorkspaceOpenConfiguration configuration];
	[configuration setArguments:arguments];
	[workspace openApplicationAtURL:applicationURL
		configuration:configuration
		completionHandler:^(NSRunningApplication *application, NSError *error) {
			if (!application && error)
				NSLog(@"Unable to launch OneKey application: %@", [error localizedDescription]);
		}];
}

// A displayed candidate view retains its original owner and client until hidden.
// Its epoch also rejects a view from an earlier activation of the same context.
@interface OVCCandidateSelectionTarget : NSObject {
@public
    OpenVanillaController *owner;
    id client;
    NSUInteger generation;
    PVOneDimensionalCandidatePanel *panel;
    size_t page;
    size_t candidatesPerPage;
    std::vector<std::string> texts;
    OVKeyVector keys;
    BOOL valid;
}
@end

@implementation OVCCandidateSelectionTarget
- (void)dealloc
{
    [owner release];
    [client release];
    [super dealloc];
}
@end

@implementation OpenVanillaController
- (void)dealloc
{
    if (OVCActiveContext == self)
        [OpenVanillaController setActiveContext:nil sender:nil];
    // delete C++ objects here
    delete _context;
    [_composingBuffer release];
    [_handledKeyCodes release];
    [super dealloc];
}

- (id)initWithServer:(IMKServer*)server delegate:(id)delegate client:(id)inputClient
{
	if (self = [super initWithServer:server delegate:delegate client:inputClient]) {
        // NSLog(@"New controller (delegate %08x, client %08x)", delegate, inputClient);        
		
        _doNotClearContextStateEvenWithForcedCommit = NO;
        _updateCommitStringBeforeCommit = NO;
        _commitFromOurselves = NO;
        _composingBuffer = [NSMutableString new];
        _handledKeyCodes = [NSMutableIndexSet new];
		
		[[OpenVanillaLoader sharedLock] lock];
		_context = [OpenVanillaLoader sharedLoader]->createContext();
		[[OpenVanillaLoader sharedLock] unlock];
	}
	
	return self;
}


+ (void)setActiveContext:(OpenVanillaController*)context sender:(id)sender
{
    ++OVCActiveContextGeneration;
    OVCActiveContext = context;	
	
	id tmp = OVCActiveContextSender;	
    OVCActiveContextSender = [sender retain];
	[tmp release];
}


+ (BOOL)hasPendingComposition
{
    // Read-only: an update must never commit or discard text on the user's behalf.
    return OVCActiveContext && OVCActiveContext->_context &&
        ([OVCActiveContext->_composingBuffer length] > 0 ||
         !OVCActiveContext->_context->composingText()->isEmpty() ||
         !OVCActiveContext->_context->readingText()->isEmpty());
}

+ (id)candidateSelectionTargetForPanel:(PVOneDimensionalCandidatePanel*)panel
{
    OpenVanillaController *owner = OVCActiveContext;
    if (!owner || !OVCActiveContextSender || !owner->_context || !panel)
        return nil;

    PVCandidateService *service = owner->_context->candidateService();
    if (service->lastUsedPanel() != panel ||
        (panel != service->accessVerticalCandidatePanel() &&
         panel != service->accessHorizontalCandidatePanel()) ||
        !panel->isVisible() || !panel->isInControl())
        return nil;

    OVCCandidateSelectionTarget *target = [[[OVCCandidateSelectionTarget alloc] init] autorelease];
    target->owner = [owner retain];
    target->client = [OVCActiveContextSender retain];
    target->generation = OVCActiveContextGeneration;
    target->panel = panel;
    target->page = panel->currentPage();
    target->candidatesPerPage = panel->candidatesPerPage();
    size_t count = panel->currentPageCandidateCount();
    size_t first = target->page * target->candidatesPerPage;
    for (size_t index = 0; index < count; ++index) {
        target->texts.push_back(panel->candidateList()->candidateAtIndex(first + index));
        target->keys.push_back(panel->candidateKeyAtIndex(index));
    }
    target->valid = YES;
    return target;
}

+ (void)invalidateCandidateSelectionTarget:(id)target
{
    if ([target isKindOfClass:[OVCCandidateSelectionTarget class]])
        ((OVCCandidateSelectionTarget*)target)->valid = NO;
}

+ (BOOL)candidateSelectionTargetIsCurrent:(id)value
{
    if (![value isKindOfClass:[OVCCandidateSelectionTarget class]])
        return NO;
    OVCCandidateSelectionTarget *target = (OVCCandidateSelectionTarget*)value;
    if (!target->valid || target->owner != OVCActiveContext ||
        target->client != OVCActiveContextSender ||
        target->generation != OVCActiveContextGeneration || !target->owner->_context)
        return NO;

    PVCandidateService *service = target->owner->_context->candidateService();
    PVOneDimensionalCandidatePanel *panel = target->panel;
    if (service->lastUsedPanel() != panel ||
        (panel != service->accessVerticalCandidatePanel() &&
         panel != service->accessHorizontalCandidatePanel()) ||
        !panel->isVisible() || !panel->isInControl() ||
        panel->currentPage() != target->page ||
        panel->candidatesPerPage() != target->candidatesPerPage ||
        panel->currentPageCandidateCount() != target->texts.size())
        return NO;

    size_t first = target->page * target->candidatesPerPage;
    for (size_t index = 0; index < target->texts.size(); ++index) {
        if (panel->candidateList()->candidateAtIndex(first + index) != target->texts[index] ||
            !(panel->candidateKeyAtIndex(index) == target->keys[index]))
            return NO;
    }
    return YES;
}

+ (BOOL)selectCandidateAtIndex:(NSUInteger)index target:(id)value
{
    if (![self candidateSelectionTargetIsCurrent:value])
        return NO;
    OVCCandidateSelectionTarget *target = (OVCCandidateSelectionTarget*)value;
    if (index >= target->keys.size())
        return NO;

    // Flush can synchronously hide the panel and release its binding.
    [target retain];
    target->valid = NO;
    @try {
        OVKey key = target->keys[index];
        BOOL handled = target->owner->_context->handleKeyEvent(&key);
        [target->owner _flushKeyEffectsToClient:target->client];
        return handled;
    }
    @finally {
        [target release];
    }
}

#pragma mark Send string to client

+ (void)sendComposedStringToCurrentlyActiveContext:(NSString *)text
{
    if (OVCActiveContext && OVCActiveContextSender) {
		//NSLog(@"sending direct text: %@", text);
        [OVCActiveContext sendComposedStringToClient:text sender:OVCActiveContextSender];
    }
    else {
        // NSLog(@"send text: no active context found");
    }
}
- (void)sendComposedStringToClient:(NSString *)text sender:(id)sender
{
    [_composingBuffer setString:text];

	// same as deactivate, but we can't hide the dictionary panel
	// (because this is exactly called by dictionary itself)
	
    // force commit
    _commitFromOurselves = YES;
    [self commitComposition:sender];

    _context->clear();
    _context->deactivate();
    [[[NSApp delegate] verticalCandidateController] updateContent:_context->candidateService()->accessVerticalCandidatePanel() atPoint:NSMakePoint(0., 0.)];
    [[[NSApp delegate] horizontalCandidateController] updateContent:_context->candidateService()->accessHorizontalCandidatePanel() atPoint:NSMakePoint(0., 0.)];

    _context->candidateService()->accessVerticalCandidatePanel()->finishUpdate();
    _context->candidateService()->accessHorizontalCandidatePanel()->finishUpdate();

	[[[NSApp delegate] tooltipController] hide];
	[[[NSApp delegate] searchController] hide];
	
	PVLoaderService* loaderService = [OpenVanillaLoader sharedLoaderService];
	loaderService->setPrompt("");
	loaderService->setPromptDescription("");
	loaderService->setLog("");
    _context->activate();	
}

#pragma mark Fix cursor position

// To fix the curson position in some applications such as WOW
- (BOOL)_fixCursorPosition:(NSPoint)cursorPosition
{
	NSRect frame = [[NSScreen mainScreen] frame];
	BOOL hasFocus = NO;

	NSArray *screens = [NSScreen screens];
	NSEnumerator *enumerator = [screens objectEnumerator];
	NSScreen *screen;
	while (screen = [enumerator nextObject]) {
		NSRect screenFrame = [screen frame];
	 
		if (!hasFocus && 
			 cursorPosition.x >= NSMinX(screenFrame) &&
			 cursorPosition.x <= NSMaxX(screenFrame) &&
			 cursorPosition.y >= NSMinY(screenFrame) &&
			 cursorPosition.y <= NSMaxY(screenFrame)     
			 ) {
			 frame = screenFrame;
			 hasFocus = YES;
			 break;
		 }
	}
 
	if (hasFocus) {     
		return YES;
	}

	return NO;
}

#pragma mark -
#pragma mark Input Method Kit methods

- (void)_updateClient:(id)client cursorPosition:(int)position segmentPairs:(const PVCombinedUTF16TextBuffer::SegmentPairVector&)pairs
{
	NSMutableAttributedString *attrString = [[[NSMutableAttributedString alloc] initWithString:_composingBuffer attributes:[NSDictionary dictionary]] autorelease];
    
    // selectionRange means "cursor position"
	NSRange selectionRange = NSMakeRange(position, 0);
	
    // NSLog(@"marker");
    for (PVCombinedUTF16TextBuffer::SegmentPairVector::const_iterator iter = pairs.begin() ; iter != pairs.end() ; ++iter) {
        OVTextBuffer::RangePair range = (*iter).first;
        PVCombinedUTF16TextBuffer::SegmentType type = (*iter).second;
        
        NSRange markerRange = NSMakeRange(range.first, range.second);
        int markerStyle;
        
        switch(type) {
			case PVCombinedUTF16TextBuffer::Highlight:
				markerStyle = NSUnderlineStyleThick;
				break;
			default:
				markerStyle = NSUnderlineStyleSingle;
				break;
        }
		
        int sectionNumber = (int)(iter - pairs.begin());
		
        // NSLog(@"segment %d (%d, %d), type %d", sectionNumber, range.first, range.second,  type);
		
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
        NSDictionary *attrDict = [NSDictionary dictionaryWithObjectsAndKeys:
								  [NSNumber numberWithInt:markerStyle], NSUnderlineStyleAttributeName,
								  [NSNumber numberWithInt:sectionNumber], NSMarkedClauseSegmentAttributeName, nil];
#else
        NSDictionary *attrDict = [NSDictionary dictionaryWithObjectsAndKeys:
								  [NSNumber numberWithInt:markerStyle], @"UnderlineStyleAttribute",
								  [NSNumber numberWithInt:sectionNumber], @"MarkedClauseSegmentAttribute", nil];
#endif
		
		
        [attrString setAttributes:attrDict range:markerRange];        
    }
	
	[client setMarkedText:attrString selectionRange:selectionRange replacementRange:NSMakeRange(NSNotFound, NSNotFound)];
    // NSLog(@"updating string: %@", attrString);
}


- (NSUInteger)recognizedEvents:(id)sender
{
//	NSLog(@"recognizedEvents (client %08x)", sender);
    return NSKeyDownMask | NSKeyUpMask | NSFlagsChangedMask;
}
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
- (NSString *)currentKeyboardLayout
{
	PVPlistValue* dict = [OpenVanillaLoader sharedLoader]->configRootDictionary();
	if (dict) {
		PVPlistValue* layoutValue = dict->valueForKey("KeyboardLayout");
		if (layoutValue) {
			string layoutString = layoutValue->stringValue();
			NSString *layout = [NSString stringWithUTF8String:layoutString.c_str()];
			if ([[CVKeyboardHelper sharedSendKey] validateKeyboardLayout:layout]) {
				return layout;
			}
		}
	}
	return @"com.apple.keylayout.US";
}
#endif

- (void)activateServer:(id)sender
{
    _shiftTap.reset();

	#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
    if ([[sender bundleIdentifier] isEqualToString:@"com.apple.Terminal"]) {
        // NSLog(@"applying app-specific fix for Terminal.app");
        _doNotClearContextStateEvenWithForcedCommit = YES;
	}
	#endif

    if ([[sender bundleIdentifier] isEqualToString:@"com.microsoft.Powerpoint"]) {
        // NSLog(@"applying app-specific fix for PowerPoint (2008)");
        _updateCommitStringBeforeCommit = YES;
    }
    
	[[OpenVanillaLoader sharedInstance] syncUserCannedMessages];
	[[OpenVanillaLoader sharedInstance] syncUserOneKeyData];
	
    [OpenVanillaLoader sharedLoader]->syncLoaderConfig();

	// syncLoaderConfig only reaches the loader's own plist. Preferences writes
	// the modules' plists, and without this a change there does not take effect
	// until the input method is switched.
	[OpenVanillaLoader sharedLoader]->syncSandwichConfig();

	OVKeyValueMap kvm = [OpenVanillaLoader sharedLoader]->configKeyValueMap();
    _shiftTapEnabled = kvm.stringValueForKey("ToggleInputModeWithShift") != "false";
    _shiftTapTimeoutMilliseconds = IMKShiftTap::timeoutForPreference(kvm.stringValueForKey("ShiftToggleTimeoutMilliseconds"));
    OVCInputMode.initialize(kvm.stringValueForKey("DefaultInputMode") == "English");

	string style = kvm.stringValueForKey("OneDimensionalCandidatePanelStyle");
	if (OVWildcard::Match(style, "horizontal")) {
        _context->candidateService()->setOneDimensionalPanelVertical(false);
	}
	else {
        _context->candidateService()->setOneDimensionalPanelVertical(true);
	}

	float candidateWindowScale = OVCCandidateWindowScale(
		kvm.stringValueForKey("CandidateWindowScalePercent"));
	[[[NSApp delegate] verticalCandidateController] setCandidateWindowScale:candidateWindowScale];
	[[[NSApp delegate] horizontalCandidateController] setCandidateWindowScale:candidateWindowScale];
	[[[NSApp delegate] symbolController] setCandidateWindowScale:candidateWindowScale];
    
	if (kvm.hasKey("CandidateTextFontHeight")) {
		float fontHeight = atof(kvm.stringValueForKey("CandidateTextFontHeight").c_str());
		if (fontHeight < 16.0 || fontHeight > 96.0) {
			fontHeight = 18.0;
		}
		
		[[[NSApp delegate] verticalCandidateController] setCandidateTextHeight:fontHeight];
		[[[NSApp delegate] horizontalCandidateController] setCandidateTextHeight:fontHeight];			
	}
	
	
    // NSLog(@"activateServer (client %08x)", sender);
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
	// NSLog(@"current keyboard: %@", [self currentKeyboardLayout]);
	[sender overrideKeyboardWithKeyboardNamed:[self currentKeyboardLayout]];	
#else
	[sender overrideKeyboardWithKeyboardNamed:@"com.apple.keylayout.US"];
#endif
    [_composingBuffer setString:@""];
    
    _context->activate();
    // English is shared by the FE, while each Rust session owns its mode.
    // Reconcile an older context when focus returns from another text host.
    [self _syncEnglishModeToCore:OVCInputMode.english];
	
	[[[NSApp delegate] symbolController] restoreWindowStatus];	
    [OpenVanillaController setActiveContext:self sender:sender];
}
- (void)deactivateServer:(id)sender
{
    _shiftTap.reset();
    _shiftTapEnabled = NO;
	// NSLog(@"deactivateServer (client %08x), identifier: %@", sender, [sender bundleIdentifier]);
	
    [OpenVanillaController setActiveContext:nil sender:nil];

    [_handledKeyCodes removeAllIndexes];

    // force commit
    _commitFromOurselves = YES;
    [self commitComposition:sender];

    _context->clear();
    _context->deactivate();

    [[[NSApp delegate] verticalCandidateController] updateContent:_context->candidateService()->accessVerticalCandidatePanel() atPoint:NSMakePoint(0., 0.)];
    [[[NSApp delegate] horizontalCandidateController] updateContent:_context->candidateService()->accessHorizontalCandidatePanel() atPoint:NSMakePoint(0., 0.)];

    _context->candidateService()->accessVerticalCandidatePanel()->finishUpdate();
    _context->candidateService()->accessHorizontalCandidatePanel()->finishUpdate();

	// NSLog(@"deactivateServer (client %08x)", sender);
	
	// The symbol palette stays open across host and input-method changes;
	// only an explicit close or menu toggle hides it.
	[[[NSApp delegate] tooltipController] hide];
	[[[NSApp delegate] searchController] hide];
	PVLoaderService* loaderService = [OpenVanillaLoader sharedLoaderService];
	loaderService->setPrompt("");
	loaderService->setPromptDescription("");
	loaderService->setLog("");
}
- (void)commitComposition:(id)sender 
{
    if (_modeSwitchInProgress)
        return;

    // NSLog(@"commitComposition (client %08x), identifier: %@", sender, [sender bundleIdentifier]);

	bool readingBufferEmpty = _context->readingText()->isEmpty();
	
	if (!_commitFromOurselves) {
		if (_doNotClearContextStateEvenWithForcedCommit) {
//			[_composingBuffer setString:@""];
		}
		else {
			string residue = _context->residueComposingTextBeforeDeactivation();		
			[_composingBuffer setString:[NSString stringWithUTF8String:residue.c_str()]];
			// NSLog(@"residue: %@", [NSString stringWithUTF8String:residue.c_str()]);		
		}
	}
	
    if ([_composingBuffer length]) {
        
        if (_updateCommitStringBeforeCommit) {
            PVCombinedUTF16TextBuffer::SegmentPairVector emptyPairs;
            [self _updateClient:sender cursorPosition:[_composingBuffer length] segmentPairs:emptyPairs];            
        }
        
        // NSLog(@"buffer has something: %@", _composingBuffer);
		
		// instead of commit what's remaining on compsing buffer, we ask for residues
        [sender insertText:_composingBuffer replacementRange:NSMakeRange(NSNotFound, NSNotFound)];
        [_composingBuffer setString:@""];
    }
    else {
		if (!readingBufferEmpty && !_commitFromOurselves) {
			PVCombinedUTF16TextBuffer::SegmentPairVector emptySegs;
			[self _updateClient:sender cursorPosition:0 segmentPairs:emptySegs];
		}
		
        // NSLog(@"buffer is empty");
    }
    
    if (!_commitFromOurselves) {
        // NSLog(@"not commit from ourselves, clear context state");
        
        if (!_doNotClearContextStateEvenWithForcedCommit)
            _context->clear();        
    }
    else {
        // NSLog(@"commit from ourselves");
        _commitFromOurselves = NO;
    }
    // NSLog(@"commitComposition end");
}
// Preserve visible composition, including an unfinished reading at the caret,
// through the existing output filters before changing the frontend mode.
- (BOOL)_finishCompositionForModeSwitch:(id)sender
{
    if (_modeSwitchInProgress || !sender)
        return NO;

    _modeSwitchInProgress = YES;
    @try {
        PVCombinedUTF16TextBuffer combined(*_context->composingText(), *_context->readingText());
        if (!combined.composedText().empty()) {
            PVTextBuffer savedComposing = *_context->composingText();
            _context->composingText()->setText(combined.composedText());
            string text = _context->residueComposingTextBeforeDeactivation();
            *_context->composingText() = savedComposing;
            [sender insertText:[NSString stringWithUTF8String:text.c_str()]
                replacementRange:NSMakeRange(NSNotFound, NSNotFound)];
        }
        [_composingBuffer setString:@""];
        _context->clear();
        _context->deactivate();
        _context->activate();
        [self _resetUI];
        return YES;
    }
    @catch (NSException *exception) {
        // Retain the original composition and mode if the host rejects insertion.
        return NO;
    }
    @finally {
        _modeSwitchInProgress = NO;
    }
}

- (BOOL)_syncEnglishModeToCore:(BOOL)english
{
    std::string error;
    if (!GuanyinmaSetEnglishModeForService(_context->candidateService(), english, &error)) {
        NSLog(@"Guanyinma input-mode synchronization failed: %s", error.c_str());
        return NO;
    }
    return YES;
}

- (BOOL)_setEnglishMode:(BOOL)english client:(id)sender
{
    if (OVCInputMode.english == english)
        return YES;
    if (![self _finishCompositionForModeSwitch:sender])
        return NO;
    // The FE has already preserved text through the host transaction. Apply
    // only an explicit, idempotent mode operation to the now-empty core.
    if (![self _syncEnglishModeToCore:english])
        return NO;
    OVCInputMode.english = english;
    [CVNotifyController notify:english ? LFLSTR(@"English input") : LFLSTR(@"Chinese input")];
    return YES;
}

- (void)englishInputModeAction:(id)sender
{
    id client = [sender objectForKey:(NSString*)kIMKCommandClientName];
    [self _setEnglishMode:YES client:client ? client : OVCActiveContextSender];
}

- (void)_refreshShiftPreferences:(NSEvent*)event
{
    // Refresh only the Shift preferences at the beginning of a new gesture,
    // including in English mode. The tracker captures its timeout on key-down.
    if ([event type] == NSFlagsChanged && ([event keyCode] == 56 || [event keyCode] == 60) &&
        ([event modifierFlags] & NSShiftKeyMask) && !_shiftTap.shiftDown) {
        auto *loader = [OpenVanillaLoader sharedLoader];
        loader->syncLoaderConfig();
        auto settings = loader->configKeyValueMap();
        _shiftTapEnabled = settings.stringValueForKey("ToggleInputModeWithShift") != "false";
        _shiftTapTimeoutMilliseconds = IMKShiftTap::timeoutForPreference(settings.stringValueForKey("ShiftToggleTimeoutMilliseconds"));
    }
}

// Always forward both modifier transitions. In particular, consuming just the
// release would leave web-based hosts believing that Shift is still held.
- (void)_handleShiftTap:(NSEvent*)event client:(id)sender
{
    if (!_shiftTapEnabled)
        return;
    IMKShiftTap::Result result = IMKShiftTap::None;
    if ([event type] == NSFlagsChanged) {
        NSUInteger flags = [event modifierFlags];
        const bool otherModifiers = flags & (NSControlKeyMask | NSAlternateKeyMask |
            NSCommandKeyMask | NSFunctionKeyMask);
        result = _shiftTap.flagsChanged([event keyCode], flags & NSShiftKeyMask,
            otherModifiers, [event timestamp], _shiftTapTimeoutMilliseconds);
    }
    else if ([event type] == NSKeyDown) {
        _shiftTap.cancel();
    }
    if (result == IMKShiftTap::Tap)
        [self _setEnglishMode:!OVCInputMode.english client:sender];
}

- (void)_flushKeyEffectsToClient:(id)sender
{
    PVLoaderService* loaderService = [OpenVanillaLoader sharedLoaderService];
    id appDelegate = [NSApp delegate];
    if (_context->composingText()->isCommitted()) {
        [_composingBuffer setString:[NSString stringWithUTF8String:_context->composingText()->composedCommittedText().c_str()]];
        _commitFromOurselves = YES;
        [self commitComposition:sender];
        _context->composingText()->finishCommit();
    }

    PVCombinedUTF16TextBuffer combinedBuffer(*(_context->composingText()), *(_context->readingText()) /* , true, true */);
    string promptText = loaderService->prompt();
    PVTextBuffer promptBuffer;

    if (promptText.size()) {
        string logText = loaderService->log();
        promptBuffer.setText(logText);
        promptBuffer.setCursorPosition(OVUTF8Helper::SplitStringByCodePoint(logText).size());
        promptBuffer.updateDisplay();

        PVTextBuffer newBuffer;
        newBuffer.setText(combinedBuffer.composedText());
        newBuffer.setCursorPosition(combinedBuffer.cursorPosition());
        newBuffer.updateDisplay();
        combinedBuffer = PVCombinedUTF16TextBuffer(promptBuffer, newBuffer);
        [_composingBuffer setString:@" "];
    }
    else {
        [_composingBuffer setString:[NSString stringWithUTF8String:combinedBuffer.composedText().c_str()]];
    }

    size_t cursorIndex = 0;
    cursorIndex = combinedBuffer.wideCursorPosition();

    // obtain the cursor position; note the cursor index can't be composing buffer's length
    // this part needs to be very careful, outbound index causes crash

    NSRect lineHeightRect;
    NSPoint cursorPosition;
    float fontHeight;

    if (promptText.size()) {
        NSDictionary *attribute = [sender attributesForCharacterIndex:0 lineHeightRectangle:&lineHeightRect];
        cursorPosition = lineHeightRect.origin;
//          cursorPosition = [self _fixCursorPosition:cursorPosition];
        float bufferHeight = 0;
        NSFont *currentFont = [attribute objectForKey:NSFontAttributeName];
        if (currentFont != nil) {
            bufferHeight = [currentFont pointSize];
        }
        else {
            bufferHeight = lineHeightRect.size.height;
        }
        [[appDelegate searchController] setBufferHeight:bufferHeight];
        string promptDescription = loaderService->promptDescription();
        string buffer = combinedBuffer.composedText();
        cursorIndex = combinedBuffer.wideCursorPosition();
        if ([self _fixCursorPosition:cursorPosition])
            [[appDelegate searchController] showWithPrompt:[NSString stringWithUTF8String:promptText.c_str()] promptDescription:[NSString stringWithUTF8String:promptDescription.c_str()] buffer:[NSString stringWithUTF8String:buffer.c_str()] point:cursorPosition readingFrom:(int)promptBuffer.cursorPosition() readingLength:(int)_context->composingText()->codePointCount() cursorIndex:cursorIndex];
        else
            [[appDelegate searchController] showWithPrompt:[NSString stringWithUTF8String:promptText.c_str()] promptDescription:[NSString stringWithUTF8String:promptDescription.c_str()] buffer:[NSString stringWithUTF8String:buffer.c_str()] readingFrom:(int)promptBuffer.cursorPosition() readingLength:(int)_context->composingText()->codePointCount() cursorIndex:cursorIndex];

        cursorPosition = [[appDelegate searchController] cursorPosition];
        fontHeight = [[appDelegate searchController] bufferHeight];
    }
    else {
        [[appDelegate searchController] hide];
        if (_context->composingText()->shouldUpdate() || _context->readingText()->shouldUpdate()) {
            if (cursorIndex && cursorIndex >= [_composingBuffer length])
                cursorIndex =  [_composingBuffer length];
            [self _updateClient:sender cursorPosition:cursorIndex segmentPairs:combinedBuffer.wideSegmentPairs()];
            _context->composingText()->finishUpdate();
            _context->readingText()->finishUpdate();
        }
        cursorIndex = combinedBuffer.wideCursorPosition();
        if (cursorIndex && cursorIndex >= [_composingBuffer length]) {
            if ([_composingBuffer length])
                cursorIndex = [_composingBuffer length] - 1;
            else
                cursorIndex = 0;
        }
        [sender attributesForCharacterIndex:cursorIndex lineHeightRectangle:&lineHeightRect];
        cursorPosition = lineHeightRect.origin;
        fontHeight = lineHeightRect.size.height;
    }

    // NSLog(@"cursorPosition: %f, %f", cursorPosition.x, cursorPosition.y);

    // update candiates
    PVHorizontalCandidatePanel* horizontalPanel = _context->candidateService()->accessHorizontalCandidatePanel();
    PVVerticalCandidatePanel* verticalPanel = _context->candidateService()->accessVerticalCandidatePanel();
    PVOneDimensionalCandidatePanel* oneDimensionalPanel = verticalPanel;
    OVCandidatePanel* lastUsedPanel = _context->candidateService()->lastUsedPanel();

    if (lastUsedPanel == horizontalPanel || lastUsedPanel == verticalPanel) {
        if (lastUsedPanel == verticalPanel) {
            oneDimensionalPanel = verticalPanel;
            [[appDelegate verticalCandidateController] setFontHeight:fontHeight];
            [[appDelegate verticalCandidateController] updateContent:verticalPanel atPoint:cursorPosition];
            oneDimensionalPanel->finishUpdate();
        }
        else {
            oneDimensionalPanel = horizontalPanel;
            [[appDelegate horizontalCandidateController] setFontHeight:fontHeight];
            [[appDelegate horizontalCandidateController] updateContent:horizontalPanel atPoint:cursorPosition];
            oneDimensionalPanel->finishUpdate();
        }
    }

    PVPlainTextCandidatePanel* plainTextPanel = _context->candidateService()->accessPlainTextCandidatePanel();
    if (lastUsedPanel == plainTextPanel) {
        [[appDelegate plainTextCandidateController] updateContent:plainTextPanel atPoint:cursorPosition];
        plainTextPanel->finishUpdate();
    }

    if((!oneDimensionalPanel->isVisible() && !plainTextPanel->isVisible()) && _context->composingText()->toolTipText().size()) {
        [[appDelegate tooltipController] showToolTip:[NSString stringWithUTF8String:_context->composingText()->toolTipText().c_str()] atPoint: cursorPosition ];
        _context->composingText()->clearToolTip();
    }
    else {
        [[appDelegate tooltipController] hide];
    }

    if (loaderService->shouldBeep()) {
        OVKeyValueMap kvm = [OpenVanillaLoader sharedLoader]->configKeyValueMap();
        string shouldPlaySound = kvm.stringValueForKey("ShouldPlaySoundOnTypingError");
        string soundFilename = kvm.stringValueForKey("SoundFilename");
        if (shouldPlaySound == "true") {
            if (!soundFilename.size() || soundFilename == "Default") {
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
                AudioServicesPlayAlertSound(kUserPreferredAlert);
#else
                NSBeep();
#endif
            }
            else {
                NSSound *userSound = [[[NSSound alloc] initWithContentsOfFile:[NSString stringWithUTF8String:soundFilename.c_str()] byReference:YES] autorelease];
                if (userSound)
                    [userSound play];
            }
        }
    }

    if (loaderService->notifyMessage().size()){
        vector<string> messages = loaderService->notifyMessage();
        for (vector<string>::iterator iter = messages.begin() ; iter != messages.end() ; ++iter) {
            string notifymessage = *iter;
            NSString *messgae = [NSString stringWithUTF8String:notifymessage.c_str()];
            [CVNotifyController notify:messgae];
        }
    }

    if (loaderService->loaderFeatureKey().length()) {
        string key = loaderService->loaderFeatureKey();
        string value = loaderService->loaderFeatureValue();

        if (key == "LaunchApp") {
            OVCLaunchApplication(value);
        }
    }

    if (loaderService->URLToOpen().size()) {
        [[NSWorkspace sharedWorkspace] openURL:[NSURL URLWithString:[NSString stringWithUTF8String:loaderService->URLToOpen().c_str()]]];
    }

    string savedPrompt = loaderService->prompt();
    string savedPromptDescription = loaderService->promptDescription();
    string savedLog = loaderService->log();
    loaderService->resetState();
    loaderService->setPrompt(savedPrompt);
    loaderService->setPromptDescription(savedPromptDescription);
    loaderService->setLog(savedLog);
}

- (BOOL)handleEvent:(NSEvent*)event client:(id)sender
{
    if (_modeSwitchInProgress)
        return NO;
	// update loader service
	PVLoaderService* loaderService = [OpenVanillaLoader sharedLoaderService];

    [self _refreshShiftPreferences:event];
    [self _handleShiftTap:event client:sender];

    // NSLog(@"handleEvent (client %08x), type = %08x, modifier = %08x, event: %@", sender, [event type], [event modifierFlags], event);
	
    if ([event type] == NSFlagsChanged) {
        // handles caps lock and shift here
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
		if (!([event modifierFlags] & NSControlKeyMask)) {
			id appDelegate = [NSApp delegate];
			NSWindow *window = [[appDelegate inputMethodToggleWindowController] window];
			if ([window isVisible]) {
				[window orderOut:self];
			}
		}
#endif
    }
    else if ([event type] == NSKeyUp) {
        NSUInteger keyCode = [event keyCode];
        if ([_handledKeyCodes containsIndex:keyCode]) {
            [_handledKeyCodes removeIndex:keyCode];
            return YES;
        }
    }
    else if ([event type] == NSKeyDown) {
        bool isHandled = false;
    
		NSString *chars = [event characters];
		unsigned int cocoaModifiers = [event modifierFlags];
		unsigned short virtualKeyCode = [event keyCode];		
        unsigned int vanillaModifiers = 0;
		
		if (cocoaModifiers & NSAlphaShiftKeyMask) vanillaModifiers |= OVKeyMask::CapsLock;
        // if (cocoaModifiers & NSNumericPadKeyMask) vanillaModifiers |= OVKeyMask::NumLock;
		if (cocoaModifiers & NSShiftKeyMask) vanillaModifiers |= OVKeyMask::Shift;
		if (cocoaModifiers & NSControlKeyMask) vanillaModifiers |= OVKeyMask::Ctrl;
		if (cocoaModifiers & NSAlternateKeyMask) vanillaModifiers |= OVKeyMask::Opt;
		if (cocoaModifiers & NSCommandKeyMask) vanillaModifiers |= OVKeyMask::Command;

		UInt32 numKeys[16] = {    
			// 0,1,2,3,4,5
			// 6,7,8,9,.,+,-,*,/,=
			0x52, 0x53, 0x54, 0x55, 0x56, 0x57,
			0x58, 0x59, 0x5b, 0x5c, 0x41, 0x45, 0x4e, 0x43, 0x4b, 0x51
		};
		
		for (size_t i = 0; i < 16; i++) {
			if (virtualKeyCode == numKeys[i]) {
                vanillaModifiers |= OVKeyMask::NumLock; // only if it's numpad key we put mask back
				break;
			}
		}
		
        PVKeyImpl* keyImpl;
		
        bool isPrintable = false;        
		UniChar unicharCode = 0;
		if ([chars length] > 0) {
			unicharCode = [chars characterAtIndex:0];
            
            // translates CTRL-[A-Z] to the correct PVKeyImpl
			if (cocoaModifiers & NSControlKeyMask) {
				if (unicharCode < 27) {
					unicharCode += ('a' - 1);
				}
				else {
					switch (unicharCode) {
						case 27:
							unicharCode = (cocoaModifiers & NSShiftKeyMask) ? '{' : '[';
							break;
						case 28:
							unicharCode = (cocoaModifiers & NSShiftKeyMask) ? '|' : '\\';
							break;
						case 29:
							unicharCode = (cocoaModifiers & NSShiftKeyMask) ? '}': ']';
							break;
						case 31:
							unicharCode = (cocoaModifiers & NSShiftKeyMask) ? '_' : '-';
							break;							
					}
				}
			}
			
            UniChar remappedNSEventCode = unicharCode;
            
            // remap; fix 10.6 "bug"
            switch(unicharCode) {
                case NSUpArrowFunctionKey:      remappedNSEventCode = (UniChar)OVKeyCode::Up; break;
                case NSDownArrowFunctionKey:    remappedNSEventCode = (UniChar)OVKeyCode::Down; break;
                case NSLeftArrowFunctionKey:    remappedNSEventCode = (UniChar)OVKeyCode::Left; break;
                case NSRightArrowFunctionKey:   remappedNSEventCode = (UniChar)OVKeyCode::Right; break;
                case NSDeleteFunctionKey:       remappedNSEventCode = (UniChar)OVKeyCode::Delete; break;
                case NSHomeFunctionKey:         remappedNSEventCode = (UniChar)OVKeyCode::Home; break;
                case NSEndFunctionKey:          remappedNSEventCode = (UniChar)OVKeyCode::End; break;
                case NSPageUpFunctionKey:       remappedNSEventCode = (UniChar)OVKeyCode::PageUp; break;
                case NSPageDownFunctionKey:     remappedNSEventCode = (UniChar)OVKeyCode::PageDown; break;           
                case NSF1FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F1; break;
                case NSF2FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F2; break;
                case NSF3FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F3; break;
                case NSF4FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F4; break;
                case NSF5FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F5; break;
                case NSF6FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F6; break;
                case NSF7FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F7; break;
                case NSF8FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F8; break;
                case NSF9FunctionKey:           remappedNSEventCode = (UniChar)OVKeyCode::F9; break;
                case NSF10FunctionKey:          remappedNSEventCode = (UniChar)OVKeyCode::F10; break;
                
            }
            
            unicharCode = remappedNSEventCode;
            
            
			
			
            if (unicharCode < 128) {
//                if (!isprint((char)unicharCode) && (cocoaModifiers & NSShiftKeyMask)) vanillaModifiers |= OVKeyMask::Shift;
                keyImpl = new PVKeyImpl(unicharCode, vanillaModifiers);
            }
            else {
                keyImpl = new PVKeyImpl(string([chars UTF8String]), vanillaModifiers);
                isPrintable = true;
            }
        }
        else {
//		    if (cocoaModifiers & NSShiftKeyMask) vanillaModifiers |= OVKeyMask::Shift;
            keyImpl = new PVKeyImpl(0, vanillaModifiers);
        }
        

        OVKey key(keyImpl);
		
		id appDelegate = [NSApp delegate];	
		
		// Backslash + Ctrl
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
		if (key.isCtrlPressed() && key.keyCode() == '\\') {			
			OVKeyValueMap kvm = [OpenVanillaLoader sharedLoader]->configKeyValueMap();
			string shouldUseControlBackslahs = kvm.stringValueForKey("ToggleInputMethodWithControlBackslash");
			if (shouldUseControlBackslahs == "true") {
				[_composingBuffer setString:[NSString string]];
				[self commitComposition:sender];
				[self _resetUI];
				
				NSRect lineHeightRect;
				NSDictionary *attribute = [sender attributesForCharacterIndex:0 lineHeightRectangle:&lineHeightRect];
				NSPoint cursorPosition = lineHeightRect.origin;
				
				[[appDelegate inputMethodToggleWindowController] useScreenOfPoint:cursorPosition];
				OVCInputMode.english = NO;
					[[appDelegate inputMethodToggleWindowController] moveToNextInputMethod];
				[_handledKeyCodes addIndex:[event keyCode]];
				return YES;
			}
		}
#endif

        // NSLog(@"hanlding event, code = %d (%d or %x), modifiers = %x, vkeycode = %x", unicharCode, (char)unicharCode, (char)unicharCode, vanillaModifiers, virtualKeyCode);
        
        if (OVCInputMode.english)
            return NO;

        if (!OVCShouldEnterEngine(key))
            return NO;

        // Preferences may change while this IMK context stays active. Poll only
        // the current input method/around filters; Rust defers replacement until
        // composition, candidates, and the native host commit are all clear.
        [OpenVanillaLoader sharedLoader]->syncSandwichConfig();

        if (key.isNumLockOn() && !key.isCombinedFunctionKey() && !key.isShiftPressed() && key.isKeyCodePrintable()) {
            auto *loader = [OpenVanillaLoader sharedLoader];
            loader->syncLoaderConfig();
            const string method = loader->primaryInputMethod();
            auto *panel = dynamic_cast<PVOneDimensionalCandidatePanel*>(_context->candidateService()->lastUsedPanel());
            string smartKeys;
            if (panel) for (size_t i = 0; i < 32; ++i) {
                const string binding = panel->candidateKeyAtIndex(i).receivedString();
                if (binding.size() != 1) break;
                smartKeys += binding;
            }
            const auto inputMethod = method == "TraditionalMandarin" ? KeyKey::KeypadSelectionMethod::Traditional
                : method == "Generic-cj-cin" ? KeyKey::KeypadSelectionMethod::Cangjie
                : method == "Generic-simplex-cin" ? KeyKey::KeypadSelectionMethod::Simplex
                : method == "SmartMandarin" ? KeyKey::KeypadSelectionMethod::Smart : KeyKey::KeypadSelectionMethod::Other;
            int index = KeyKey::KeypadCandidateIndex(
                loader->configKeyValueMap().stringValueForKey("UseKeypadForCandidateSelection") == "true",
                inputMethod, smartKeys, std::nullopt, static_cast<char>(key.keyCode()));
            if (index >= 0 && panel && panel->isVisible() && panel->isInControl()
                && static_cast<size_t>(index) < panel->currentPageCandidateCount()) {
                id target = [OpenVanillaController candidateSelectionTargetForPanel:panel];
                if (target && [OpenVanillaController selectCandidateAtIndex:index target:target]) {
                    [_handledKeyCodes addIndex:[event keyCode]];
                    return YES;
                }
            }
        }

        // The native panel compares selection keys without keypad identity.
        // Let the Rust behavior receive actual printable keypad input.
        GuanyinmaPrepareCandidatePanelForKey(&key, _context->candidateService());
        // A session from another host may still carry its earlier mode.
        // The semantic setter is a fast no-op for an already Chinese session.
        if (![self _syncEnglishModeToCore:NO]) {
            loaderService->beep();
            return YES;
        }
        isHandled = _context->handleKeyEvent(&key);
        
        [self _flushKeyEffectsToClient:sender];

        if (isHandled)
            [_handledKeyCodes addIndex:[event keyCode]];

        return isHandled;    
    }    
    
    return NO;
}

#pragma mark -
#pragma mark Input Menu actions

- (void)_resetUI
{
	PVLoaderService* loaderService = [OpenVanillaLoader sharedLoaderService];
	loaderService->resetState();
	[[[NSApp delegate] verticalCandidateController] hide];
	[[[NSApp delegate] horizontalCandidateController] hide];
//	[[[NSApp delegate] plainTextCandidateController] hideTextWindow];	
	[[[NSApp delegate] tooltipController] hide];
	[[[NSApp delegate] searchController] hide];	
}
- (void)switchInputMethodAction:(id)sender
{
    id client = [sender objectForKey:(NSString*)kIMKCommandClientName];
    if (![self _finishCompositionForModeSwitch:client ? client : OVCActiveContextSender])
        return;
    if (![self _syncEnglishModeToCore:NO])
        return;
    OVCInputMode.english = NO;
    NSMenuItem *menuItem = [sender objectForKey:@"IMKCommandMenuItem"];
    [OpenVanillaLoader sharedLoader]->setPrimaryInputMethod([[menuItem representedObject] UTF8String]);
    [OpenVanillaLoader sharedLoader]->syncSandwichConfig();

	[self _resetUI];
	NSString *msg = [NSString stringWithFormat:@"%@%@", LFLSTR(@"Current Input Method:"), [menuItem title]];
	[CVNotifyController notify:msg];
}
- (void)toggleOutputFilterAction:(id)sender
{
    NSMenuItem *menuItem = [sender objectForKey:@"IMKCommandMenuItem"];
	string identifier = [[menuItem representedObject] UTF8String];
    [OpenVanillaLoader sharedLoader]->toggleOutputFilter(identifier);   
	[self _resetUI];

	NSString *msg;
	if ([OpenVanillaLoader sharedLoader]->isOutputFilterActivated(identifier))	{
		msg = [NSString stringWithFormat:@"%@%@", LFLSTR(@"Enable "),  [menuItem title]];
	}
	else {
		msg = [NSString stringWithFormat:@"%@%@", LFLSTR(@"Disable "),  [menuItem title]];	
	}
	[CVNotifyController notify:msg];
}
- (void)toggleAroundFilterAction:(id)sender
{
    NSMenuItem *menuItem = [sender objectForKey:@"IMKCommandMenuItem"];
	string identifier = [[menuItem representedObject] UTF8String];	
    [OpenVanillaLoader sharedLoader]->toggleAroundFilter(identifier);	
	[self _resetUI];

	NSString *msg;
	if ([OpenVanillaLoader sharedLoader]->isAroundFilterActivated(identifier))	{
		msg = [NSString stringWithFormat:@"%@%@", LFLSTR(@"Enable "),  [menuItem title]];
	}
	else {
		msg = [NSString stringWithFormat:@"%@%@", LFLSTR(@"Disable "),  [menuItem title]];	
	}
	[CVNotifyController notify:msg];	
}
- (void)symbolAction:(id)sender
{
	[OpenVanillaLoader sharedLoader]->syncLoaderConfig();
	[[[NSApp delegate] symbolController] setCandidateWindowScale:OVCCandidateWindowScale(
		[OpenVanillaLoader sharedLoader]->configKeyValueMap().stringValueForKey("CandidateWindowScalePercent"))];
	if ([[[[NSApp delegate] symbolController] window] isVisible]) {
		[[[NSApp delegate] symbolController] hide:self];
	}
	else {
		[[[NSApp delegate] symbolController] show:self];
	}
}
- (void)preferenceAction:(id)sender
{
	NSString *sharedSupprtPath = [[NSBundle mainBundle] sharedSupportPath];

#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
	NSString *preferencePath = [sharedSupprtPath stringByAppendingPathComponent:@"Preferences.app"];
#else
	NSString *preferencePath = [sharedSupprtPath stringByAppendingPathComponent:@"PreferencesTiger.app"];
#endif


	if (![[NSWorkspace sharedWorkspace] openFile:preferencePath]) {
		[[NSWorkspace sharedWorkspace] launchAppWithBundleIdentifier:@"io.github.polobread.inputmethod.chichi77.Preferences" options:NSWorkspaceLaunchDefault additionalEventParamDescriptor:nil launchIdentifier:nil];
	}
	[self _resetUI];	
}

- (void)phraseEditorAction:(id)sender
{
	NSString *phraseEditorPath = [[[NSBundle mainBundle] sharedSupportPath]
		stringByAppendingPathComponent:@"PhraseEditor.app"];
	BOOL launched = [[NSWorkspace sharedWorkspace] openFile:phraseEditorPath];
	if (!launched) {
		launched = [[NSWorkspace sharedWorkspace]
			launchAppWithBundleIdentifier:@"io.github.polobread.inputmethod.chichi77.PhraseEditor"
			options:NSWorkspaceLaunchDefault
			additionalEventParamDescriptor:nil
			launchIdentifier:nil];
	}
	if (!launched) {
		[CVNotifyController notify:LFLSTR(@"Unable to launch user phrase editor.")];
	}
	[self _resetUI];
}

- (void)resetSmartMandarinLearningAction:(id)sender
{
	NSAlert *alert = [[[NSAlert alloc] init] autorelease];
	[alert setMessageText:LFLSTR(@"Reset Smart Phonetic Learning?")];
	[alert setInformativeText:LFLSTR(@"This clears learned candidate choices and word relationships. Your custom phrases are kept.")];
	[alert addButtonWithTitle:LFLSTR(@"Reset Learning")];
	[alert addButtonWithTitle:LFLSTR(@"Cancel")];
	[alert setAlertStyle:NSWarningAlertStyle];
	if ([alert runModal] != NSAlertFirstButtonReturn) {
		return;
	}

	// Hide transient UI. The loader clears both persistent and in-memory
	// learning synchronously, including caches shared by inactive contexts.
	[self _resetUI];
	if ([[OpenVanillaLoader sharedInstance] resetSmartMandarinLearning]) {
		[CVNotifyController notify:LFLSTR(@"Smart Phonetic learning was reset.")];
	}
	else {
		[CVNotifyController notify:LFLSTR(@"Unable to reset Smart Phonetic learning.")];
	}
}

#pragma mark The Input Menu

- (NSMenuItem *)_createMenuItemWithIndentifer: (string)identifier localizedName:(NSString *)localizedName keyEquivalent:(NSString *)key
{
	NSMenuItem *menuItem = [[[NSMenuItem alloc] init] autorelease];
	if ([OpenVanillaLoader sharedLoader]->isFailedModule(identifier)) {
		[menuItem setEnabled:NO];
	}
	else {        
		if (!OVCInputMode.english && [OpenVanillaLoader sharedLoader]->primaryInputMethod() == identifier)
			[menuItem setState:NSOnState];
		
		[menuItem setTarget:self];
		[menuItem setAction:@selector(switchInputMethodAction:)];
		[menuItem setRepresentedObject:[NSString stringWithUTF8String:identifier.c_str()]];
	}
	[menuItem setTitle:localizedName];
	if (key && [key length] > 0 ) {
		[menuItem setKeyEquivalent:key];
		[menuItem setKeyEquivalentModifierMask: NSCommandKeyMask | NSControlKeyMask];		
	}
	return menuItem;
}

- (NSMenu *)menu
{
	NSMenu *menu = [[[NSMenu alloc] init] autorelease];
    NSMenuItem *english = [[[NSMenuItem alloc] initWithTitle:LFLSTR(@"English input")
        action:@selector(englishInputModeAction:) keyEquivalent:@""] autorelease];
    [english setTarget:self];
    [english setState:OVCInputMode.english ? NSOnState : NSOffState];
    [menu addItem:english];
    [menu addItem:[NSMenuItem separatorItem]];
	NSArray *a = [[NSApp delegate] inputMethodsArray];
	NSEnumerator *e = [a objectEnumerator];
	NSDictionary *d = nil;
	while (d = [e nextObject]) {
		NSString *identifier = [d valueForKey:@"identifier"];
		NSString *localizedName = [d valueForKey:@"localizedName"];
		[menu addItem:[self _createMenuItemWithIndentifer:string([identifier UTF8String]) localizedName:localizedName keyEquivalent:nil]];
	}
	
	vector<pair<string, string> >::iterator iter; 
	vector<pair<string, string> > idNamePairs ;

    [menu addItem:[NSMenuItem separatorItem]];
    
    idNamePairs = [OpenVanillaLoader sharedLoader]->allAroundFilterIdentifiersAndNames();
    for (iter = idNamePairs.begin(); iter != idNamePairs.end(); ++iter) {
        pair<string, string> idNamePair = *iter;        
        string identifier = idNamePair.first;
        string localizedName = idNamePair.second;
		
		if (OVWildcard::Match(identifier, "ReverseLookup-*")) {
			continue;
		}

		if (identifier == "AssociatedPhrase" || identifier == "OneKey" || identifier == "Evaluator") {
			if (![OpenVanillaLoader sharedLoader]->isAroundFilterActivated(identifier)) {
				[OpenVanillaLoader sharedLoader]->toggleAroundFilter(identifier);
			}
			continue;
		}
		NSMenuItem *menuItem = [[[NSMenuItem alloc] init] autorelease];
		
		if ([OpenVanillaLoader sharedLoader]->isFailedModule(identifier)) {
			[menuItem setEnabled:NO];
		}
		else {
    		if ([OpenVanillaLoader sharedLoader]->isAroundFilterActivated(identifier))
    			[menuItem setState:NSOnState];
		
    		[menuItem setTarget:self];
    		[menuItem setAction:@selector(toggleAroundFilterAction:)];
    		[menuItem setRepresentedObject:[NSString stringWithUTF8String:identifier.c_str()]];
		}
		[menuItem setTitle:[NSString stringWithUTF8String:localizedName.c_str()]];		
		[menu addItem:menuItem];
    }
    
    [menu addItem:[NSMenuItem separatorItem]];
    
    idNamePairs = [OpenVanillaLoader sharedLoader]->allOutputFilterIdentifiersAndNames();
    for (iter = idNamePairs.begin(); iter != idNamePairs.end(); ++iter) {
        pair<string, string> idNamePair = *iter;        
        string identifier = idNamePair.first;
        string localizedName = idNamePair.second; 
		
		if (identifier == "OVOFHanConvert-SC2TC")
			continue;
		
        NSMenuItem *menuItem = [[[NSMenuItem alloc] init] autorelease];
        
        if ([OpenVanillaLoader sharedLoader]->isFailedModule(identifier))
            [menuItem setEnabled:NO];
        
        if ([OpenVanillaLoader sharedLoader]->isOutputFilterActivated(identifier))
            [menuItem setState:NSOnState];

		if (identifier == "OVOFFullWidthCharacter") {
			[menuItem setKeyEquivalent:@" "];
			[menuItem setKeyEquivalentModifierMask: NSCommandKeyMask | NSShiftKeyMask];
		}
		
		if (identifier == "OVOFHanConvert-TC2SC") {
			[menuItem setKeyEquivalent:@"g"];
			[menuItem setKeyEquivalentModifierMask: NSCommandKeyMask | NSControlKeyMask];
		}
		        
        [menuItem setTarget:self];
        [menuItem setAction:@selector(toggleOutputFilterAction:)];
        [menuItem setRepresentedObject:[NSString stringWithUTF8String:identifier.c_str()]];
        [menuItem setTitle:[NSString stringWithUTF8String:localizedName.c_str()]];
        [menu addItem:menuItem];
    }

    [menu addItem:[NSMenuItem separatorItem]];
	
	NSMenuItem *symbolMenuItem = [[[NSMenuItem alloc] init] autorelease];
	[symbolMenuItem setTarget:self];
	[symbolMenuItem setAction:@selector(symbolAction:)];
	[symbolMenuItem setTitle:LFLSTR(@"Symbols")];
	[symbolMenuItem setKeyEquivalent:@"."];
	[symbolMenuItem setKeyEquivalentModifierMask: NSCommandKeyMask | NSControlKeyMask];	
	[menu addItem:symbolMenuItem];

	if ([OpenVanillaLoader sharedLoader]->primaryInputMethod() == "SmartMandarin") {
		NSMenuItem *phraseEditorMenuItem = [[[NSMenuItem alloc] init] autorelease];
		[phraseEditorMenuItem setTarget:self];
		[phraseEditorMenuItem setAction:@selector(phraseEditorAction:)];
		[phraseEditorMenuItem setTitle:LFLSTR(@"Edit User Phrases...")];
		[menu addItem:phraseEditorMenuItem];

		NSMenuItem *resetLearningMenuItem = [[[NSMenuItem alloc] init] autorelease];
		[resetLearningMenuItem setTarget:self];
		[resetLearningMenuItem setAction:@selector(resetSmartMandarinLearningAction:)];
		[resetLearningMenuItem setTitle:LFLSTR(@"Reset Smart Phonetic Learning...")];
		[menu addItem:resetLearningMenuItem];
	}
	
	NSMenuItem *prefMenuItem = [[[NSMenuItem alloc] init] autorelease];
	[prefMenuItem setTarget:self];
	[prefMenuItem setAction:@selector(preferenceAction:)];
	[prefMenuItem setTitle:LFLSTR(@"Preferences...")];
	[menu addItem:prefMenuItem];

    
    return menu;
}
@end
