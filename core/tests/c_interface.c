/* Uses the core from C the way the app does, through the header and the static library. */
#include <stdio.h>
#include <string.h>

#include "maximus_core.h"

static int failures = 0;

static void expect(maximus_core *core, const char *event, uint64_t now, const char *wanted, const char *banned) {
    char *effects = maximus_core_handle(core, event, now);
    int ok = effects != NULL && strstr(effects, wanted) != NULL && (banned == NULL || strstr(effects, banned) == NULL);
    if (!ok) {
        fprintf(stderr, "event %s gave %s\n", event == NULL ? "NULL" : event, effects == NULL ? "NULL" : effects);
        failures++;
    }
    maximus_string_free(effects);
}

int main(void) {
    const char *task = "{\"event\":\"task\",\"message\":{\"v\":1,\"epoch\":1,\"task\":\"t\",\"rev\":1,\"ask\":1,"
                       "\"state\":\"working\",\"title\":\"Chart\"}}";
    const char *action = "{\"event\":\"action\",\"message\":{\"v\":1,\"epoch\":1,\"task\":\"t\",\"rev\":1,\"ask\":1,\"id\":\"a\","
                         "\"frame\":1,\"display\":1,\"kind\":\"click\",\"x\":5,\"y\":5,\"target\":{\"label\":\"Bar\"}}}";
    const char *seen = "{\"event\":\"target_checked\",\"id\":\"a\",\"check\":1,\"found\":true,\"element\":\"one\",\"label\":\"Bar\","
                       "\"role\":\"button\",\"secure\":false,\"app\":\"Numbers\"}";

    maximus_core *core = maximus_core_new("{\"edit_wait_ms\":300}");
    expect(core, "{\"event\":\"typed\",\"text\":\"please\"}", 0, "maximus.typed", "perform");
    expect(core, task, 0, "\"working\"", NULL);
    expect(core, action, 1, "check_target", "perform");
    expect(core, seen, 2, "perform", NULL);
    expect(core, "{\"event\":\"stop\"}", 3, "release_all", "perform");
    expect(core, "not json", 4, "[]", "effect");
    expect(core, "\xff\xfe", 5, "[]", "effect");
    expect(core, NULL, 6, "[]", "effect");
    expect(NULL, task, 7, "[]", "effect");
    maximus_core_free(core);

    core = maximus_core_new(NULL);
    expect(core, task, 0, "\"epoch\"", "\"working\"");
    maximus_core_free(core);
    maximus_core_free(NULL);
    maximus_string_free(NULL);

    if (failures == 0) puts("c interface: ok");
    return failures == 0 ? 0 : 1;
}
