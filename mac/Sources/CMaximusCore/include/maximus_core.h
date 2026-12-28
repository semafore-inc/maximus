// The C interface from contract/README.md. The library is written in Rust, in core/.
#ifndef MAXIMUS_CORE_H
#define MAXIMUS_CORE_H

#include <stdint.h>

typedef struct maximus_core maximus_core;

maximus_core *maximus_core_new(const char *settings_json);
// Returns a JSON array of effects. Free it with maximus_string_free.
char *maximus_core_handle(maximus_core *core, const char *event_json, uint64_t now_ms);
void maximus_string_free(char *s);
void maximus_core_free(maximus_core *core);
// The version of this core and the commit that it was built from. Never NULL, and not to be freed.
const char *maximus_core_revision(void);

#endif
