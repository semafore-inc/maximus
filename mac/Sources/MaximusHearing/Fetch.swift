import Foundation
import MaximusKit

struct LoadFailure: Error, Equatable {
    let problem: HearingFilesProblem
    init(_ problem: HearingFilesProblem) { self.problem = problem }
}

/// Loads one file, and goes on where an earlier try stopped.
final class Fetch: NSObject, URLSessionDataDelegate, @unchecked Sendable {  // everything below is only used on the session's queue
    private let part: URL
    private let size: Int64
    private let progress: @Sendable (Int64) -> Void
    private var file: FileHandle?
    private var done: Int64 = 0
    private var failure: LoadFailure?
    private var over: CheckedContinuation<Void, any Error>?

    private init(_ part: URL, size: Int64, progress: @escaping @Sendable (Int64) -> Void) { (self.part, self.size, self.progress) = (part, size, progress) }

    static func size(of file: URL) -> Int64 {
        let found = try? FileManager.default.attributesOfItem(atPath: file.path)[.size] as? NSNumber
        return found?.int64Value ?? 0
    }

    static func load(_ url: URL, to part: URL, size: Int64, progress: @escaping @Sendable (Int64) -> Void) async throws {
        let fetch = Fetch(part, size: size, progress: progress)
        if self.size(of: part) > size { try? FileManager.default.removeItem(at: part) }
        fetch.done = self.size(of: part)
        guard fetch.done < size else { return }
        let settings = URLSessionConfiguration.ephemeral
        settings.timeoutIntervalForRequest = 30  // without any new piece
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = 1
        let session = URLSession(configuration: settings, delegate: fetch, delegateQueue: queue)
        defer { session.finishTasksAndInvalidate() }
        var request = URLRequest(url: url)
        if fetch.done > 0 { request.setValue("bytes=\(fetch.done)-", forHTTPHeaderField: "Range") }
        let task = session.dataTask(with: request)
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { over in
                queue.addOperation {
                    fetch.over = over
                    task.resume()
                }
            }
        } onCancel: {
            task.cancel()
        }
    }

    func urlSession(_: URLSession, task _: URLSessionTask, willPerformHTTPRedirection _: HTTPURLResponse, newRequest next: URLRequest) async -> URLRequest? {
        next.url?.scheme == "https" ? next : nil
    }

    func urlSession(_: URLSession, dataTask _: URLSessionDataTask, didReceive response: URLResponse, completionHandler go: @escaping (URLSession.ResponseDisposition) -> Void) {
        let response = response as? HTTPURLResponse
        do {
            let goesOn = response?.statusCode == 206 && response?.value(forHTTPHeaderField: "Content-Range")?.hasPrefix("bytes \(done)-") == true
            guard goesOn || response?.statusCode == 200 else { throw LoadFailure(.other) }
            if !goesOn { done = 0 }  // it sends everything once more
            if !FileManager.default.fileExists(atPath: part.path) { FileManager.default.createFile(atPath: part.path, contents: nil) }
            file = try FileHandle(forWritingTo: part)
            try file?.truncate(atOffset: UInt64(done))
            go(.allow)
        } catch {
            failure = error as? LoadFailure ?? LoadFailure(.other)
            go(.cancel)
        }
    }

    func urlSession(_: URLSession, dataTask task: URLSessionDataTask, didReceive data: Data) {
        guard failure == nil else { return }
        do {
            guard done + Int64(data.count) <= size else { throw LoadFailure(.damaged) }
            try file?.write(contentsOf: data)
            done += Int64(data.count)
            progress(done)
        } catch {
            failure = error as? LoadFailure ?? LoadFailure((error as? CocoaError)?.code == .fileWriteOutOfSpace ? .noSpace(needed: size - done) : .other)
            task.cancel()
        }
    }

    func urlSession(_: URLSession, task _: URLSessionTask, didCompleteWithError error: (any Error)?) {
        try? file?.close()
        let failure = failure ?? (error == nil && done == size ? nil : LoadFailure(error == nil || error is URLError ? .offline : .other))
        if let failure { over?.resume(throwing: failure) } else { over?.resume() }
        over = nil
    }
}
