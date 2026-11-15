import SwiftUI
struct NativeResourceReport: View {
    let resourceID: String
    @EnvironmentObject var store: WorkspaceStore
    @State private var reason = ""
    @State private var message = ""
    @State private var busy = false
    var body: some View { DisclosureGroup("Report this result") { TextField("Describe the issue", text: $reason, axis: .vertical).lineLimit(2...5); Text("Include only details needed to review this result.").font(.caption); Button("Send report") { Task { busy = true; defer { busy = false }; do { let _: JSONValue = try await store.api.request("/v1/reports", method: "POST", body: store.api.encoded(["resource_id": resourceID, "reason": reason])); message = "Report received. Your result remains available."; reason = "" } catch { store.handle(error) } } }.disabled(busy || reason.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || reason.count > 2000); Text(message).font(.caption) } }
}
