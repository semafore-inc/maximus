import MaximusKit

/// The stand-in builds effects as values and writes them as JSON, so it goes through the same door as the Rust core.
extension CoreEffect {
    var json: JSONValue {
        switch self {
        case .checkTarget(let check):
            .fields([
                "effect": "check_target", "id": .string(check.id), "display": .number(Double(check.display)),
                "x": check.point.map { .number($0.x) }, "y": check.point.map { .number($0.y) }, "target": check.target?.json,
                "check": check.check.map { .number(Double($0)) }, "app": check.app.map(JSONValue.string),
            ])
        case .perform(let id, let action): ["effect": "perform", "id": .string(id), "action": action.json]
        case .draw(let action): ["effect": "draw", "action": action.json]
        case .clear(let ids): .fields(["effect": "clear", "ids": ids.map { .array($0.map(JSONValue.string)) }])
        case .releaseAll: ["effect": "release_all"]
        case .approvalShow(let approval):
            [
                "effect": "approval_show", "approval": .string(approval.id), "digest": .string(approval.digest),
                "summary": .string(approval.summary), "details": .array(approval.details.map(\.json)),
            ]
        case .approvalHide(let id): ["effect": "approval_hide", "approval": .string(id)]
        case .bar(let state, let text): ["effect": "bar", "state": .string(state.rawValue), "text": .string(text)]
        case .say(let text): ["effect": "say", "text": .string(text)]
        case .capture(let on): ["effect": "capture", "on": .bool(on)]
        case .send(let track, let payload): ["effect": "send", "track": .string(track), "payload": payload]
        case .epoch(let epoch): ["effect": "epoch", "epoch": .number(Double(epoch))]
        case .wake(let at): ["effect": "wake", "at_ms": .number(Double(at))]
        }
    }
}
