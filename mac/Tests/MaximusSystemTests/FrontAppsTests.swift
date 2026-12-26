@testable import MaximusSystem
import Testing

@MainActor struct FrontAppsTests {
    @Test func aPictureBelongsToTheAppThatWasInFront() {
        var (now, front): (UInt64, String?) = (1000, "com.example.chat")
        let apps = FrontApps(now: { now }, front: { front })
        apps.changed()
        (now, front) = (5000, "com.example.other")
        apps.changed()
        #expect(apps.bundle(at: 900) == nil, "before the first look")
        #expect(apps.bundle(at: 3000) == "com.example.chat")
        #expect(apps.bundle(at: 6000) == "com.example.other")
        // Such a picture can show either, and a wrong name would end every step chosen from it.
        #expect(apps.bundle(at: 4600) == nil && apps.bundle(at: 5400) == nil)
        (now, front) = (9000, nil)
        apps.changed()
        #expect(apps.bundle(at: 9900) == nil && apps.bundle(at: nil) == nil, "Maximus itself")
    }
}
