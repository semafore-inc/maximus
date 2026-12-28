import MaximusKit
import MaximusLink
import SwiftUI

/// The one thing that the server in this app needs: a key, and a model that it pays for. Or a model server of the person's own.
struct ModelBox: View {
    @Bindable var model: SetupModel
    let local: any LocalServing
    @Environment(\.setupScale) private var scale

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            row("Model") {
                Picker("Model", selection: which) {
                    ForEach(KnownModel.hosted) { Text($0.name).tag($0.id as String?) }
                    Divider()
                    Text("My own model server").tag(nil as String?)
                }
            }
            if model.draft.isOwn { own } else { hosted }
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading).background(Tone.box, in: .rect(cornerRadius: 10))
    }

    private var which: Binding<String?> {
        Binding { model.draft.isOwn ? nil : model.draft.hosted } set: { id in
            model.draft.isOwn = id == nil
            if let id { model.draft.hosted = id }
        }
    }

    @ViewBuilder private var hosted: some View {
        let isSaved = local.hasKey(for: model.draft.choice)
        if let known = KnownModel.named(model.draft.hosted) { note(known.text) }
        row("Key") { SecureField("OpenRouter key", text: $model.draft.key, prompt: Text(isSaved ? "Saved. Paste another one to replace it" : "Paste your OpenRouter key")) }
        note("OpenRouter is a service that runs AI models and charges for what you use. Maximus stops at \(dollars) a day, and you can change that in Settings. The key is kept in your Mac's Keychain and only ever goes to OpenRouter.")
        Link(destination: ModelDraft.keyPage) { Label("Get a key at openrouter.ai", systemImage: "arrow.up.right.square") }
            .font(.system(size: 13 * scale, weight: .semibold))
    }

    @ViewBuilder private var own: some View {
        row("Address") { TextField("Address of the model server", text: $model.draft.own.address, prompt: Text(verbatim: "http://127.0.0.1:8000/v1")) }
        row("Name") { TextField("Name of the model", text: $model.draft.own.name, prompt: Text("As your model server knows it")) }
        row("Works like") { KindPicker(kind: $model.draft.own.kind) }
        row("Key") { SecureField("Key of the model server", text: $model.draft.key, prompt: Text("Only if it asks for one")) }
        note("It needs the interface of OpenAI, such as vLLM has, and a model that understands pictures and can point at things on a screen.")
        if model.draft.own.isOpenToOthers {
            Notice(.care, "This address has no encryption. Others on your network could see the pictures of your screen on the way.")
        }
    }

    private var dollars: String { model.host.settings.usdPerDay.formatted(.currency(code: "USD").precision(.fractionLength(0...2)).presentation(.narrow)) }

    private func note(_ text: String) -> some View { Text(text).words(12.5).foregroundStyle(Tone.quiet) }

    private func row(_ name: String, @ViewBuilder _ content: () -> some View) -> some View {
        HStack {
            Text(name).words(13).frame(width: 74 * scale, alignment: .leading).accessibilityHidden(true)
            content().textFieldStyle(.roundedBorder).font(.system(size: 13 * scale)).labelsHidden()
        }
    }
}

/// How the person's own model wants to be asked.
struct KindPicker: View {
    @Binding var kind: String?
    var body: some View {
        Picker("The model works like", selection: $kind) {
            Text("I do not know").tag(nil as String?)
            ForEach(KnownModel.all) { Text($0.title).tag($0.id as String?) }
        }
    }
}
