import Foundation

// Linux Foundation lane: the actual generated models plus an unmodified
// Foundation-only DraftIdentity fragment extracted from the app by run.py.
@main
struct ContractVectors {
    static func main() throws {
        let legacyAnswer = FixedJSONValue(answer: "")
        precondition(legacyAnswer.title == nil && legacyAnswer.bullets == nil)
        let legacyRefs = ConditioningRefs(reference: nil, master: nil, master_offset_ms: nil, duration_ms: nil)
        precondition(legacyRefs.references == nil)
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        let document = try JSONSerialization.jsonObject(with: Data(contentsOf: folder.appendingPathComponent("contract-vectors.json"))) as! [String: Any]
        let decoder = JSONDecoder(), encoder = JSONEncoder()
        let emptyRequest = try decoder.decode(SafetyRecheckRequest.self, from: Data("{}".utf8))
        let emptyWire = try JSONSerialization.jsonObject(with: encoder.encode(emptyRequest)) as! [String: Any]
        precondition(emptyWire.isEmpty)
        func roundtrip<T: Codable>(_ type: T.Type, _ value: Any) throws -> Any {
            let instance = try decoder.decode(type, from: JSONSerialization.data(withJSONObject: value))
            return try JSONSerialization.jsonObject(with: encoder.encode(instance))
        }
        // The switch is generated from the independently declared corpus, so
        // each case invokes a real statically typed SDK codec, not JSONValue.
        func typed(_ schema: String, _ value: Any) throws -> Any {
            switch schema {
            case "AdminActionCreate": return try roundtrip(AdminActionCreate.self, value)
            case "AdminActionDTO": return try roundtrip(AdminActionDTO.self, value)
            case "GPUDeploymentSnapshot": return try roundtrip(GPUDeploymentSnapshot.self, value)
            case "GPUDeploymentOverview": return try roundtrip(GPUDeploymentOverview.self, value)
            case "ExecutionLeaseRecord": return try roundtrip(ExecutionLeaseRecord.self, value)
            case "ExecutionReportSummary": return try roundtrip(ExecutionReportSummary.self, value)
            case "ExecutionReportDescriptor": return try roundtrip(ExecutionReportDescriptor.self, value)
            case "ExecutionReportPage": return try roundtrip(ExecutionReportPage.self, value)
            case "ExecutionReportExport": return try roundtrip(ExecutionReportExport.self, value)
            case "FixedJSONValue": return try roundtrip(FixedJSONValue.self, value)
            case "OutlineJSONValue": return try roundtrip(OutlineJSONValue.self, value)
            case "StructuredOutput": return try roundtrip(StructuredOutput.self, value)
            case "FixedJSONOutputProfile": return try roundtrip(FixedJSONOutputProfile.self, value)
            case "CalculatorBudgetPolicy": return try roundtrip(CalculatorBudgetPolicy.self, value)
            case "CalculatorToolProfile": return try roundtrip(CalculatorToolProfile.self, value)
            case "CalculatorToolPreset": return try roundtrip(CalculatorToolPreset.self, value)
            case "CalculatorArguments": return try roundtrip(CalculatorArguments.self, value)
            case "ExactRational": return try roundtrip(ExactRational.self, value)
            case "CalculatorToolResult": return try roundtrip(CalculatorToolResult.self, value)
            case "ArtifactManifest": return try roundtrip(ArtifactManifest.self, value)
            case "Asset": return try roundtrip(Asset.self, value)
            case "Capabilities": return try roundtrip(Capabilities.self, value)
            case "CreditLot": return try roundtrip(CreditLot.self, value)
            case "Credits": return try roundtrip(Credits.self, value)
            case "ErrorResponse": return try roundtrip(ErrorResponse.self, value)
            case "ExportQuoteRequest": return try roundtrip(ExportQuoteRequest.self, value)
            case "TimelineClip": return try roundtrip(TimelineClip.self, value)
            case "Job": return try roundtrip(Job.self, value)
            case "JobEvent": return try roundtrip(JobEvent.self, value)
            case "Project": return try roundtrip(Project.self, value)
            case "ProjectBranch": return try roundtrip(ProjectBranch.self, value)
            case "ProjectList": return try roundtrip(ProjectList.self, value)
            case "Quote": return try roundtrip(Quote.self, value)
            case "ResearchReport": return try roundtrip(ResearchReport.self, value)
            case "Session": return try roundtrip(Session.self, value)
            case "Source": return try roundtrip(Source.self, value)
            case "UploadReservation": return try roundtrip(UploadReservation.self, value)
            case "Workspace": return try roundtrip(Workspace.self, value)
            default: throw NSError(domain: "UnknownContractSchema", code: 1)
            }
        }
        let snapshots = document["snapshots"] as! [[String: Any]]
        var output: [String: Any] = [:]
        for row in snapshots {
            output[row["id"] as! String] = try typed(row["schema"] as! String, row["value"]!)
        }
        for row in document["invalid"] as! [[String: Any]] {
            do { _ = try typed(row["schema"] as! String, row["value"]!); fatalError("Accepted invalid \(row["id"]!)") }
            catch { /* Required fields and primitive wire types are enforced by Codable. */ }
        }
        let quoteValue = snapshots.first { ($0["id"] as? String) == "canonical-quote" }!["value"] as! [String: Any]
        for row in document["expiry"] as! [[String: Any]] {
            var value = quoteValue; value["expires_at"] = row["expires_at"]
            let quote = try decoder.decode(Quote.self, from: JSONSerialization.data(withJSONObject: value))
            let now = Date(timeIntervalSince1970: (row["now_ms"] as! NSNumber).doubleValue / 1000)
            precondition(DraftIdentity.quoteExpired(quote, now: now) == row["expired"] as! Bool, "Expiry \(row["id"]!)")
        }
        for row in document["event_admission"] as! [[String: Any]] {
            let accepted = row["job_id"] as! String == "job_fixture"
                && (row["sequence"] as! NSNumber).int64Value > (row["cursor"] as! NSNumber).int64Value
                && !DraftIdentity.terminal(row["state"] as! String)
            precondition(accepted == row["accept"] as! Bool)
        }
        // A native UI reducer polls canonical state; it must not interpret an
        // unrecognized event's state-shaped diagnostic as an authoritative job.
        let future = try decoder.decode(JobEvent.self, from: JSONSerialization.data(withJSONObject: snapshots.first { ($0["id"] as? String) == "future-event" }!["value"]!))
        precondition(future.type == "future_diagnostic" && future.sequence == 11)
        let report = try decoder.decode(ResearchReport.self, from: Data(contentsOf: folder.appendingPathComponent("report.json")))
        let sourceIDs = Set(report.sources.map(\.id))
        precondition(report.claims.allSatisfy { !$0.supported || (!$0.source_ids.isEmpty && Set($0.source_ids).isSubset(of: sourceIDs)) })
        let recovery = document["recovery"] as! [String: Any]
        let job = try decoder.decode(Job.self, from: Data(contentsOf: folder.appendingPathComponent("job.json")))
        precondition(job.event_cursor == recovery["resume_cursor"] as! String)
        precondition((recovery["next_sequence"] as! NSNumber).int64Value > Int64(job.event_cursor.split(separator: ":").last!)!)
        for row in document["price_vectors"] as! [[String: Any]] {
            func percentage(_ key: String) -> Int64 { Int64((row[key] as! String).replacingOccurrences(of: "0.", with: ""))! }
            let cost = (row["delivered_cost_minor"] as! NSNumber).int64Value + (row["fixed_fee_minor"] as! NSNumber).int64Value
            let denominator = Int64(row["gross_value_per_credit_minor"] as! String)! * (100 - percentage("channel_fee")) * (100 - percentage("margin_target"))
            let ceil = (cost * 10000 + denominator - 1) / denominator
            precondition(ceil == (row["expected_credits"] as! NSNumber).int64Value)
        }
        let renewal = document["signed_url_renewal"] as! [String: Any]
        precondition((renewal["old"] as! [String:Any])["url"] as! String != (renewal["renewed"] as! [String:Any])["url"] as! String)
        precondition(renewal["persistent_identity_fields"] as! [String] == ["asset_id", "sha256"])
        let invalidCount = (document["invalid"] as! [[String: Any]]).count
        try JSONSerialization.data(withJSONObject: ["language":"swift","snapshots":output,"expiry":6,"event_admission":8,"invalid":invalidCount,"citations":true,"recovery":true], options:[.sortedKeys]).write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
        print("PASS Swift: \(snapshots.count) typed shared snapshots, \(invalidCount) wire rejections, 6 expiry boundaries, 8 event admissions, citations/recovery")
    }
}
