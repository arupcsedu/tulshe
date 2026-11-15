import Foundation

struct EditorClip: Codable, Identifiable {
    var id = UUID().uuidString
    var assetID: String
    var offset: Double = 0
    var duration: Double = 3
    var fadeIn: Double = 0
    var fadeOut: Double = 0
    var wire: TimelineClip { TimelineClip(asset_id: assetID, offset_ms: NativeEditorRules.milliseconds(offset), duration_ms: NativeEditorRules.milliseconds(duration), fade_in_ms: NativeEditorRules.milliseconds(fadeIn), fade_out_ms: NativeEditorRules.milliseconds(fadeOut)) }
    init(_ value: TimelineClip) { assetID = value.asset_id; offset = Double(value.offset_ms ?? 0) / 1000; duration = Double(value.duration_ms) / 1000; fadeIn = Double(value.fade_in_ms ?? 0) / 1000; fadeOut = Double(value.fade_out_ms ?? 0) / 1000 }
    init(assetID: String, duration: Double) { self.assetID = assetID; self.duration = duration }
}
struct EditorCaption: Codable, Identifiable {
    var id = UUID().uuidString
    var start: Double = 0
    var end: Double = 1
    var text = ""
    var wire: TimelineCaption { TimelineCaption(start_ms: NativeEditorRules.milliseconds(start), end_ms: NativeEditorRules.milliseconds(end), text: text) }
    init(_ value: TimelineCaption) { start = Double(value.start_ms) / 1000; end = Double(value.end_ms) / 1000; text = value.text }
    init(end: Double) { self.end = end }
}
struct EditorDraft: Codable { var revision: Int64; var clips: [EditorClip]; var captions: [EditorCaption]; var master: String; var masterOffset: Double; var canvas: String }

enum NativeEditorRules {
    static func milliseconds(_ value: Double) -> Int64 { guard value.isFinite, value >= 0, value <= 180 else { return -1 }; return Int64((value * 1000).rounded()) }
    static func duration(_ asset: Asset) -> Int64 { asset.technical?.duration_ms ?? asset.manifest?.duration_ms ?? 0 }
    static func error(_ timeline: Timeline, assets: [Asset]) -> String? {
        let clips = timeline.clips ?? []; let total = clips.reduce(Int64(0)) { $0 + $1.duration_ms }; let width = timeline.width ?? 1280; let height = timeline.height ?? 720
        if clips.count > 16 || total > 180000 { return "Keep the timeline within16 clips and three minutes." }
        if !(256...1920).contains(width) || !(256...1920).contains(height) || width % 2 != 0 || height % 2 != 0 || width * height > 2073600 { return "Choose even dimensions within the1080p pixel limit." }
        for clip in clips {
            guard let asset = assets.first(where: { $0.id == clip.asset_id && $0.state == "ready" }) else { return "A source is unavailable. Remove or replace it." }
            let offset = clip.offset_ms ?? 0; let fadeIn = clip.fade_in_ms ?? 0; let fadeOut = clip.fade_out_ms ?? 0
            if !(100...180000).contains(clip.duration_ms) || !(0...180000).contains(offset) { return "Use a valid trim and duration of at least0.1 seconds." }
            if !(0...3000).contains(fadeIn) || !(0...3000).contains(fadeOut) || fadeIn + fadeOut > clip.duration_ms { return "Fades cannot overlap or exceed three seconds." }
            if asset.mime_type.hasPrefix("image/") ? offset != 0 : offset + clip.duration_ms > duration(asset) + 25 { return "A trim exceeds the decoded source duration." }
        }
        for caption in timeline.captions ?? [] { if caption.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || caption.text.count > 500 || caption.start_ms < 0 || caption.start_ms >= caption.end_ms || caption.end_ms > total { return "Caption text and times must fit the timeline." } }
        if let id = timeline.master_asset_id { guard let asset = assets.first(where: { $0.id == id }), asset.mime_type.hasPrefix("audio/"), (timeline.master_offset_ms ?? 0) >= 0, (timeline.master_offset_ms ?? 0) + total <= duration(asset) + 25 else { return "The master audio excerpt must cover the entire timeline." } }
        return nil
    }
}
