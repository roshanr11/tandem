#include "Shortcuts.h"
#include <Carbon/Carbon.h>
#include <stdlib.h>

// Register the two exact controls with the OS. Passive NSEvent monitors
// cannot prevent their shortcuts from also acting in another app.
struct ATShortcut {
    EventHandlerRef listener;
    EventHotKeyRef key;
    EventHotKeyID id;
    ATShortcutHandler callback;
    void *context;
};

static OSStatus handleShortcut(EventHandlerCallRef next, EventRef event, void *data) {
    (void)next;
    ATShortcut *s = data;
    EventHotKeyID id;
    if (!s || GetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID,
                                NULL, sizeof id, NULL, &id) != noErr ||
        id.signature != s->id.signature || id.id != s->id.id) {
        return eventNotHandledErr;
    }
    s->callback(s->context);
    return noErr;
}

void ATUnregister(ATShortcut *s) {
    if (!s) return;
    if (s->key) UnregisterEventHotKey(s->key);
    if (s->listener) RemoveEventHandler(s->listener);
    free(s);
}

static ATShortcut *reserve(UInt32 key, UInt32 modifiers, void *context,
                           ATShortcutHandler callback) {
    static UInt32 serial;
    if (!context || !callback) return NULL;
    ATShortcut *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->context = context;
    s->callback = callback;
    s->id = (EventHotKeyID){0x41544348, ++serial};
    const EventTypeSpec spec = {kEventClassKeyboard, kEventHotKeyPressed};
    EventTargetRef app = GetApplicationEventTarget();
    if (InstallEventHandler(app, handleShortcut, 1, &spec, s, &s->listener) != noErr ||
        RegisterEventHotKey(key, modifiers, s->id, app, 0, &s->key) != noErr) {
        ATUnregister(s);
        return NULL;
    }
    return s;
}

ATShortcut *ATRegisterSummon(void *context, ATShortcutHandler handler) {
    return reserve(kVK_Space, controlKey | shiftKey, context, handler);
}

ATShortcut *ATRegisterStop(uint32_t key, void *context, ATShortcutHandler handler) {
    if (key != kVK_F8 && key != kVK_F13 && key != kVK_F18) return NULL;
    return reserve(key, 0, context, handler);
}
