package com.tulshe.app

import com.tulshe.sdk.Capabilities
import com.tulshe.sdk.Capability
import com.tulshe.sdk.Quote
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.doubleOrNull

object CreateChoices {
    val groups = linkedMapOf("text" to "Texts", "music" to "Music", "image" to "Images", "video" to "Videos", "research" to "Research")
    val difficulties = linkedMapOf("simple" to "Simple", "standard" to "Standard", "advanced" to "Advanced")
    fun task(group: String) = when (group) { "music" -> "song"; "image" -> "image"; "video" -> "video"; "research" -> "research"; else -> "text" }
    fun taskFor(capability: Capability) = if (capability.mode in setOf("research_brief", "deep_research")) "research" else capability.mode
    fun matchesGroup(capability: Capability, group: String) = when (group) {
        "text" -> capability.mode == "text"
        "music" -> capability.mode in setOf("song", "speech", "effects")
        "image" -> capability.mode == "image"
        "video" -> capability.mode == "video"
        "research" -> capability.mode in setOf("research_brief", "deep_research")
        else -> false
    }
}
data class CreateTerms(
    val capabilityID: String, val modelID: String, val releaseID: String, val route: String,
    val maxCredits: Long, val priceVersion: String, val routingVersion: String,
    val cancelTerms: String, val partialTerms: String, val dataHandlingTerms:String=""
) {
    fun matches(quote: Quote) = this == from(quote)
    companion object {
        fun from(quote: Quote) = CreateTerms(quote.capability_id, quote.model_id, quote.release_id, quote.route, quote.max_credits, quote.price_version, quote.routing?.version.orEmpty(), quote.cancel_terms.orEmpty(), quote.partial_terms.orEmpty(),quote.data_handling_terms.orEmpty())
        fun from(capability: Capability, catalog: Capabilities) = CreateTerms(capability.id, capability.model_id, capability.release_id, capability.route, capability.price_credits, catalog.price_version.orEmpty(), catalog.routing?.version.orEmpty(), capability.cancel_terms.orEmpty(), capability.partial_terms.orEmpty(),capability.data_handling_terms.orEmpty())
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
            if (automatic) row?.limitation else if (capability?.qualified == false) "Model quality for this route and difficulty has not been qualified." else null)
    }
    fun providerField(capability: Capability?, key: String) = (capability?.provider_details?.get(key) as? JsonPrimitive)?.contentOrNull.orEmpty()
    fun providerTermsReady(capability: Capability?) = capability?.external != true || (!capability.provider.isNullOrEmpty() && listOf("region", "policy_version", "retention").all { providerField(capability, it).isNotBlank() })
}

data class GenerationParameter(val id: String, val title: String, val type: String, val minimum: Double?, val maximum: Double?, val multiple: Double?, val options: List<String>, val defaultValue: JsonElement?)
object GenerationSettings {
    fun controls(capability: Capability?) = capability?.parameters?.toSortedMap()?.mapNotNull { (key, value) ->
        val schema = value as? JsonObject ?: return@mapNotNull null
        fun text(name: String) = (schema[name] as? JsonPrimitive)?.contentOrNull.orEmpty()
        fun number(name: String) = (schema[name] as? JsonPrimitive)?.doubleOrNull
        GenerationParameter(key, text("title").ifEmpty { key.replace('_',' ') }, text("type"), number("minimum"), number("maximum"), number("multipleOf"), (schema["enum"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }.orEmpty(), schema["default"])
    }.orEmpty()
    fun error(capability: Capability?, values: Map<String,JsonElement>): String? {
        for ((key, raw) in values) {
            val control = controls(capability).find { it.id == key } ?: return "The selected model does not support $key."
            val primitive = raw as? JsonPrimitive
            if (control.options.isNotEmpty() && primitive?.contentOrNull !in control.options) return "Choose an allowed ${control.title.lowercase()}."
            if (control.type in setOf("integer", "number")) {
                val value = primitive?.doubleOrNull
                if (primitive?.isString == true || value == null || !value.isFinite() || control.type == "integer" && kotlin.math.floor(value) != value) return "${control.title} must be a whole number."
                if (control.minimum != null && value < control.minimum) return "${control.title} must be at least ${control.minimum.toLong()}."
                if (control.maximum != null && value > control.maximum) return "${control.title} must be at most ${control.maximum.toLong()}."
                if (control.multiple != null && kotlin.math.abs(value/control.multiple-kotlin.math.round(value/control.multiple)) > 1e-8) return "${control.title} must be a multiple of ${control.multiple.toLong()}."
            }
        }
        return null
    }
    fun supportsImageReferences(capability: Capability?) = capability?.supports_reference_images == true && capability.inputs?.contains("image") == true
    fun imageInputError(capability: Capability?, assets: List<com.tulshe.sdk.Asset>): String? {
        if (assets.isEmpty()) return null
        if (!supportsImageReferences(capability)) return "This image model supports text prompts only. Remove attached files to create an image."
        if (assets.any { it.mime_type !in setOf("image/png", "image/jpeg") }) return "Choose a supported PNG or JPEG reference image."
        return null
    }
}
