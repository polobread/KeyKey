/*
Copyright (c) 2012, Yahoo! Inc.  All rights reserved.
Copyrights licensed under the New BSD License. See the accompanying LICENSE
file for terms.
*/
// [AUTO_HEADER]

#import "TakaoGlobal.h"
#import "TakaoHelper.h"
#import "../../Loaders/OSX-IMK/CVCandidateWindowScale.h"

@interface TakaoGlobal(Private)
- (NSString *)_shortenedFilename:(NSString *)filename maxLength:(int)maxLength;
- (NSArray *)_enumeratePath:(NSString *)path withExtension:(NSString *)ext;
- (NSImage *)_smallIconForKeyboardLayout:(NSImage *)sourceImage;
@end

#pragma mark -

@implementation TakaoGlobal(Private)
- (NSString *)_shortenedFilename:(NSString *)filename maxLength:(int)maxLength
{
    NSString *shortenedFilename = filename;
    if ([filename length] > (size_t)maxLength) {
        NSArray *pathComponents = [filename pathComponents];
        if ([pathComponents count] > 2) {
            shortenedFilename = [NSString stringWithFormat:@"%@%@/.../%@",
                [pathComponents objectAtIndex:0],
                [pathComponents objectAtIndex:1],
                [pathComponents objectAtIndex:[pathComponents count] - 1]];
        }
    }
    return shortenedFilename;
}
- (NSArray *)_enumeratePath:(NSString *)path withExtension:(NSString *)ext
{
    NSString *stdpath = [path stringByStandardizingPath];
    NSMutableArray *array = [NSMutableArray array];
    NSDirectoryEnumerator *direnum = [[NSFileManager defaultManager] enumeratorAtPath:stdpath];
	NSString *pname;
    while (pname = [direnum nextObject]) {
        if ([pname hasSuffix:ext])
            [array addObject:[stdpath stringByAppendingPathComponent:pname]];
        [direnum skipDescendents];
    }
    return array;
}
- (NSImage *)_smallIconForKeyboardLayout:(NSImage *)sourceImage
{
	NSImage *image = [[[NSImage alloc] initWithSize:NSMakeSize(16, 16)] autorelease];
	[image lockFocus];
	[sourceImage drawInRect:NSMakeRect(0, 0, 16, 16) fromRect:NSZeroRect operation:NSCompositeSourceOver fraction:1.0];
	[image unlockFocus];
	return image;
}
@end

#pragma mark -

@implementation TakaoGlobal

- (void)setCandidateWindowScaleUI
{
	NSRect matrixFrame = [_candidateWindowStyleMatrix frame];
	NSView *container = [_candidateWindowStyleMatrix superview];
	NSRect popupFrame = NSMakeRect(matrixFrame.origin.x - 3.0,
		NSMaxY(matrixFrame) + 7.0, 242.0, 26.0);
	NSScrollView *moduleListScrollView = [_moduleListTableView enclosingScrollView];

	// The localized help text originally occupies the row where the new scale
	// control sits. Move intersecting labels above the popup, then shorten the
	// module list so all three rows remain visible without overlapping.
	float occupiedMaximumY = NSMaxY(popupFrame) + 4.0;
	NSEnumerator *existingSubviews = [[container subviews] objectEnumerator];
	NSView *existingSubview;
	while (existingSubview = [existingSubviews nextObject]) {
		if (existingSubview == _candidateWindowStyleMatrix ||
			existingSubview == moduleListScrollView ||
			!NSIntersectsRect([existingSubview frame], popupFrame))
			continue;

		NSRect existingFrame = [existingSubview frame];
		existingFrame.origin.y = occupiedMaximumY;
		[existingSubview setFrame:existingFrame];
		occupiedMaximumY = NSMaxY(existingFrame) + 4.0;
	}

	NSTextField *label = [[[NSTextField alloc] initWithFrame:NSMakeRect(15.0,
		popupFrame.origin.y + 5.0, matrixFrame.origin.x - 25.0, 17.0)] autorelease];
	[label setBezeled:NO];
	[label setDrawsBackground:NO];
	[label setEditable:NO];
	[label setSelectable:NO];
	[label setAlignment:NSRightTextAlignment];
	[label setFont:[NSFont systemFontOfSize:[NSFont systemFontSize]]];
	[label setStringValue:LFLSTR(@"Candidate window scale:")];
	[container addSubview:label];

	_candidateWindowScalePopUpButton = [[[NSPopUpButton alloc] initWithFrame:popupFrame
		pullsDown:NO] autorelease];
	[_candidateWindowScalePopUpButton addItemWithTitle:LFLSTR(@"Follow display (Default)")];
	[[[_candidateWindowScalePopUpButton menu] itemAtIndex:0] setRepresentedObject:@"system"];

	for (NSString *percentage in CVCandidateWindowScalePercentages()) {
		[_candidateWindowScalePopUpButton addItemWithTitle:[percentage stringByAppendingString:@"%"]];
		[[[_candidateWindowScalePopUpButton menu] itemAtIndex:
			[[_candidateWindowScalePopUpButton menu] numberOfItems] - 1]
			setRepresentedObject:percentage];
	}
	[_candidateWindowScalePopUpButton setTarget:self];
	[_candidateWindowScalePopUpButton setAction:@selector(writePreference:)];
	[container addSubview:_candidateWindowScalePopUpButton];

	NSRect scrollFrame = [moduleListScrollView frame];
	float minimumY = occupiedMaximumY > NSMaxY(popupFrame) + 8.0 ?
		occupiedMaximumY : NSMaxY(popupFrame) + 8.0;
	if (NSMinY(scrollFrame) < minimumY) {
		float maximumY = NSMaxY(scrollFrame);
		scrollFrame.origin.y = minimumY;
		scrollFrame.size.height = maximumY - minimumY;
		[moduleListScrollView setFrame:scrollFrame];
	}
}

- (void)setShiftToggleUI
{
    NSView *container = [_useCtrlBackSlashToggleInputMethod superview];
    NSRect row = [_useCtrlBackSlashToggleInputMethod frame];
    // Add the keyboard controls above the sound controls. Freeze autoresizing while
    // extending the pane, then move its upper rows exactly once.
    BOOL autoresizes = [container autoresizesSubviews];
    [container setAutoresizesSubviews:NO];
    NSRect frame = [container frame];
    const CGFloat extraHeight = 182.0;
    frame.size.height += extraHeight;
    [container setFrame:frame];
    for (NSView *view in [container subviews]) {
        NSRect child = [view frame];
        if (child.origin.y >= row.origin.y) {
            child.origin.y += extraHeight;
            [view setFrame:child];
        }
    }
    [container setAutoresizesSubviews:autoresizes];
    row.size.width = NSWidth([container bounds]) - row.origin.x - 16.0;
    NSRect shiftRow = row;
    NSRect keypadRow = row;
    keypadRow.origin.y += 104.0;
    _useKeypadSelection = [[[NSButton alloc] initWithFrame:keypadRow] autorelease];
    [_useKeypadSelection setButtonType:NSSwitchButton];
    [_useKeypadSelection setFont:[NSFont systemFontOfSize:[NSFont systemFontSize]]];
    [_useKeypadSelection setTitle:LFLSTR(@"Use numeric keypad to select candidates")];
    [_useKeypadSelection setToolTip:LFLSTR(@"For Traditional Phonetic, Cangjie, Simplex, or Smart Phonetic with 12345678 selection keys. Select with keypad digits while candidates are visible. Num Lock is required only when its state is available.")];
    [_useKeypadSelection setTarget:self];
    [_useKeypadSelection setAction:@selector(writePreference:)];
    [container addSubview:_useKeypadSelection];

    NSRect capsRow = row;
    capsRow.origin.y += 156.0;
    _ignoreCapsLockInChinese = [[[NSButton alloc] initWithFrame:capsRow] autorelease];
    [_ignoreCapsLockInChinese setButtonType:NSSwitchButton];
    [_ignoreCapsLockInChinese setTitle:LFLSTR(@"Ignore Caps Lock in Chinese mode")];
    [_ignoreCapsLockInChinese setTarget:self];
    [_ignoreCapsLockInChinese setAction:@selector(writePreference:)];
    [container addSubview:_ignoreCapsLockInChinese];

    capsRow.origin.y -= 26.0;
    capsRow.origin.x += 18.0;
    capsRow.size.width -= 18.0;
    _shiftFollowsCapsLock = [[[NSButton alloc] initWithFrame:capsRow] autorelease];
    [_shiftFollowsCapsLock setButtonType:NSSwitchButton];
    [_shiftFollowsCapsLock setTitle:LFLSTR(@"Use Caps Lock for Shift-letter case")];
    [_shiftFollowsCapsLock setTarget:self];
    [_shiftFollowsCapsLock setAction:@selector(writePreference:)];
    [container addSubview:_shiftFollowsCapsLock];

    shiftRow.origin.y += 78.0;
    _useShiftToggleInputMode = [[[NSButton alloc] initWithFrame:shiftRow] autorelease];
    [_useShiftToggleInputMode setButtonType:NSSwitchButton];
    [_useShiftToggleInputMode setFont:[NSFont systemFontOfSize:[NSFont systemFontSize]]];
    [_useShiftToggleInputMode setTitle:LFLSTR(@"Tap Shift to switch Chinese/English")];
    [_useShiftToggleInputMode setToolTip:LFLSTR(@"Release Shift within the selected time to switch input mode. Combining it with another key cancels switching. Unlimited allows any hold duration.")];
    [_useShiftToggleInputMode setTarget:self];
    [_useShiftToggleInputMode setAction:@selector(writePreference:)];
    [container addSubview:_useShiftToggleInputMode];
    NSRect popupColumn = [_soundListPopUpButton frame];
    NSTextField *timeLabel = [[[NSTextField alloc] initWithFrame:
        NSMakeRect(popupColumn.origin.x, row.origin.y + 52.0,
            NSWidth([container bounds]) - popupColumn.origin.x - 16.0, 18.0)] autorelease];
    [timeLabel setBezeled:NO]; [timeLabel setDrawsBackground:NO];
    [timeLabel setEditable:NO]; [timeLabel setSelectable:NO];
    [timeLabel setAlignment:NSLeftTextAlignment];
    [timeLabel setFont:[NSFont systemFontOfSize:[NSFont systemFontSize]]];
    [timeLabel setStringValue:LFLSTR(@"Shift time limit:")];
    [container addSubview:timeLabel];
    _shiftToggleTimePopUpButton = [[[NSPopUpButton alloc] initWithFrame:
        NSMakeRect(popupColumn.origin.x, row.origin.y + 22.0, popupColumn.size.width, 26.0)
        pullsDown:NO] autorelease];
    NSArray *timeoutValues = @[@"300", @"500", @"1000", @"5000", @"unlimited"];
    NSArray *timeoutTitles = @[LFLSTR(@"0.3 seconds (Default)"), LFLSTR(@"0.5 seconds"),
        LFLSTR(@"1 second"), LFLSTR(@"5 seconds"), LFLSTR(@"Unlimited")];
    for (NSUInteger i = 0; i < [timeoutValues count]; ++i) {
        [_shiftToggleTimePopUpButton addItemWithTitle:[timeoutTitles objectAtIndex:i]];
        [[_shiftToggleTimePopUpButton itemAtIndex:i] setRepresentedObject:[timeoutValues objectAtIndex:i]];
    }
    [_shiftToggleTimePopUpButton setTarget:self];
    [_shiftToggleTimePopUpButton setAction:@selector(writePreference:)];
    [_shiftToggleTimePopUpButton setToolTip:LFLSTR(@"Release Shift within the selected time to switch input mode. Combining it with another key cancels switching. Unlimited allows any hold duration.")];
    [container addSubview:_shiftToggleTimePopUpButton];
    // Reuse the localized NIB's control column instead of introducing a
    // separate label width that pushes only the new controls to the right.
    NSRect controlColumn = [_soundListPopUpButton frame];
    NSTextField *label = [[[NSTextField alloc] initWithFrame:
        NSMakeRect(17.0, row.origin.y, controlColumn.origin.x - 27.0, 18.0)] autorelease];
    [label setBezeled:NO]; [label setDrawsBackground:NO];
    [label setEditable:NO]; [label setSelectable:NO];
    [label setAlignment:NSRightTextAlignment];
    [label setFont:[NSFont systemFontOfSize:[NSFont systemFontSize]]];
    [label setStringValue:LFLSTR(@"Startup input mode:")];
    [container addSubview:label];
    _defaultInputModePopUpButton = [[[NSPopUpButton alloc] initWithFrame:
        NSMakeRect(controlColumn.origin.x, row.origin.y - 4.0,
            controlColumn.size.width, 26.0) pullsDown:NO] autorelease];
    [_defaultInputModePopUpButton addItemsWithTitles:@[LFLSTR(@"Chinese"), LFLSTR(@"English")]];
    [[_defaultInputModePopUpButton itemAtIndex:0] setRepresentedObject:@"Chinese"];
    [[_defaultInputModePopUpButton itemAtIndex:1] setRepresentedObject:@"English"];
    [_defaultInputModePopUpButton setTarget:self];
    [_defaultInputModePopUpButton setAction:@selector(writePreference:)];
    [container addSubview:_defaultInputModePopUpButton];
}

- (void)dealloc
{
    [[NSNotificationCenter defaultCenter] removeObserver:self];
    [_updateServiceQueue cancelAllOperations]; [_updateServiceQueue release];
    if (_sound) {
        if ([_sound isPlaying]) 
			[_sound stop];
    }
	[_sound release];
	[_customSoundFilePath release];
	[_preferenceFilePath release];
	[_takaoDictionary release];
	[_keyboardLayoutIdentifierArray release];
	[_inputMethods release];
	[super dealloc];
}

#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)
- (void)setKeyboardLayoutUI
{
	_keyboardLayoutIdentifierArray = [[NSMutableArray alloc] init];
	NSString *keyboardLayout = [_takaoDictionary valueForKey:@"KeyboardLayout"];	
	NSMenu *menu = [[[NSMenu alloc] initWithTitle:@"menu"] autorelease];	
	CFArrayRef list = TISCreateInputSourceList(NULL, true);	
	
	int i = 0;
	int selectedIndex = -1;
	int indexOfEnUS = 0;
	for (i = 0; i < CFArrayGetCount(list); i++) {		
		TISInputSourceRef source = (TISInputSourceRef)CFArrayGetValueAtIndex(list, i);
		
		CFStringRef type = TISGetInputSourceProperty(source, kTISPropertyInputSourceType);		
		if (CFStringCompare(type, kTISTypeKeyboardLayout, kCFCompareEqualTo)) {
			CFRelease(type);
			continue;
		}

		IconRef icon = TISGetInputSourceProperty(source, kTISPropertyIconRef);
		NSImage *iconImage = [self _smallIconForKeyboardLayout:[[[NSImage alloc] initWithIconRef:icon] autorelease]];
		
		CFStringRef sourceName = TISGetInputSourceProperty(source, kTISPropertyLocalizedName);
		NSString *sourceNameString = (NSString *)sourceName;
		
		NSMenuItem *menuItem = [[NSMenuItem alloc] initWithTitle:sourceNameString action:nil keyEquivalent:@""];		
		[menuItem setImage:iconImage];		
		
		CFStringRef sourceId = TISGetInputSourceProperty(source, kTISPropertyInputSourceID);
		NSString *sourceIdString = (NSString *)sourceId;
		if ([sourceIdString isEqualToString:@"com.apple.keylayout.US"])
			indexOfEnUS = (int)[_keyboardLayoutIdentifierArray count];

		if ([sourceIdString isEqualToString:keyboardLayout])
			selectedIndex = (int)[_keyboardLayoutIdentifierArray count];

		[_keyboardLayoutIdentifierArray addObject:sourceIdString];
		[menu addItem:menuItem];
		
		CFRelease(type);
		CFRelease(sourceName);		
		CFRelease(sourceId);
		ReleaseIconRef(icon);		
		CFRelease(source);		
	}
	[_keyboardLayoutPopUpButton setMenu:menu];
	
	if (selectedIndex < 0) {
		selectedIndex = indexOfEnUS;
		[_takaoDictionary setValue:@"com.apple.keylayout.US" forKey:@"KeyboardLayout"];		
	}
	[_keyboardLayoutPopUpButton selectItemAtIndex:selectedIndex];
}
#endif

- (void)setSoundUI
{
	NSArray *aiffFiles = [self _enumeratePath:@"/System/Library/Sounds" withExtension:@".aiff"];
    [_soundListPopUpButton removeAllItems];
    [_soundListPopUpButton addItemWithTitle:LFLSTR(@"Default")];
	NSEnumerator *e = [aiffFiles objectEnumerator];
	NSString *filePath;
	while (filePath = [e nextObject]) {
        [_soundListPopUpButton addItemWithTitle:[[filePath lastPathComponent] stringByDeletingPathExtension]];
    }
	NSString *soundFilePath = [_takaoDictionary valueForKey:@"SoundFilename"];
	if ([soundFilePath length]) {
		if ([soundFilePath isEqualToString:@"Default"]) {
			[_soundListPopUpButton selectItemAtIndex:0];
		}
		else {
			if ([soundFilePath hasPrefix:@"/System/Library/Sounds"]) {
				NSString *soundFilename = [[soundFilePath lastPathComponent] stringByDeletingPathExtension];
				[_soundListPopUpButton selectItemWithTitle:soundFilename];
			}
		}
        if (![_soundListPopUpButton selectedItem]) {
			if (![[NSFileManager defaultManager] fileExistsAtPath:soundFilePath]){
				[_soundListPopUpButton selectItemAtIndex:0];
			}
			else {
				NSString *title = [NSString stringWithFormat:@"%@ (%@)", LFLSTR(@"Customized..."), [self _shortenedFilename:[soundFilePath lastPathComponent] maxLength:20]];	
				[_soundListPopUpButton addItemWithTitle:title];
				[_soundListPopUpButton selectItem:[_soundListPopUpButton lastItem]];
				LFRetainAssign(_customSoundFilePath, soundFilePath);
			}
        } 
		else {
			[_soundListPopUpButton addItemWithTitle:LFLSTR(@"Customized...")];
		}
	}
}

- (void)setUI
{
	if ([[_takaoDictionary valueForKey:@"ShouldPlaySoundOnTypingError"] isEqualToString:@"true"]) 
		[_soundCheckBox setIntValue:1];
	else
		[_soundCheckBox setIntValue:0];
	
	// The old default-true flag is NOT consent for a newly enabled network feature.
	[_useUpdateCheckBox setIntValue:0];
	[_useUpdateCheckBox setEnabled:NO];
	[_useUpdateCheckBox setTitle:@"每週檢查新版並通知（不預先下載）"];
	[_useUpdateCheckBox setToolTip:@"上次檢查已滿 7 天時，啟動 10 分鐘後檢查；之後每 7 天一次，保留上次嘗試紀錄。"];
	[self requestUpdateConsent:nil];
	
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)	
	if ([[_takaoDictionary valueForKey:@"ToggleInputMethodWithControlBackslash"] isEqualToString:@"true"])
		[_useCtrlBackSlashToggleInputMethod setIntValue:1];
	else
		[_useCtrlBackSlashToggleInputMethod setIntValue:0];	
#else
	[_useCtrlBackSlashToggleInputMethod setHidden:YES];
//	[_useCtrlBackSlashToggleInputMethod setEnabled:NO];
//	NSString *title = [_useCtrlBackSlashToggleInputMethod title];
//	[_useCtrlBackSlashToggleInputMethod setTitle:[NSString stringWithFormat:@"%@ (10.5 only)", title]];
#endif
	
	if ([[_takaoDictionary valueForKey:@"OneDimensionalCandidatePanelStyle"] isEqualToString:@"horizontal"])
		[_candidateWindowStyleMatrix selectCellAtRow:0 column:1];
	else
		[_candidateWindowStyleMatrix selectCellAtRow:0 column:0];		

	NSString *candidateWindowScale = CVNormalizedCandidateWindowScale(
		[_takaoDictionary valueForKey:@"CandidateWindowScalePercent"]);
	NSMenuItem *scaleItem = nil;
	NSEnumerator *scaleItems = [[_candidateWindowScalePopUpButton itemArray] objectEnumerator];
	NSMenuItem *item;
	while (item = [scaleItems nextObject]) {
		if ([[item representedObject] isEqualToString:candidateWindowScale]) {
			scaleItem = item;
			break;
		}
	}
	[_candidateWindowScalePopUpButton selectItem:scaleItem ? scaleItem :
		[[_candidateWindowScalePopUpButton menu] itemAtIndex:0]];
	
    [_useKeypadSelection setIntValue:[[_takaoDictionary valueForKey:@"UseKeypadForCandidateSelection"] isEqualToString:@"true"]];
    [_ignoreCapsLockInChinese setIntValue:[[_takaoDictionary valueForKey:@"IgnoreCapsLockInChinese"] isEqualToString:@"true"]];
    [_shiftFollowsCapsLock setIntValue:[[_takaoDictionary valueForKey:@"ShiftFollowsCapsLock"] isEqualToString:@"true"]];
    [_shiftFollowsCapsLock setEnabled:[_ignoreCapsLockInChinese intValue] != 0];
    [_useShiftToggleInputMode setIntValue:![[_takaoDictionary valueForKey:@"ToggleInputModeWithShift"] isEqualToString:@"false"]];
    NSArray *shiftTimeouts = @[@"300", @"500", @"1000", @"5000", @"unlimited"];
    NSUInteger timeoutIndex = [shiftTimeouts indexOfObject:[_takaoDictionary valueForKey:@"ShiftToggleTimeoutMilliseconds"]];
    [_shiftToggleTimePopUpButton selectItemAtIndex:timeoutIndex == NSNotFound ? 0 : timeoutIndex];
    [_shiftToggleTimePopUpButton setEnabled:[_useShiftToggleInputMode intValue] != 0];
    [_defaultInputModePopUpButton selectItemAtIndex:[[_takaoDictionary valueForKey:@"DefaultInputMode"] isEqualToString:@"English"] ? 1 : 0];
	[self setSoundUI];
#if (MAC_OS_X_VERSION_MAX_ALLOWED >= MAC_OS_X_VERSION_10_5)	
	[self setKeyboardLayoutUI];	
#endif
	[_highlightColorPopUpButton setColorSelection:[_takaoDictionary valueForKey:@"HighlightColor"]];
}


- (void)_addToModuleArrayWithIdentifer:(NSString *)identifer localizedName:(NSString *)name
{
	NSMutableDictionary *dictionary = [NSMutableDictionary dictionaryWithObjectsAndKeys:identifer, @"identifer", name, @"name", nil];	
	NSArray *array = [_takaoDictionary objectForKey:@"ModulesSuppressedFromUI"];
	BOOL enabled = YES;
	
	NSEnumerator *enumerator = [array objectEnumerator];
	NSString *moduleName = nil;
	while (moduleName = [enumerator nextObject]) {
		if ([moduleName isEqualToString:identifer]) {
			enabled = NO;
			break;
		}
	}
	
	[dictionary setObject:[NSNumber numberWithBool:enabled] forKey:@"enabled"];
	[_inputMethods addObject:dictionary];
}
- (void)setInputMethods:(NSArray *)modules
{
	[self awakeFromNib];

	if (!_inputMethods) {
		_inputMethods = [[NSMutableArray alloc] init];
	}
	else {
		[_inputMethods removeAllObjects];
	}
	[self _addToModuleArrayWithIdentifer:@"SmartMandarin" localizedName:LFLSTR(@"Smart Phonetic")];
	[self _addToModuleArrayWithIdentifer:@"TraditionalMandarin" localizedName:LFLSTR(@"Traditional Phonetic")];
	[self _addToModuleArrayWithIdentifer:@"Generic-cj-cin" localizedName:LFLSTR(@"Cangjie")];
	[self _addToModuleArrayWithIdentifer:@"Generic-simplex-cin" localizedName:LFLSTR(@"Simplex")];	
	
	NSEnumerator *moduleEnumeartor = [modules objectEnumerator];
	NSArray *itemArray = nil;
	while (itemArray = [moduleEnumeartor nextObject]) {
		NSString *identifier = [itemArray objectAtIndex:0];
		NSString *localizedName = [itemArray objectAtIndex:1];
		[self _addToModuleArrayWithIdentifer:identifier localizedName:localizedName];		
	}

	[_moduleListTableView setDataSource:self];
	[_moduleListTableView setDelegate:self];
	[_moduleListTableView reloadData];
}
- (void)awakeFromNib
{	
	if (_init)
		return;
	_init = YES;
	
	_takaoDictionary = [[NSMutableDictionary alloc] init];

	[_takaoDictionary setValue:@"true" forKey:@"ShouldPlaySoundOnTypingError"];
	[_takaoDictionary setValue:@"Default" forKey:@"SoundFilename"];	
	[_takaoDictionary setValue:@"true" forKey:@"ShouldCheckUpdateOnLaunch"];
	[_takaoDictionary setValue:@"Default" forKey:@"HighlightColor"];	
	[_takaoDictionary setValue:@"com.apple.keylayout.US" forKey:@"KeyboardLayout"];
	[_takaoDictionary setValue:[NSArray array] forKey:@"ModulesSuppressedFromUI"];
	[_takaoDictionary setValue:@"vertical" forKey:@"OneDimensionalCandidatePanelStyle"];
	[_takaoDictionary setValue:@"system" forKey:@"CandidateWindowScalePercent"];
	[_takaoDictionary setValue:@"true" forKey:@"ToggleInputMethodWithControlBackslash"];
    [_takaoDictionary setValue:@"true" forKey:@"ToggleInputModeWithShift"];
    [_takaoDictionary setValue:@"300" forKey:@"ShiftToggleTimeoutMilliseconds"];
    [_takaoDictionary setValue:@"Chinese" forKey:@"DefaultInputMode"];

	[self setCandidateWindowScaleUI];
    [self setShiftToggleUI];

	LFRetainAssign(_preferenceFilePath, [TakaoHelper plistFilePath:PLIST_GLOBAL_FILENAME]);

	_sound = nil;
	_customSoundFilePath = nil;
	
	NSData *data = [NSData dataWithContentsOfFile:_preferenceFilePath options:0 error:nil];
	if (data) {
		NSPropertyListFormat format;	
		NSString *errorString = nil;		
		NSMutableDictionary *d = [NSPropertyListSerialization propertyListFromData:data mutabilityOption:NSPropertyListImmutable format: &format errorDescription:&errorString];
		if (d)
			[_takaoDictionary addEntriesFromDictionary:d];
	} 
	
	[self setUI];
	[self writePreference:self];
}


#pragma mark Write Preferece file

- (void)updateDictionary
{
    [_takaoDictionary setValue:[[_shiftToggleTimePopUpButton selectedItem] representedObject] forKey:@"ShiftToggleTimeoutMilliseconds"];
    [_shiftToggleTimePopUpButton setEnabled:[_useShiftToggleInputMode intValue] != 0];
    [_takaoDictionary setValue:[_useKeypadSelection intValue] ? @"true" : @"false" forKey:@"UseKeypadForCandidateSelection"];
    [_takaoDictionary setValue:[_ignoreCapsLockInChinese intValue] ? @"true" : @"false" forKey:@"IgnoreCapsLockInChinese"];
    [_takaoDictionary setValue:[_shiftFollowsCapsLock intValue] ? @"true" : @"false" forKey:@"ShiftFollowsCapsLock"];
    [_shiftFollowsCapsLock setEnabled:[_ignoreCapsLockInChinese intValue] != 0];
    [_takaoDictionary setValue:[[_defaultInputModePopUpButton selectedItem] representedObject]
        forKey:@"DefaultInputMode"];
    [_takaoDictionary setValue:[_useShiftToggleInputMode intValue] ? @"true" : @"false"
        forKey:@"ToggleInputModeWithShift"];
	if ([_soundCheckBox intValue])
		[_takaoDictionary setValue:@"true" forKey:@"ShouldPlaySoundOnTypingError"];
	else
		[_takaoDictionary setValue:@"false" forKey:@"ShouldPlaySoundOnTypingError"];	
	
	if ([_useUpdateCheckBox intValue])
		[_takaoDictionary setValue:@"true" forKey:@"ShouldCheckUpdateOnLaunch"];
	else
		[_takaoDictionary setValue:@"false" forKey:@"ShouldCheckUpdateOnLaunch"];
	
	if ([_useCtrlBackSlashToggleInputMethod intValue]) 
		[_takaoDictionary setValue:@"true" forKey:@"ToggleInputMethodWithControlBackslash"];
	else
		[_takaoDictionary setValue:@"false" forKey:@"ToggleInputMethodWithControlBackslash"];	
	
	if ([_candidateWindowStyleMatrix selectedColumn] == 1)
		[_takaoDictionary setValue:@"horizontal" forKey:@"OneDimensionalCandidatePanelStyle"];
	else
		[_takaoDictionary setValue:@"vertical" forKey:@"OneDimensionalCandidatePanelStyle"];

	NSString *candidateWindowScale = [[_candidateWindowScalePopUpButton selectedItem] representedObject];
	[_takaoDictionary setValue:candidateWindowScale ? candidateWindowScale : @"system"
		forKey:@"CandidateWindowScalePercent"];
}
- (void)doWrite
{
	NSData *currentData = [NSData dataWithContentsOfFile:_preferenceFilePath options:0 error:nil];
	if (currentData) {
		NSPropertyListFormat format;	
		NSString *errorString = nil;		
		NSMutableDictionary *d = [NSPropertyListSerialization propertyListFromData:currentData mutabilityOption:NSPropertyListImmutable format: &format errorDescription:&errorString];
		if (d) {
			id ActivatedOutputFilters = [d valueForKey:@"ActivatedOutputFilters"];
			if (ActivatedOutputFilters)
				[_takaoDictionary setValue:ActivatedOutputFilters forKey:@"ActivatedOutputFilters"];
			
			id ActivatedAroundFilters = [d valueForKey:@"ActivatedAroundFilters"];
			if (ActivatedAroundFilters)
				[_takaoDictionary setValue:ActivatedAroundFilters forKey:@"ActivatedAroundFilters"];
			
			id PrimaryInputMethod = [d valueForKey:@"PrimaryInputMethod"];
			if (PrimaryInputMethod)
				[_takaoDictionary setValue:PrimaryInputMethod forKey:@"PrimaryInputMethod"];
		}
	} 	
	
    NSString *errorString = nil;	
    NSData *data = [NSPropertyListSerialization dataFromPropertyList:_takaoDictionary format:NSPropertyListXMLFormat_v1_0 errorDescription:&errorString];

    if (errorString) {
        [errorString release];
	}
	
    if (data) {
        [data writeToFile:_preferenceFilePath atomically:YES];
	}
}

#pragma mark Interface Builder actions

- (IBAction)writePreference:(id)sender
{
	if (sender == _useUpdateCheckBox) {
		[self requestUpdateConsent:@([_useUpdateCheckBox intValue] != 0)];
	}
	[self updateDictionary];
	[self doWrite];
}

- (void)requestUpdateConsent:(NSNumber *)enabled
{
	if (_updateServiceStopped) return;
	if (!_updateServiceQueue) {
		_updateServiceQueue = [[NSOperationQueue alloc] init];
		[_updateServiceQueue setMaxConcurrentOperationCount:1];
		[[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(stopUpdateConsent:)
			name:NSWindowWillCloseNotification object:nil];
	}
	NSUInteger generation = ++_updateServiceGeneration;
	[_useUpdateCheckBox setEnabled:NO];
	NSButton *button = _useUpdateCheckBox; // The copied block retains the view through completion.
	[_updateServiceQueue addOperationWithBlock:^{
		@autoreleasepool {
			NSConnection *connection = nil;
			NSDictionary *status = nil;
			@try {
				connection = [NSConnection connectionWithRegisteredName:OPENVANILLA_DO_CONNECTION_NAME host:nil];
				[connection setRequestTimeout:2]; [connection setReplyTimeout:2];
				id service = [connection rootProxy];
				[service setProtocolForProxy:@protocol(OpenVanillaService)];
				if (enabled) [service setAutomaticDesktopUpdates:[enabled boolValue]];
				NSDictionary *remote = [service desktopUpdateStatus];
				if (remote) status = [[NSDictionary alloc] initWithDictionary:remote copyItems:YES];
			} @catch (NSException *exception) { /* Old or unresponsive IMK leaves the control disabled. */ }
			@finally { [connection invalidate]; }
			[[NSOperationQueue mainQueue] addOperationWithBlock:^{
				if (!_updateServiceStopped && generation == _updateServiceGeneration) {
					[button setEnabled:[status[@"configured"] boolValue]];
					[button setIntValue:[status[@"automatic"] boolValue]];
				}
			}];
			[status release];
		}
	}];
}

- (void)stopUpdateConsent:(NSNotification *)notification
{
	if ([notification object] != [_useUpdateCheckBox window]) return;
	_updateServiceStopped = YES; _updateServiceGeneration++;
	[_updateServiceQueue cancelAllOperations];
}
- (IBAction)testSound:(id)sender
{
    if (_sound) {
        if ([_sound isPlaying]) 
			[_sound stop];
    }	
	if ([[_soundListPopUpButton objectValue] intValue] == 0) {
		NSBeep();
		return;
	} 
    if (_sound) {
        [_sound release];
        _sound = nil;
    }
	if ([[_soundListPopUpButton objectValue] intValue] == ([[_soundListPopUpButton itemArray] count] -1)) {
		if ([_customSoundFilePath length]) {
			_sound = [[NSSound alloc] initWithContentsOfFile:_customSoundFilePath byReference:YES];
		}
	} 
	else {
		NSString *t = [_soundListPopUpButton titleOfSelectedItem];
		LFRetainAssign(_sound, [NSSound soundNamed:t]);
	}

    if (_sound) {
		[_sound setDelegate:self];		
		[_sound play];
		[_stopPlayiongButton setEnabled:YES];
	}
}
- (IBAction)changeSound:(id)sender
{
    if (_sound) {
        if ([_sound isPlaying]) 
			[_sound stop];
    }

	if ([[_soundListPopUpButton objectValue] intValue] == 0) {
		[_takaoDictionary setValue:@"Default" forKey:@"SoundFilename"];
		NSBeep();
		[self doWrite];		
		return;
	}

	NSString *t = [sender titleOfSelectedItem];
	if ([[_soundListPopUpButton objectValue] intValue] == ([[_soundListPopUpButton itemArray] count] -1)) {
        NSOpenPanel *openPanel = [NSOpenPanel openPanel];
		NSArray *filetypes = [NSArray arrayWithObjects:@"aiff", @"aif", @"aifc", @"wav", @"wave", @"snd", @"au", @"mp3", @"ulw", @"mp4", @"m4a", nil];
        [openPanel setAllowsMultipleSelection:FALSE];
		[openPanel setCanCreateDirectories:NO];
		[openPanel setMessage:LFLSTR(@"Please choose the audio clip which you want to use:")];
		[openPanel setTitle:LFLSTR(@"Choose Audio Clip...")];
		[openPanel setPrompt:LFLSTR(@"Choose")];
		if ([openPanel runModalForDirectory:nil file:nil types:filetypes] == NSOKButton) {
			NSString *soundFile = [[openPanel filenames] objectAtIndex:0];			
			if (![[NSFileManager defaultManager] fileExistsAtPath:soundFile]){
				[_soundListPopUpButton selectItemAtIndex:0];
				_customSoundFilePath = nil;
			}
			else {
				NSString *title = [NSString stringWithFormat:@"%@ (%@)", LFLSTR(@"Customized..."), [self _shortenedFilename:[soundFile lastPathComponent] maxLength:20]];	
				[[sender lastItem] setTitle:title];
				[_takaoDictionary setValue:soundFile forKey:@"SoundFilename"];	
				_customSoundFilePath= [soundFile retain];
			}
        }
        else {
            [sender selectItemWithTitle:LFLSTR(@"Default")];
			[[sender lastItem] setTitle:LFLSTR(@"Customized...")];
			_customSoundFilePath = nil;
        }
		if ([_customSoundFilePath length]) 
			_sound = [[NSSound alloc] initWithContentsOfFile:_customSoundFilePath byReference:YES];		
    }
	else {
		NSString *soundFilePath = [NSString stringWithFormat:@"/System/Library/Sounds/%@.aiff", t];
		[_takaoDictionary setValue:soundFilePath forKey:@"SoundFilename"];
		[[sender lastItem] setTitle:LFLSTR(@"Customized...")];	
		_sound = [[NSSound soundNamed:t] retain];			
	}

	[self doWrite];
	
    if (_sound) {
		[_sound setDelegate:self];		
		[_sound play];
		[_stopPlayiongButton setEnabled:YES];
	}
}
- (IBAction)stopSound:(id)sender
{
    if (_sound) {
        if ([_sound isPlaying]) 
			[_sound stop];
    }
	[_stopPlayiongButton setEnabled:NO];	
}
- (IBAction)setKeyboardLayout:(id)sender
{
	NSString *keyboardLayout = [_keyboardLayoutIdentifierArray objectAtIndex:[sender indexOfSelectedItem]];
	if (!keyboardLayout)
		return;
	[_takaoDictionary setValue:keyboardLayout forKey:@"KeyboardLayout"];
	[self doWrite];
}
- (IBAction)resetKeyboardLayout:(id)sender
{
	NSString *keyboardLayout = @"com.apple.keylayout.US";
	[_takaoDictionary setValue:keyboardLayout forKey:@"KeyboardLayout"];
	[_keyboardLayoutPopUpButton selectItemAtIndex:[_keyboardLayoutIdentifierArray indexOfObject:keyboardLayout]];
	[self doWrite];	
}
- (IBAction)setHighlightColor:(id)sender
{
	NSString *colorString = [sender colorString];
	[_takaoDictionary setValue:colorString forKey:@"HighlightColor"];	
	[self doWrite];
}

#pragma mark -
#pragma mark NSSound delegate

- (void)sound:(NSSound *)sound didFinishPlaying:(BOOL)finishedPlaying
{
	[_stopPlayiongButton setEnabled:NO];
}

#pragma mark NSTableView datasource and delegate
#if MAC_OS_X_VERSION_MAX_ALLOWED > MAC_OS_X_VERSION_10_4
- (NSInteger)numberOfRowsInTableView:(NSTableView *)aTableView
#else
- (int)numberOfRowsInTableView:(NSTableView *)aTableView
#endif

{
	return [_inputMethods count];
}

#if MAC_OS_X_VERSION_MAX_ALLOWED > MAC_OS_X_VERSION_10_4
- (id)tableView:(NSTableView *)aTableView objectValueForTableColumn:(NSTableColumn *)aTableColumn row:(NSInteger)rowIndex
#else
- (id)tableView:(NSTableView *)aTableView objectValueForTableColumn:(NSTableColumn *)aTableColumn row:(int)rowIndex
#endif

{
	NSDictionary *d = [_inputMethods objectAtIndex:rowIndex];
	if ([[aTableColumn identifier] isEqualToString:@"name"]) {
		return [d valueForKey:@"name"];
	}
	else if ([[aTableColumn identifier] isEqualToString:@"enabled"]) {
		return [d valueForKey:@"enabled"];
	}
	
	return nil;
}

#if MAC_OS_X_VERSION_MAX_ALLOWED > MAC_OS_X_VERSION_10_4
- (void)tableView:(NSTableView *)aTableView setObjectValue:(id)anObject forTableColumn:(NSTableColumn *)aTableColumn row:(NSInteger)rowIndex
#else
- (void)tableView:(NSTableView *)aTableView setObjectValue:(id)anObject forTableColumn:(NSTableColumn *)aTableColumn row:(int)rowIndex
#endif
{
	int suppressedCount = 0;
	if ([[aTableColumn identifier] isEqualToString:@"enabled"]) {
		NSDictionary *d = [_inputMethods objectAtIndex:rowIndex];
		[d setValue:anObject forKey:@"enabled"];
		NSEnumerator *enumerator = [_inputMethods objectEnumerator];
		while (d = [enumerator nextObject]) {
			if (![[d valueForKey:@"enabled"] boolValue]) {
				suppressedCount++;
			}
		}
		if (suppressedCount == [_inputMethods count]) {
			d = [_inputMethods objectAtIndex:rowIndex];
			[d setValue:[NSNumber numberWithBool:YES] forKey:@"enabled"];
			NSBeep();
		}			
	}
	
	NSMutableArray *a = [NSMutableArray array];
	NSEnumerator *enumerator = [_inputMethods objectEnumerator];
	NSDictionary *d = nil;
	
	while (d = [enumerator nextObject]) {
		if (![[d valueForKey:@"enabled"] boolValue]) {
			[a addObject:[d valueForKey:@"identifer"]];
		}
	}
		
	[_takaoDictionary setValue:a forKey:@"ModulesSuppressedFromUI"];	
	[self doWrite];
}

@end

#pragma mark -

@implementation TakaoColorPopUpButton

- (void)dealloc
{
	[_colorMenu release];
	[_colors release];
	[_initString release];
	[_customizedColorMenuItem release];
	[super dealloc];
}

- (NSImage *)imageForColor: (NSColor *)aColor
{
	NSImage *image = [[[NSImage alloc] initWithSize:NSMakeSize(30, 13)] autorelease];
	NSColor *fromColor = nil;
	NSColor *toColor = nil;
	
#if MAC_OS_X_VERSION_MAX_ALLOWED > MAC_OS_X_VERSION_10_4	
	fromColor = [aColor colorUsingColorSpace:[NSColorSpace genericRGBColorSpace]];

	float hue = [fromColor hueComponent];
	float saturation = [fromColor saturationComponent];
	float brightness = [fromColor brightnessComponent] / 3.0;
	toColor = [NSColor colorWithCalibratedHue:hue saturation:saturation brightness:brightness alpha:1.0];
#endif	
	
	[image lockFocus];	
#if MAC_OS_X_VERSION_MAX_ALLOWED > MAC_OS_X_VERSION_10_4
	NSGradient *g = [[[NSGradient alloc] initWithStartingColor:fromColor endingColor:toColor] autorelease];
	[g drawInRect:NSMakeRect(0, 0, [image size].width, [image size].height) angle:270.0]; 
#else	
	[aColor setFill];
	[NSBezierPath fillRect:NSMakeRect(0, 0, [image size].width, [image size].height)];
#endif
	[[NSColor separatorColor] setStroke];
	[NSBezierPath strokeRect:NSMakeRect(0, 0, [image size].width, [image size].height)];	
	[image unlockFocus];
	
	[image setFlipped:NO];
	return image;
}

- (void)awakeFromNib
{
    // this, because awakeFromNib's order is not guaranteed in Tiger, and if setColorSelection is called prior (so awakeFromNib is called there if we aren't yet properly "awaken"), we do this trick
    if (_colors) {
        return;
    }
    
	_colors = [[NSMutableArray alloc] init];
	_colorMenu = [[NSMenu alloc] initWithTitle:@"Colors"];	
	
	NSMenuItem *purpleItem = [[[NSMenuItem alloc] initWithTitle:LFLSTR(@"Purple") action:nil keyEquivalent:@""] autorelease];
	[purpleItem setImage:[self imageForColor:[NSColor purpleColor]]];
	NSMenuItem *greenItem = [[[NSMenuItem alloc] initWithTitle:LFLSTR(@"Green") action:nil keyEquivalent:@""] autorelease];
	NSColor *greenColor = [NSColor colorWithCalibratedRed:0.23 green:0.68 blue:0.12 alpha:1.00];
	[greenItem setImage:[self imageForColor:greenColor]];	
	NSMenuItem *yellowItem = [[[NSMenuItem alloc] initWithTitle:LFLSTR(@"Yellow") action:nil keyEquivalent:@""] autorelease];
	[yellowItem setImage:[self imageForColor:[NSColor yellowColor]]];
	NSMenuItem *redItem = [[[NSMenuItem alloc] initWithTitle:LFLSTR(@"Red") action:nil keyEquivalent:@""] autorelease];	
	NSColor *redColor = [NSColor colorWithCalibratedRed:0.75 green:0.00 blue:0.16 alpha:1.00];
	[redItem setImage:[self imageForColor:redColor]];
	
	[_colorMenu addItem:purpleItem];
	[_colorMenu addItem:greenItem];
	[_colorMenu addItem:yellowItem];	
	[_colorMenu addItem:redItem];
	[_colorMenu addItem:[NSMenuItem separatorItem]];
	
	[_colors addObject:@"Default"];
	[_colors addObject:@"Green"];
	[_colors addObject:@"Yellow"];	
	[_colors addObject:@"Red"];
	[_colors addObject:@""];
	[_colors addObject:@"1.000000 1.000000 1.000000"];
	
	_customizedColorMenuItem = [[NSMenuItem alloc] init];	
	[_customizedColorMenuItem setTitle:LFLSTR(@"Customized...")];
	[_customizedColorMenuItem setTarget:self];
	[_customizedColorMenuItem setImage:[self imageForColor:[NSColor whiteColor]]];	
	[_customizedColorMenuItem setAction:@selector(customize:)];
	
	[_colorMenu addItem:_customizedColorMenuItem];
	[self setMenu:_colorMenu];
	
	if (_initString) {
		[self setColorSelection:_initString];
	}
}

- (IBAction)customize:(id)sender
{
	[[NSColorPanel sharedColorPanel] orderFront:self];
	[[NSColorPanel sharedColorPanel] setTarget:self];
	[[NSColorPanel sharedColorPanel] setAction:@selector(changeCustomizedColorFromColorPicker:)];
	
	if (_controller) {
		[_controller setHighlightColor:self];
	}
}
- (void)changeCustomizedColorFromColorPicker:(id)sender
{
	NSColor *color = [[NSColorPanel sharedColorPanel] color];	
	[_customizedColorMenuItem setImage:[self imageForColor:color]];
	[self selectItem:_customizedColorMenuItem];
	
	NSString *newString = [NSString stringByColor:color];
	[_colors replaceObjectAtIndex:([_colors count] -1) withObject:newString];
	
	if (_controller) {
		[_controller setHighlightColor:self];
	}	
}
- (NSString *)colorString
{
	int index = [self indexOfSelectedItem];
	return [_colors objectAtIndex:index];
}
- (void)setColorSelection:(NSString *)aString
{
    if (![[self itemArray] count]) {
        [self awakeFromNib];
    }

	LFRetainAssign(_initString, aString);
	
	if ([_initString isEqualToString:@"Default"] || [_initString isEqualToString:@"Purple"]) {
		[self selectItemAtIndex:0];
	}
	else if ([_initString isEqualToString:@"Green"]) {
		[self selectItemAtIndex:1];		
	}
	else if ([_initString isEqualToString:@"Yellow"]) {
		[self selectItemAtIndex:2];
	}
	else if ([_initString isEqualToString:@"Red"]) {
		[self selectItemAtIndex:3];
	}
	else {
		NSColor *customColor = [_initString colorByString];
		if (!customColor) {
			[self selectItemAtIndex:0];
		}
		else {
			[self selectItem:_customizedColorMenuItem];
			[_customizedColorMenuItem setImage:[self imageForColor:customColor]];
			if (_colors) {
				[_colors replaceObjectAtIndex:([_colors count] -1) withObject:_initString];
			}
		}
	}		
}


@end
