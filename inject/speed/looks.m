// Spares a look at the screen (a test's `exists`, a tap finding its button) work that changes nothing in the answer. The look
// runs inside the app, on its main thread, and a third of it was these two:
//   - XCTest writes a debug line, every element's description in it, for each value it reads, and only then asks whether
//     anyone listens.
//   - A navigation bar goes through all the views under it again each time it is asked for one of its elements.
// Off together with conformances.c.
#import <Foundation/Foundation.h>
#import <dlfcn.h>
#import <objc/runtime.h>

extern void slim_unfit(const char *what);
extern Method slim_method(Class class, const char *name, const char *types);   // quiet.m

static uintptr_t logging, loggingEnd;   // where XCTest's logging function begins, and the one that follows it
static void *(*format)(id, SEL, NSString *, va_list);   // void *: what an init returns is its caller's to release

static NSArray *(*elements)(id, SEL);
static NSMapTable *listed;   // each bar's elements, until the main thread comes round again: nothing can change before
static NSArray *elementsOnce(id bar, SEL _cmd) {
  if (!NSThread.isMainThread) return elements(bar, _cmd);
  NSArray *known = [listed objectForKey:bar];
  if (known) return known;
  known = elements(bar, _cmd);
  if (!known) return nil;
  if (!listed) listed = [NSMapTable mapTableWithKeyOptions:NSPointerFunctionsStrongMemory | NSPointerFunctionsObjectPointerPersonality
                                              valueOptions:NSPointerFunctionsStrongMemory];
  if (!listed.count) CFRunLoopPerformBlock(CFRunLoopGetMain(), kCFRunLoopCommonModes, ^{ [listed removeAllObjects]; });
  [listed setObject:known forKey:bar];
  return known;
}

// Accessibility gives the bar its own answer when the first look comes, so that is when it can be replaced.
static void listOnce(void) {
  static bool done;
  Class bar = objc_getClass("UINavigationBar");
  Method method = class_getInstanceMethod(bar, @selector(accessibilityElements));
  if (done || !method || method == class_getInstanceMethod(objc_getClass("UIView"), @selector(accessibilityElements))) return;
  done = true;
  if (!slim_method(bar, "accessibilityElements", "@16@0:8")) return;
  elements = (void *)method_getImplementation(method);   // first: another thread may ask as soon as it is replaced
  method_setImplementation(method, (IMP)elementsOnce);
}

static void *formatUnlessLogging(id self, SEL _cmd, NSString *text, va_list values) {
  uintptr_t caller = (uintptr_t)__builtin_return_address(0);
  if (caller < logging || caller >= loggingEnd) return format(self, _cmd, text, values);
  static unsigned lines;   // a few hundred a look
  if (!elements && NSThread.isMainThread && lines++ % 256 == 0) listOnce();
  return (__bridge void *)@"";
}

// How many of the two are in place (the second only once there has been a look), for quiet.m and check.swift.
int slim_looks(void) { return (format != NULL) + (elements != NULL); }

// Does nothing until XCTest's library is in the app, and once it has been done.
void slim_quicken_looks(void) {
  static bool done;
  if (done) return;
  logging = (uintptr_t)dlsym(RTLD_DEFAULT, "_XCTASLog");
  loggingEnd = (uintptr_t)dlsym(RTLD_DEFAULT, "XCTASDebugLogger");
  if (!logging && !loggingEnd) return;
  done = true;
  if (!logging || loggingEnd <= logging || loggingEnd - logging > 0x400) return slim_unfit("XCTest's _XCTASLog");
  Class strings = object_getClass([NSString alloc]);
  SEL name = @selector(initWithFormat:arguments:);
  Method method = slim_method(strings, "initWithFormat:arguments:", "@32@0:8@16*24");
  if (!method) return;
  format = (void *)method_getImplementation(method);
  if (!class_addMethod(strings, name, (IMP)formatUnlessLogging, method_getTypeEncoding(method)))
    method_setImplementation(method, (IMP)formatUnlessLogging);
}
