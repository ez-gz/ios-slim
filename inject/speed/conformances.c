// Answers one question of the Swift runtime's faster in the simulator: does this type conform to this protocol? On a phone
// iOS has the answers worked out beforehand. A simulator doesn't, so for each new pair the runtime reads all conformances
// of the ~1,000 loaded libraries, 0.5-1.3 ms, yes or no. SwiftUI asks for every type a view is made of, and the runtime
// itself whenever it puts a generic type together.
//
// The runtime asks dyld first, which answers "this one", "certainly not" or "don't know", and reads everything only after a
// "don't know": all a simulator's dyld says about most. Here dyld gets a table of every conformance the libraries hold.
//
// Why the table's answer is the runtime's (ProtocolConformance.cpp, Metadata.cpp `equalContexts`): it compares protocols by
// address, and types by their descriptor's address when the descriptor says it is unique. For any other type, and a pair
// held twice, dyld is asked as before. Whether a conditional conformance's conditions hold is still for the runtime to say.
// `check.swift` compares the two over every type it can make. `--without speed` leaves it out, and ios-slim does so by
// itself until that check has passed with this iOS.
#include <dispatch/dispatch.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
#include <mach-o/loader.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern void slim_unfit(const char *what);
extern const void *swift_conformsToProtocol(const void *type, const void *protocol);
extern const void *swift_conformsToProtocol2(const void *type, const void *protocol);

// Private (mach-o/dyld_priv.h). In an iOS without one of them it is NULL here, and dyld skips its line in `swaps`.
typedef struct { uintptr_t kind; const void *value; } Answer;
enum { thisOne = 0, dontKnow = 2, certainlyNot = 3 };
#define MAYBE extern __attribute__((weak_import))
MAYBE Answer _dyld_find_protocol_conformance(const void *protocol, const void *type, const void *descriptor);
MAYBE const void *_dyld_get_shared_cache_range(size_t *length);
MAYBE bool dyld_shared_cache_some_image_overridden(void);

enum { KIND = 0, SUPERCLASS = 1, DATA = 4, DESCRIPTOR = 8 };   // words of a type's metadata; bit 1 of DATA: a class is Swift's
enum { aTuple = 0x301, aFunction = 0x302, firstAddress = 0x800 };   // its KIND; a class has an address there
enum { DESCRIPTOR_KIND = 0x1f, IS_UNIQUE = 0x40, aClass = 16, anEnum = 18 };   // its descriptor's flags; 17 is a struct

#define SLOTS (1u << 19)   // 4 MB
#define TWICE (1ull << 47)   // an address has 47 bits: this one, and the 16 above for a piece of the hash, are free
static _Atomic uint64_t slots[SLOTS];
static uint32_t held;
static _Atomic int state;
enum { notInUse, inUse, gaveUp };

static bool ready(void) { return atomic_load_explicit(&state, memory_order_acquire) == inUse; }
static bool leftOut(void) { const char *without = getenv("IOS_SLIM_WITHOUT"); return without && strstr(without, "speed"); }

static uint64_t mix(const void *protocol, const void *type) {
  uint64_t h = (uintptr_t)protocol * 0x9E3779B97F4A7C15ull ^ (uintptr_t)type;
  h = (h ^ (h >> 32)) * 0xD6E8FEB86659FD93ull;
  return h ^ (h >> 32);
}
static const void *relative(const int32_t *at) { return (const char *)at + *at; }
// A relative pointer whose last bit says that it leads to a pointer.
static const void *relativeMaybeIndirect(const int32_t *at) {
  const void *to = (const char *)at + (*at & ~1);
  return *at & 1 ? *(const void *const *)to : to;
}
// A conformance: protocol, type, witness table, flags.
static uint32_t kindOf(const int32_t *conformance) { return (uint32_t)conformance[3] >> 3 & 7; }
// Stands for every Objective-C class (and a type of a library that isn't there): a protocol that has one is held with it once.
static const char anObjCClass;
static const void *typeOf(const int32_t *conformance) {
  uint32_t kind = kindOf(conformance);
  const void *type = kind > 1 ? 0 : relative(conformance + 1);
  if (kind == 1) type = *(const void *const *)type;
  return type ? type : &anObjCClass;
}
// Where the pair is, or the empty slot where it would go. What a slot leads to stays: dyld never unloads a library with
// Swift in it, and the runtime relies on that too.
static _Atomic uint64_t *slot(const void *protocol, const void *type, uint64_t *found) {
  uint64_t hash = mix(protocol, type);
  for (uint32_t i = (uint32_t)hash % SLOTS;; i = (i + 1) % SLOTS) {
    uint64_t entry = *found = atomic_load_explicit(&slots[i], memory_order_acquire);
    if (!entry) return &slots[i];
    const int32_t *conformance = (const int32_t *)(entry & (TWICE - 1));
    if (entry >> 48 == hash >> 48 && relativeMaybeIndirect(conformance) == protocol && typeOf(conformance) == type) return &slots[i];
  }
}

// From here on it is as if this weren't here. Said on another thread: this one may be dyld's, in the middle of a dlopen.
static void giveUp(void) {
  if (atomic_exchange(&state, gaveUp) != gaveUp)
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{ slim_unfit("the Swift runtime's list of conformances"); });
}

// dyld calls it for every library loaded so far, and for each later one before any of its code runs: one at a time.
static void added(const struct mach_header *header, intptr_t slide) {
  unsigned long size = 0;
  const int32_t *record = (const int32_t *)getsectiondata((const struct mach_header_64 *)header, "__TEXT", "__swift5_proto", &size);
  for (const int32_t *end = record + size / 4; record && record < end; record++) {
    const int32_t *conformance = relativeMaybeIndirect(record);
    if (held > SLOTS / 4 * 3 || kindOf(conformance) > 3 || (uintptr_t)conformance >= TWICE) return giveUp();   // iOS has grown or changed
    const void *protocol = relativeMaybeIndirect(conformance), *type = typeOf(conformance);
    if (!protocol) continue;
    uint64_t there;
    _Atomic uint64_t *at = slot(protocol, type, &there);
    uint64_t entry = there ? there | TWICE : (uintptr_t)conformance | mix(protocol, type) >> 48 << 48;
    atomic_store_explicit(at, entry, memory_order_release);
    held += !there;
  }
}

Answer slim_conformance(const void *protocol, const void *descriptor) {
  Answer unknown = {dontKnow, 0};
  if (!ready() || !protocol || !descriptor) return unknown;
  uint32_t flags = *(const uint32_t *)descriptor, kind = flags & DESCRIPTOR_KIND;
  if (!(flags & IS_UNIQUE) || kind < aClass || kind > anEnum) return unknown;   // compared by name, or something else
  uint64_t entry;
  slot(protocol, descriptor, &entry);
  if (entry & TWICE) return unknown;
  if (entry) return (Answer){thisOne, (const void *)(entry & (TWICE - 1))};
  return kind == aClass ? unknown : (Answer){certainlyNot, 0};   // a class may inherit it
}

// The runtime asks dyld only about types in the shared cache, iOS's: about the app's own it reads everything. So its
// conformance code, and nothing else, is told that the cache reaches down to 4 GB, below which nothing is loaded. It asks
// for the range once. It also skips the conformances of every library in that range, unless a library of the cache has been
// replaced, as a simulator's always has: were it not so, a "don't know" would be a no, and the range stays what it is.
static const char *cache, *cacheEnd;   // the real one, once the runtime has been told of the wider
static const void *range(size_t *length) {
  if (!_dyld_get_shared_cache_range) { if (length) *length = 0; return NULL; }
  const char *start = _dyld_get_shared_cache_range(length), *lowest = (const char *)(1ull << 32);
  Dl_info asks;
  if (start < lowest || !dladdr(__builtin_return_address(0), &asks)) return start;
  if (!asks.dli_sname || !strstr(asks.dli_sname, "ConformanceState")) return start;
  if (leftOut() || !_dyld_find_protocol_conformance || !dyld_shared_cache_some_image_overridden) return start;
  if (!dyld_shared_cache_some_image_overridden()) return start;
  cache = start;
  cacheEnd = start + *length;
  *length = (size_t)(cacheEnd - lowest);
  return lowest;
}

static bool inCache(const void *at) { return (const char *)at >= cache && (const char *)at < cacheEnd; }
static bool isIOSs(const void *protocol, const void *type, const void *descriptor) {
  return inCache(protocol) && (inCache(type) || inCache(descriptor));
}
static atomic_bool asked;
static Answer find(const void *protocol, const void *type, const void *descriptor) {
  if (!_dyld_find_protocol_conformance) return (Answer){dontKnow, 0};
  Answer ours = slim_conformance(protocol, descriptor);
  if (ours.kind != dontKnow) { atomic_store_explicit(&asked, true, memory_order_relaxed); return ours; }
  if (cache && !isIOSs(protocol, type, descriptor)) return ours;   // dyld wouldn't have been asked
  return _dyld_find_protocol_conformance(protocol, type, descriptor);
}

// The runtime never asks dyld about a tuple or a function, and about a class not to the end. Most questions come from
// outside the runtime, SwiftUI's, and a no to those is given here.
extern const uintptr_t nativeRoot[] __asm("_OBJC_CLASS_$__TtCs12_SwiftObject");   // what a class that inherits nothing has
bool slim_surely_not(const void *type, const void *protocol) {
  if (!type || !protocol || !ready()) return false;
  const uintptr_t *words = type;
  if (words[KIND] == aTuple || words[KIND] == aFunction) return true;   // no conformance is for one
  if (words[KIND] < firstAddress) return false;
  // A class: neither it nor what it inherits from. One whose superclass isn't filled in yet is left to the runtime.
  uint64_t there;
  for (;; words = (const uintptr_t *)words[SUPERCLASS]) {
    if (words == nativeRoot) return true;
    if (!(words[DATA] & 2)) { slot(protocol, &anObjCClass, &there); return !there; }   // Objective-C's, as is all above it
    const uint32_t *descriptor = (const uint32_t *)words[DESCRIPTOR];   // none in a class made while the app runs, as by KVO
    if (!descriptor || (*descriptor & (IS_UNIQUE | DESCRIPTOR_KIND)) != (IS_UNIQUE | aClass)) return false;
    slot(protocol, descriptor, &there);
    if (there || !words[SUPERCLASS]) return false;
  }
}
static const void *conforms(const void *type, const void *protocol) {
  return slim_surely_not(type, protocol) ? 0 : swift_conformsToProtocol(type, protocol);
}
static const void *conforms2(const void *type, const void *protocol) {
  return slim_surely_not(type, protocol) ? 0 : swift_conformsToProtocol2(type, protocol);
}

// The numbers and offsets above are today's runtime's. These have to hold before any answer is given.
extern const uintptr_t Int[] __asm("_$sSiN"), emptyTuple[] __asm("_$sytN");   // the second begins a word before its metadata
extern const uintptr_t emptyArray[] __asm("_$ss19__EmptyArrayStorageCN"), itsSuperclass[] __asm("_$ss28__ContiguousArrayStorageBaseCN");
extern const char IntDescriptor[] __asm("_$sSiMn"), emptyArrayDescriptor[] __asm("_$ss19__EmptyArrayStorageCMn");
extern const char Hashable[] __asm("_$sSHMp"), Sequence[] __asm("_$sSTMp");
static bool asExpected(void) {
  if (_dyld_find_protocol_conformance) {
    Answer nothing = _dyld_find_protocol_conformance(Hashable, 0, 0);
    if (nothing.kind != dontKnow || nothing.value) return false;
  }
  if (emptyTuple[1] != aTuple || Int[KIND] >= firstAddress || emptyArray[KIND] < firstAddress) return false;
  return emptyArray[SUPERCLASS] == (uintptr_t)itsSuperclass && emptyArray[DATA] & 2
      && emptyArray[DESCRIPTOR] == (uintptr_t)emptyArrayDescriptor;
}

__attribute__((constructor)) static void start(void) {
  if (leftOut()) return;   // every question goes to the system
  if (!_dyld_find_protocol_conformance || !_dyld_get_shared_cache_range || !dyld_shared_cache_some_image_overridden) return giveUp();
  _dyld_register_func_for_add_image(added);
  const void *yes = swift_conformsToProtocol(Int, Hashable);   // the runtime's own answer, before the table is in use
  int still = notInUse;
  if (!asExpected()) giveUp();
  if (!atomic_compare_exchange_strong(&state, &still, inUse)) return;   // full before it was in use, a no would be wrong
  if (slim_conformance(Hashable, IntDescriptor).kind != thisOne || swift_conformsToProtocol(Int, Hashable) != yes
      || swift_conformsToProtocol(Int, Sequence)) return giveUp();
  if (!cache) slim_unfit("the Swift runtime's question about the app's own types");   // iOS's are still answered from the table
}

// For the check. How many it holds, 0 if it gave up; `on` false: the runtime answers by itself.
uint32_t slim_conformances(bool on) {
  if (state != gaveUp) state = on ? inUse : notInUse;
  return state == gaveUp ? 0 : held;
}
// Whether the runtime asks the table about nothing (0), iOS's types (1), or the app's too (2).
int slim_reach(void) { return !asked ? 0 : cache ? 2 : 1; }

__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *with, *instead; } swaps[] = {
  {(const void *)conforms, (const void *)swift_conformsToProtocol},
  {(const void *)conforms2, (const void *)swift_conformsToProtocol2},
  {(const void *)find, (const void *)_dyld_find_protocol_conformance},
  {(const void *)range, (const void *)_dyld_get_shared_cache_range},
};
