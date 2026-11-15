package com.tulshe.app

import com.tulshe.sdk.*
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test

class NativeCreateRulesTest {
    private val json = Json { ignoreUnknownKeys = true }
    private inline fun <reified T> fixture(name: String): T = json.decodeFromString(requireNotNull(javaClass.classLoader?.getResourceAsStream(name)).bufferedReader().use { it.readText() })
    private val catalog: Capabilities get() = fixture("capabilities.json")
    private val quote: Quote get() = fixture("quote.json")

    @Test fun defaultsAreTextAutoAndStandard() {
        val state = StudioState()
        assertEquals("text", state.modeGroup); assertEquals("auto", state.capabilityID); assertEquals("standard", state.difficulty)
        assertEquals(listOf("Texts", "Music", "Images", "Videos", "Research"), CreateChoices.groups.values.toList())
    }
    @Test fun automaticPreviewUsesServerRowsAndDisclosesLimitedDifficulty() {
        val basic = NativeCreateRules.preview(catalog, "text", "simple", "auto")
        val advanced = NativeCreateRules.preview(catalog, "text", "advanced", "auto")
        assertEquals("text-standard", basic.capability?.id); assertEquals(basic.capability?.id, advanced.capability?.id)
        assertFalse(advanced.limitation.isNullOrBlank())
        assertEquals("song-standard", NativeCreateRules.preview(catalog, "music", "standard", "auto").capability?.id)
        assertEquals("research-deep", NativeCreateRules.preview(catalog, "research", "advanced", "auto").capability?.id)
    }
    @Test fun unavailableAutoAndMissingExplicitSelectionNeverFallThrough() {
        val blocked = catalog.copy(routing = catalog.routing!!.copy(auto_routes = catalog.routing!!.auto_routes.map { if (it.mode_group == "video") it.copy(capability_id = null, available = false) else it }))
        val preview = NativeCreateRules.preview(blocked, "video", "standard", "auto")
        assertFalse(preview.available); assertNull(preview.capability)
        assertFalse(NativeCreateRules.preview(catalog, "text", "standard", "removed-model").available)
    }
    @Test fun explicitModelStaysPinnedWhenDifficultyChanges() {
        val preview = NativeCreateRules.preview(catalog, "research", "advanced", "research-brief")
        assertEquals("research-brief", preview.capability?.id)
        val speech = NativeCreateRules.preview(catalog, "music", "standard", "speech-standard")
        assertEquals("speech", CreateChoices.taskFor(requireNotNull(speech.capability)))
    }
    @Test fun changedPricesModelsPoliciesAndTermsCannotAutoSubmit() {
        val visible = requireNotNull(NativeCreateRules.preview(catalog, "text", "standard", "auto").terms)
        assertTrue(visible.matches(quote))
        val altered = listOf(quote.copy(max_credits = quote.max_credits + 1), quote.copy(model_id = "other"), quote.copy(release_id = "new-release"), quote.copy(route = "another-provider"), quote.copy(price_version = "new-price"), quote.copy(cancel_terms = "Different cancellation terms"), quote.copy(partial_terms = "Different partial terms"), quote.copy(routing = quote.routing!!.copy(version = "new-policy")))
        altered.forEach { assertFalse(visible.matches(it)) }
    }
    @Test fun autoNeverSelectsExternalAndExternalRequiresCompleteConsentScope() {
        val external = catalog.capabilities.first().copy(id = "external", external = true, provider = "fixture-provider")
        val manipulated = catalog.copy(capabilities = catalog.capabilities + external, routing = catalog.routing!!.copy(auto_routes = catalog.routing!!.auto_routes.map { if (it.mode_group == "text") it.copy(capability_id = "external") else it }))
        assertFalse(NativeCreateRules.preview(manipulated, "text", "standard", "auto").available)
        assertFalse(NativeCreateRules.providerTermsReady(external))
        assertTrue(NativeCreateRules.providerTermsReady(external.copy(provider_details = mapOf("region" to JsonPrimitive("us"), "policy_version" to JsonPrimitive("v1"), "retention" to JsonPrimitive("Local only")))))
    }
    @Test fun freshInsufficientFundsBlockButAnAttemptedSubmissionCanBeRecovered() {
        val session: Session = fixture("session.json")
        val credits: Credits = fixture("credits.json")
        val state = StudioState(session = SessionSnapshot(session.user, session.csrf_token, session.workspaces), workspaceID = session.workspaces.first().id, catalog = catalog, capabilities = catalog.capabilities, wallet = credits.copy(available_credits = 0), prompt = "A private draft")
        assertFalse(state.canGenerate)
        assertTrue(state.copy(quote = quote, submissionAttempted = true).canGenerate)
    }
    @Test fun pendingRecoveryDoesNotRequireCurrentCatalogModelOrDraft() {
        val session: Session = fixture("session.json")
        val restored = StudioState(session = SessionSnapshot(session.user, session.csrf_token, session.workspaces), workspaceID = session.workspaces.first().id, capabilityID = "removed-model", submissionAttempted = true)
        assertNull(restored.shownTerms)
        assertTrue(restored.canGenerate)
        assertFalse(restored.copy(submissionAttempted = false).canGenerate)
    }

    @Test fun imageControlsFollowDeclaredBoundsAndFailClosedOnReferences() {
        val image = catalog.capabilities.first().copy(id = "image-flux-klein", mode = "image", inputs = listOf("text"), supports_reference_images = false, parameters = mapOf("width" to buildJsonObject { put("type", "integer"); put("minimum",256); put("maximum",1024); put("multipleOf",32) }, "seed" to buildJsonObject { put("type","integer"); put("minimum",0); put("maximum",2147483647) }))
        assertTrue(CreateChoices.matchesGroup(image,"image"))
        assertNull(GenerationSettings.error(image,mapOf("width" to JsonPrimitive(512),"seed" to JsonPrimitive(0))))
        assertNotNull(GenerationSettings.error(image,mapOf("width" to JsonPrimitive(513))))
        assertNotNull(GenerationSettings.error(image,mapOf("seed" to JsonPrimitive(-1))))
        assertFalse(GenerationSettings.supportsImageReferences(image))
    }

}
