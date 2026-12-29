import CoreMotion
import Foundation

let sock = socket(AF_INET, SOCK_DGRAM, 0)
var addr = sockaddr_in()
addr.sin_family = sa_family_t(AF_INET)
addr.sin_port = in_port_t(9999).bigEndian
addr.sin_addr.s_addr = inet_addr("127.0.0.1")

func print(_ line: String) {
    var a = addr
    _ = line.withCString { p in
        withUnsafePointer(to: &a) { ap in
            ap.withMemoryRebound(to: sockaddr.self, capacity: 1) { sendto(sock, p, strlen(p), 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
    }
}
let manager = CMHeadphoneMotionManager()
guard manager.isDeviceMotionAvailable else {
    print("{\"error\":\"headphone motion unavailable\"}")
    exit(1)
}
let queue = OperationQueue()
queue.maxConcurrentOperationCount = 1
manager.startDeviceMotionUpdates(to: queue) { motion, error in
    if let m = motion {
        let r = m.rotationRate, a = m.userAcceleration, q = m.attitude.quaternion
        print(String(format: "{\"t\":%.4f,\"rr\":[%.5f,%.5f,%.5f],\"ua\":[%.5f,%.5f,%.5f],\"q\":[%.5f,%.5f,%.5f,%.5f],\"bud\":%d}",
                     m.timestamp, r.x, r.y, r.z, a.x, a.y, a.z, q.w, q.x, q.y, q.z, m.sensorLocation.rawValue))
    } else if let e = error {
        print("{\"error\":\"\(e.localizedDescription)\"}")
    }
}
RunLoop.main.run()
