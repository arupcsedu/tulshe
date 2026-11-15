package com.tulshe.app

import org.junit.Assert.*
import org.junit.Test
import java.time.Instant
import kotlinx.serialization.json.Json
import com.tulshe.sdk.Credits

class ClientRulesTest {
    @Test fun expiryIsExactAndMalformedQuotesFailClosed() {
        val expiry = "2026-11-14T20:00:00Z"
        assertFalse(ClientRules.quoteExpired(expiry, Instant.parse(expiry).minusMillis(1)))
        assertTrue(ClientRules.quoteExpired(expiry, Instant.parse(expiry)))
        assertTrue(ClientRules.quoteExpired("not-a-date"))
    }
    @Test fun deepLinksNeverAcceptSignedAssetURLsOrCrossAuthorityData() {
        assertEquals("job_fixture", ClientRules.safeDeepLink("tulshe://job/job_fixture")?.second)
        for (url in listOf("https://evil.test/job/one", "tulshe://asset/one?token=secret", "tulshe://job/one/two", "javascript:alert(1)")) assertNull(ClientRules.safeDeepLink(url))
    }
    @Test fun draftKeysKeepTenantsAndAccountsSeparate() {
        assertNotEquals(ClientRules.draftKey("alice", "alpha"), ClientRules.draftKey("alice", "beta"))
        assertNotEquals(ClientRules.draftKey("alice", "alpha"), ClientRules.draftKey("bob", "alpha"))
    }
    @Test fun integerMoneyAndCompatibleAdditionalFieldsRoundTrip() {
        val json = Json { ignoreUnknownKeys = true }
        val fixture = """{"workspace_id":"alpha","plan":"creator","price_version":"v1","available_credits":9007199254740991,"held_credits":20,"allowance_credits":100,"paid_credits":50,"lots":[],"transactions":[],"future_field":true}"""
        val credits = json.decodeFromString<Credits>(fixture)
        assertEquals(9007199254740991L, credits.available_credits)
        assertEquals(20L, credits.held_credits)
    }
}
