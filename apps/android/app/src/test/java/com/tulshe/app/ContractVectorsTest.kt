package com.tulshe.app

import com.tulshe.sdk.*
import java.io.File
import java.time.Instant
import kotlinx.serialization.json.*
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import org.junit.Assert.*
import org.junit.Test

/** Shared F0 corpus through the actual generated serialization-plugin codecs. */
class ContractVectorsTest {
    private val json = Json { ignoreUnknownKeys = true }
    private fun resource(name: String) = javaClass.classLoader!!.getResource(name)!!.readText()
    private inline fun <reified T> cycle(value: JsonElement): JsonElement = json.encodeToJsonElement(json.decodeFromJsonElement<T>(value))
    private fun typed(schema: String, value: JsonElement): JsonElement = when (schema) {
        "AdminActionCreate" -> cycle<AdminActionCreate>(value)
        "AdminActionDTO" -> cycle<AdminActionDTO>(value)
        "GPUDeploymentSnapshot" -> cycle<GPUDeploymentSnapshot>(value)
        "GPUDeploymentOverview" -> cycle<GPUDeploymentOverview>(value)
        "ExecutionLeaseRecord" -> cycle<ExecutionLeaseRecord>(value)
        "ExecutionReportSummary" -> cycle<ExecutionReportSummary>(value)
        "ExecutionReportDescriptor" -> cycle<ExecutionReportDescriptor>(value)
        "ExecutionReportPage" -> cycle<ExecutionReportPage>(value)
        "ExecutionReportExport" -> cycle<ExecutionReportExport>(value)
        "FixedJSONValue" -> cycle<FixedJSONValue>(value)
        "OutlineJSONValue" -> cycle<OutlineJSONValue>(value)
        "StructuredOutput" -> cycle<StructuredOutput>(value)
        "FixedJSONOutputProfile" -> cycle<FixedJSONOutputProfile>(value)
        "CalculatorBudgetPolicy" -> cycle<CalculatorBudgetPolicy>(value)
        "CalculatorToolProfile" -> cycle<CalculatorToolProfile>(value)
        "CalculatorToolPreset" -> cycle<CalculatorToolPreset>(value)
        "CalculatorArguments" -> cycle<CalculatorArguments>(value)
        "ExactRational" -> cycle<ExactRational>(value)
        "CalculatorToolResult" -> cycle<CalculatorToolResult>(value)
        "ArtifactManifest" -> cycle<ArtifactManifest>(value)
        "Asset" -> cycle<Asset>(value)
        "Capabilities" -> cycle<Capabilities>(value)
        "CreditLot" -> cycle<CreditLot>(value)
        "Credits" -> cycle<Credits>(value)
        "ErrorResponse" -> cycle<ErrorResponse>(value)
        "ExportQuoteRequest" -> cycle<ExportQuoteRequest>(value)
        "TimelineClip" -> cycle<TimelineClip>(value)
        "Job" -> cycle<Job>(value)
        "JobEvent" -> cycle<JobEvent>(value)
        "Project" -> cycle<Project>(value)
        "ProjectBranch" -> cycle<ProjectBranch>(value)
        "ProjectList" -> cycle<ProjectList>(value)
        "Quote" -> cycle<Quote>(value)
        "ResearchReport" -> cycle<ResearchReport>(value)
        "Session" -> cycle<Session>(value)
        "Source" -> cycle<Source>(value)
        "UploadReservation" -> cycle<UploadReservation>(value)
        "Workspace" -> cycle<Workspace>(value)
        else -> error("Unknown contract schema $schema")
    }
    @Test fun allCanonicalSnapshotsAndCompatibilityBoundaries() {
        val legacyAnswer = FixedJSONValue(answer = "")
        assertNull(legacyAnswer.title)
        assertNull(legacyAnswer.bullets)
        assertEquals("{}", json.encodeToString(SafetyRecheckRequest()))
        val vectors = json.parseToJsonElement(resource("contract-vectors.json")).jsonObject
        val snapshots = vectors.getValue("snapshots").jsonArray
        val output = buildJsonObject {
            for (item in snapshots) {
                val row = item.jsonObject
                put(row.getValue("id").jsonPrimitive.content, typed(row.getValue("schema").jsonPrimitive.content, row.getValue("value")))
            }
        }
        for (item in vectors.getValue("invalid").jsonArray) {
            val row = item.jsonObject
            assertTrue("Accepted invalid ${row["id"]}", runCatching { typed(row.getValue("schema").jsonPrimitive.content, row.getValue("value")) }.isFailure)
        }
        for (item in vectors.getValue("expiry").jsonArray) {
            val row = item.jsonObject
            assertEquals(row.getValue("id").jsonPrimitive.content, row.getValue("expired").jsonPrimitive.boolean,
                ClientRules.quoteExpired(row.getValue("expires_at").jsonPrimitive.content, Instant.ofEpochMilli(row.getValue("now_ms").jsonPrimitive.long)))
        }
        val base = json.decodeFromString<Job>(resource("job.json"))
        for (item in vectors.getValue("event_admission").jsonArray) {
            val row = item.jsonObject
            val sequence = row.getValue("sequence").jsonPrimitive.long
            val job = base.copy(state = row.getValue("state").jsonPrimitive.content, event_cursor = "job_fixture:${row.getValue("cursor").jsonPrimitive.long}")
            val event = JobEvent("${row.getValue("job_id").jsonPrimitive.content}:$sequence", row.getValue("job_id").jsonPrimitive.content, sequence, "token", emptyMap(), "2026-11-14T20:00:00Z")
            assertEquals(row.getValue("id").jsonPrimitive.content, row.getValue("accept").jsonPrimitive.boolean, ClientRules.acceptEvent(job, event))
        }
        val report = json.decodeFromString<ResearchReport>(resource("report.json"))
        val sourceIDs = report.sources.map { it.id }.toSet()
        assertTrue(report.claims.all { !it.supported || (it.source_ids.isNotEmpty() && sourceIDs.containsAll(it.source_ids)) })
        val recovery = vectors.getValue("recovery").jsonObject
        assertEquals(base.event_cursor, recovery.getValue("resume_cursor").jsonPrimitive.content)
        assertTrue(recovery.getValue("next_sequence").jsonPrimitive.long > base.event_cursor.substringAfterLast(':').toLong())
        for (item in vectors.getValue("price_vectors").jsonArray) {
            val row = item.jsonObject
            fun percent(key: String) = row.getValue(key).jsonPrimitive.content.removePrefix("0.").toLong()
            val cost = row.getValue("delivered_cost_minor").jsonPrimitive.long + row.getValue("fixed_fee_minor").jsonPrimitive.long
            val denominator = row.getValue("gross_value_per_credit_minor").jsonPrimitive.content.toLong() * (100 - percent("channel_fee")) * (100 - percent("margin_target"))
            assertEquals(row.getValue("expected_credits").jsonPrimitive.long, (cost * 10000 + denominator - 1) / denominator)
        }
        val renewal = vectors.getValue("signed_url_renewal").jsonObject
        assertNotEquals(renewal.getValue("old").jsonObject.getValue("url"), renewal.getValue("renewed").jsonObject.getValue("url"))
        assertEquals(listOf("asset_id", "sha256"), renewal.getValue("persistent_identity_fields").jsonArray.map { it.jsonPrimitive.content })
        val invalidCount = vectors.getValue("invalid").jsonArray.size
        val result = buildJsonObject { put("language", "kotlin"); put("snapshots", output); put("expiry", 6); put("event_admission", 8); put("invalid", invalidCount); put("citations", true); put("recovery", true) }
        System.getenv("TULSHE_CONTRACT_OUTPUT")?.let { File(it).writeText(result.toString()) }
        println("PASS Kotlin: ${snapshots.size} typed shared snapshots, ${invalidCount} wire rejections, 6 expiry boundaries, 8 event admissions, citations/recovery")
    }
    private fun legacyTyped(schema: String, value: JsonElement): JsonElement = when (schema) {
        "ArtifactManifest" -> cycle<com.tulshe.contractlegacy.ArtifactManifest>(value)
        "Asset" -> cycle<com.tulshe.contractlegacy.Asset>(value)
        "Capabilities" -> cycle<com.tulshe.contractlegacy.Capabilities>(value)
        "CreditLot" -> cycle<com.tulshe.contractlegacy.CreditLot>(value)
        "Credits" -> cycle<com.tulshe.contractlegacy.Credits>(value)
        "ErrorResponse" -> cycle<com.tulshe.contractlegacy.ErrorResponse>(value)
        "Job" -> cycle<com.tulshe.contractlegacy.Job>(value)
        "JobEvent" -> cycle<com.tulshe.contractlegacy.JobEvent>(value)
        "Project" -> cycle<com.tulshe.contractlegacy.Project>(value)
        "ProjectList" -> cycle<com.tulshe.contractlegacy.ProjectList>(value)
        "Quote" -> cycle<com.tulshe.contractlegacy.Quote>(value)
        "ResearchReport" -> cycle<com.tulshe.contractlegacy.ResearchReport>(value)
        "Session" -> cycle<com.tulshe.contractlegacy.Session>(value)
        "Source" -> cycle<com.tulshe.contractlegacy.Source>(value)
        "UploadReservation" -> cycle<com.tulshe.contractlegacy.UploadReservation>(value)
        "Workspace" -> cycle<com.tulshe.contractlegacy.Workspace>(value)
        else -> error("Unknown legacy contract schema $schema")
    }
    @Test fun initialF0ConsumerReadsCurrentCompatibleAdditions() {
        val supported = setOf("ArtifactManifest", "Asset", "Capabilities", "CreditLot", "Credits", "ErrorResponse", "Job", "JobEvent", "Project", "ProjectList", "Quote", "ResearchReport", "Session", "Source", "UploadReservation", "Workspace")
        val rows = json.parseToJsonElement(resource("contract-vectors.json")).jsonObject.getValue("snapshots").jsonArray
        val output = buildJsonObject {
            for (item in rows) {
                val row = item.jsonObject
                val schema = row.getValue("schema").jsonPrimitive.content
                if (schema in supported) put(row.getValue("id").jsonPrimitive.content, legacyTyped(schema, row.getValue("value")))
            }
        }
        System.getenv("TULSHE_CONTRACT_LEGACY_OUTPUT")?.let { File(it).writeText(buildJsonObject { put("language", "kotlin"); put("snapshots", output) }.toString()) }
        assertTrue(output.keys.contains("additive-credits"))
        assertEquals(9007199254740991L, output.getValue("money-safe-integer").jsonObject.getValue("available_credits").jsonPrimitive.long)
    }

}
