import Foundation
import MachO

/// With accessibility on, which a UI test needs, every library the app loads has iOS look through the ~1,000 already
/// loaded, making and searching a string for each: a whole core for seconds after a launch. This gives the same list, but
/// looks at each library once per name. `--without speed` leaves it out.
enum Libraries {
    static func start() {
        guard #available(iOS 27, *) else { return }   // iOS 26.5 has no such search
        guard let method = Shared.method(NSClassFromString("AXBinaryMonitor"), "_loadedImagePathsMatchingName:", "@24@0:8@16") else { return }
        typealias Find = @convention(c) (AnyObject, Selector, NSString?) -> NSArray
        let original = unsafeBitCast(method_getImplementation(method), to: Find.self), selector = method_getName(method)
        let seen = Seen()
        let find: @convention(block) (AnyObject, NSString?) -> NSArray = { monitor, name in seen.paths(name) ?? original(monitor, selector, name) }
        method_setImplementation(method, imp_implementationWithBlock(find))
    }

    private final class Seen {
        private let lock = NSLock()
        private var all = NSMutableArray(), last: UnsafePointer<CChar>?
        private var matching: [NSString: (upTo: Int, paths: NSMutableArray)] = [:]

        /// nil while another thread is in here. Waiting for it could last for ever: it asks dyld, which has a lock of its own, and
        /// this thread may hold that one, if a library is just being loaded.
        func paths(_ name: NSString?) -> NSArray? {
            guard lock.try() else { return nil }
            defer { lock.unlock() }
            let count = Int(_dyld_image_count())
            // A library that was unloaded moves the ones after it: start over.
            if all.count > count || (all.count > 0 && _dyld_get_image_name(UInt32(all.count - 1)) != last) {
                all = NSMutableArray(); matching = [:]
            }
            while all.count < count {
                last = _dyld_get_image_name(UInt32(all.count))
                all.add(last.flatMap { NSString(utf8String: $0) } ?? "")
            }
            guard let name else { return NSMutableArray(array: all) }
            guard name.length > 0, let wanted = name.utf8String else { return NSMutableArray() }
            var (i, found) = matching[name] ?? (0, NSMutableArray())
            while i < count {
                if let path = _dyld_get_image_name(UInt32(i)), strstr(path, wanted) != nil { found.add(all[i]) }
                i += 1
            }
            matching[name] = (count, found)
            return NSMutableArray(array: found)
        }
    }
}
