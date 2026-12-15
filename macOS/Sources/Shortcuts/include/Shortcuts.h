#pragma once

#include <stdint.h>

typedef struct ATShortcut ATShortcut;
typedef void (*ATShortcutHandler)(void *context);

// Use on the application thread. These registrations do not monitor text.
ATShortcut *ATRegisterSummon(void *context, ATShortcutHandler handler);
ATShortcut *ATRegisterStop(uint32_t key, void *context, ATShortcutHandler handler);
void ATUnregister(ATShortcut *shortcut);
