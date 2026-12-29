// Stops work iOS does in the app under test for nobody: usage statistics about typing, Siri and Core ML that a simulator
// never sends anywhere (up to 9.9% of an app's CPU in a run of its UI tests). Built into the library ios-slim loads into the
// app under test; the app itself knows nothing of it. Off together with conformances.c.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <stdatomic.h>

static struct { const char *class, *method, *types; _Atomic bool done; } silent[] = {
  {"UITextInputSessionActionAnalytics", "q_setupDefaultAnalytics", "v16@0:8"},
  {"UITextInputSessionActionAnalytics", "q_addActionAndUpdate:", "v24@0:8@16"},
  {"UITextInputSessionActionAnalytics", "q_flushRecentActions", "v16@0:8"},
  {"UITextInputSessionActionAnalytics", "q_updateAnalyticsFromAccumulators", "v16@0:8"},
  {"UITextInputSessionActionAnalytics", "enumerateAnalytics:", "v24@0:8@?16"},
  {"UITextInputSessionActionAnalytics", "writeAnalytics", "v16@0:8"},
  {"AFAnalytics", "logEventWithType:machAbsoluteTime:context:contextNoCopy:", "v44@0:8q16Q24@32B40"},
  {"MLPredictionEvent", "maybeLogPredictionEvent:", "v24@0:8Q16"},
  {"TIAnalyticsServiceProviderImpl", "dispatchEventWithName:payload:", "v32@0:8@16@24"},
};
enum { count = sizeof silent / sizeof *silent };

void slim_quicken_looks(void);   // looks.m
int slim_looks(void);

// Says that a part doesn't fit this iOS or Xcode and stays out. The library has a better one (Swift); this is for check.sh.
__attribute__((weak)) void slim_unfit(const char *what) { fprintf(stderr, "speed: %s: missing here or changed; going on without that part\n", what); }

// The method, if it still takes and returns what it did when this was written: called any other way it would crash.
Method slim_method(Class class, const char *name, const char *types) {
  Method method = class_getInstanceMethod(class, sel_registerName(name));
  const char *now = method ? method_getTypeEncoding(method) : NULL;
  if (now && !strcmp(now, types)) return method;
  char what[200];
  snprintf(what, sizeof what, "%s %s", class_getName(class), name);
  slim_unfit(what);
  return NULL;
}

static void nothing(id self, SEL _cmd) {}

// A class is there once its library is, some only when a keyboard first comes up.
static void silence(void) {
  slim_quicken_looks();
  for (int i = 0; i < count; i++) {
    if (silent[i].done) continue;
    Class class = objc_getClass(silent[i].class);
    if (!class) continue;
    silent[i].done = true;
    Method method = slim_method(class, silent[i].method, silent[i].types);
    if (method) method_setImplementation(method, (IMP)nothing);
  }
}

// The runtime can't be asked about a class while it is telling us of a library: on the main thread's next turn.
static void libraryLoaded(const struct mach_header *image) {
  static _Atomic bool waiting;
  bool all = slim_looks() > 0;
  for (int i = 0; i < count; i++) all = all && silent[i].done;
  if (all || atomic_exchange(&waiting, true)) return;
  dispatch_async(dispatch_get_main_queue(), ^{ waiting = false; silence(); });
}

// How many of them are silenced, for check.swift.
int slim_silenced(void) {
  silence();
  int n = 0;
  for (int i = 0; i < count; i++) {
    Method method = class_getInstanceMethod(objc_getClass(silent[i].class), sel_registerName(silent[i].method));
    n += method && method_getImplementation(method) == (IMP)nothing;
  }
  return n == count ? n : -n;
}

__attribute__((constructor)) static void start(void) {
  const char *without = getenv("IOS_SLIM_WITHOUT");
  if (without && strstr(without, "speed")) return;
  silence();
  objc_addLoadImageFunc(libraryLoaded);
}
