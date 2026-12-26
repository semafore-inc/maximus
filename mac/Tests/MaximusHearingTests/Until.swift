/// Looks again and again, and gives up only after 20 s and 300 looks.
///
/// All tests share the main thread. On GitHub, others held it for up to 29 s at a time, so in 26 s this got to look once. By
/// then what it waited for had not had its turn either. That is why the time alone says nothing.
@MainActor func until(_ wanted: () async -> Bool) async -> Bool {
    let latest = ContinuousClock.now + .seconds(20)
    var looks = 0
    while looks < 300 || ContinuousClock.now < latest {
        if await wanted() { return true }
        looks += 1
        try? await Task.sleep(for: .milliseconds(20))
    }
    return false
}
