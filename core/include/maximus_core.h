/*
 * The Maximus core: decides what may run on the person's computer.
 *
 * Events and effects are JSON in UTF-8. They are described in contract/README.md.
 *
 * Threads: a core has no locks. Use each one from a single thread or a serial queue.
 * Failure: no call throws, exits or returns null. If a core ever fails inside, it answers that event and every later
 * one with release_all, capture off, and a bar whose state is "failed", and allows nothing more. Only a failed core uses
 * that state. Hide approvals and drawings, and offer a restart with a new core and a new connection.
 */
#ifndef MAXIMUS_CORE_H
#define MAXIMUS_CORE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct maximus_core maximus_core;

/* Creates a core. NULL or unreadable settings leave the defaults in place. Free it with maximus_core_free. */
maximus_core *maximus_core_new(const char *settings_json);

/*
 * Gives the core one event and the time, and returns a JSON array of effects to carry out in order.
 * now_ms must come from a clock that never goes back, such as the time since the computer started.
 * An event that cannot be read, or is longer than 4 MiB, changes nothing and returns "[]".
 * Free the result with maximus_string_free, not with free().
 */
char *maximus_core_handle(maximus_core *core, const char *event_json, uint64_t now_ms);

/* Frees a string from maximus_core_handle. NULL is fine. */
void maximus_string_free(char *s);

/*
 * The version of this core and the commit that it was built from, such as "0.1.0 (def305f1c2ab)", with "+changes"
 * after the commit if the source differed from it, or "0.1.0 (revision unknown)". Never NULL. Do not free it.
 */
const char *maximus_core_revision(void);

/* Frees a core. NULL is fine. */
void maximus_core_free(maximus_core *core);

#ifdef __cplusplus
}
#endif

#endif
