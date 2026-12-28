import MaximusKit
import MaximusLink
import SwiftUI

/// The model that the server in this app asks, its key, and what a day may cost. Another model counts at once if it has its key.
struct ModelSection: View {
    let model: AppModel
    let local: any LocalServing
    @State private var draft: ModelDraft
    @State private var problem: String?

    init(model: AppModel, local: any LocalServing) {
        (self.model, self.local) = (model, local)
        _draft = State(initialValue: ModelDraft(model.settings.model))
    }

    var body: some View {
        Section("Model") {
            Picker("Model", selection: which) {
                ForEach(KnownModel.hosted) { Text($0.name).tag($0.id as String?) }
                Divider()
                Text("My own model server").tag(nil as String?)
            }
            if draft.isOwn { own } else { hosted }
            if let problem { Label(problem, systemImage: "exclamationmark.triangle").fixedSize(horizontal: false, vertical: true) }
            switch local.state {
            case .needsKey: LabeledContent("Server in this app", value: "Waits for the key")
            case .failed(let why): Label(why, systemImage: "exclamationmark.triangle").fixedSize(horizontal: false, vertical: true)
            default: LabeledContent("Server in this app", value: local.state.words)
            }
        }
        // Setup can have changed it meanwhile.
        .onChange(of: model.settings.model) { _, new in draft = ModelDraft(new) }
    }

    private var which: Binding<String?> {
        Binding { draft.isOwn ? nil : draft.hosted } set: { id in
            draft.isOwn = id == nil
            if let id { draft.hosted = id }
            draft.key = ""
            problem = nil
            // Its own server needs an address first.
            if id != nil { problem = model.use(draft) }
        }
    }

    @ViewBuilder private var hosted: some View {
        if let known = KnownModel.named(draft.hosted) { note(known.text) }
        SecureField("OpenRouter key", text: $draft.key, prompt: Text(hasKey ? "Saved. Paste another one to replace it" : "Paste your key")).onSubmit(save)
        keyButtons
        Picker("Stop for the day at", selection: Binding(get: { model.settings.usdPerDay }, set: { model.limit(usdPerDay: $0) })) {
            ForEach(DailyLimit.choices, id: \.self) { Text($0.formatted(.currency(code: "USD").precision(.fractionLength(0)))).tag($0) }
        }
        note("Your key pays for the model at OpenRouter. It is kept in your Keychain and only ever goes there. Maximus asks nothing more once the limit is reached, until the next day.")
    }

    @ViewBuilder private var own: some View {
        TextField("Address", text: $draft.own.address, prompt: Text(verbatim: "http://127.0.0.1:8000/v1")).onSubmit(save)
        TextField("Name of the model", text: $draft.own.name, prompt: Text("As your model server knows it")).onSubmit(save)
        Picker("Works like", selection: $draft.own.kind) {
            Text("I do not know").tag(nil as String?)
            ForEach(KnownModel.all) { Text($0.title).tag($0.id as String?) }
        }
        SecureField("Key", text: $draft.key, prompt: Text(hasKey ? "Saved. Paste another one to replace it" : "Only if it asks for one")).onSubmit(save)
        keyButtons
        note("It needs the interface of OpenAI, such as vLLM has, and a model that understands pictures and can point at things on a screen. Maximus counts no costs there.")
        if draft.own.isOpenToOthers {
            Label("This address has no encryption. Others on your network could see the pictures of your screen on the way.", systemImage: "exclamationmark.triangle")
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var hasKey: Bool { local.hasKey(for: draft.choice) }

    private var keyButtons: some View {
        HStack {
            Button(draft.isOwn ? "Save and use it" : "Save the key", action: save).disabled(draft.isOwn ? draft.own.address.isEmpty : !draft.hasKey)
            if hasKey { Button("Forget the key") { problem = model.forgetKey(for: draft.choice) } }
            if !draft.isOwn { Link("Get a key…", destination: ModelDraft.keyPage) }
        }
    }

    private func save() {
        problem = model.use(draft)
        if problem == nil { draft = ModelDraft(model.settings.model) }
    }

    private func note(_ text: String) -> some View {
        Text(text).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }
}
