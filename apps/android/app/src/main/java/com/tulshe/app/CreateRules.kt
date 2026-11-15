package com.tulshe.app

import com.tulshe.sdk.Capabilities
import com.tulshe.sdk.Capability
import com.tulshe.sdk.Quote
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

object CreateChoices {
    val groups = linkedMapOf("text" to "Texts", "music" to "Music", "video" to "Videos", "research" to "Research")
    val difficulties = linkedMapOf("simple" to "Simple", "standard" to "Standard", "advanced" to "Advanced")
    fun task(group: String) = when (group) { "music" -> "song"; "video" -> "video"; "research" -> "research"; else -> "text" }
    fun taskFor(capability: Capability) = if (capability.mode in setOf("research_brief", "deep_research")) "research" else capability.mode
    fun matchesGroup(capability: Capability, group: String) = when (group) {
        "text" -> capability.mode == "text"
        "music" -> capability.mode in setOf("song", "speech", "effects")
        "video" -> capability.mode == "video"
        "research" -> capability.mode in setOf("research_brief", "deep_research")
        else -> false
    }
}
data class CreateTerms(
    val capabilityID: String, val modelID: String, val releaseID: String, val route: String,
    val maxCredits: Long, val priceVersion: String, val routingVersion: String,
    val cancelTerms: String, val partialTerms: String
) {
    fun matches(quote: Quote) = this == from(quote)
    companion object {
        fun from(quote: Quote) = CreateTerms(quote.capability_id, quote.model_id, quote.release_id, quote.route, quote.max_credits, quote.price_version, quote.routing?.version.orEmpty(), quote.cancel_terms.orEmpty(), quote.partial_terms.orEmpty())
        fun from(capability: Capability, catalog: Capabilities) = CreateTerms(capability.id, capability.model_id, capability.release_id, capability.route, capability.price_credits, catalog.price_version.orEmpty(), catalog.routing?.version.orEmpty(), capability.cancel_terms.orEmpty(), capability.partial_terms.orEmpty())
    }
}
data class CreatePreview(val capability: Capability?, val terms: CreateTerms?, val available: Boolean, val reason: String, val limitation: String?)
object NativeCreateRules {
    fun preview(catalog: Capabilities?, group: String, difficulty: String, selectedID: String): CreatePreview {
        if (catalog == null) return CreatePreview(null, null, false, "Loading available models and maximum credits.", null)
        val automatic = selectedID == "auto"
        val row = catalog.routing?.auto_routes?.find { it.mode_group == group && it.task_type == CreateChoices.task(group) && it.difficulty == difficulty }
        val id = if (automatic) row?.capability_id else selectedID
        val capability = catalog.capabilities.find { it.id == id && CreateChoices.matchesGroup(it, group) }
        val eligible = capability != null && capability.available != false && capability.readiness != "blocked" && (!automatic || row?.available == true && capability.external != true)
        return CreatePreview(capability, capability?.let { CreateTerms.from(it, catalog) }, eligible,
            if (automatic) row?.reason ?: "Auto routing is unavailable. Choose an available model." else capability?.unavailable_reason ?: "Your selected model stays pinned.",
            if (automatic) row?.limitation else if (capability?.qualified == false) "This development fixture does not establish model quality for this difficulty." else null)
    }
    fun providerField(capability: Capability?, key: String) = (capability?.provider_details?.get(key) as? JsonPrimitive)?.contentOrNull.orEmpty()
    fun providerTermsReady(capability: Capability?) = capability?.external != true || (!capability.provider.isNullOrEmpty() && listOf("region", "policy_version", "retention").all { providerField(capability, it).isNotBlank() })
}
