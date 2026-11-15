package com.tulshe.app
import org.junit.Assert.*
import org.junit.Test
import kotlinx.serialization.json.*
import java.util.UUID
class PushRulesTest {
 private val install=UUID.randomUUID().toString();private val binding=UUID.randomUUID().toString();private val event=UUID.randomUUID().toString()
 private val envelope=JobPushEnvelope("1",event,install,binding,"job_alpha","workspace_alpha","completed")
 private val state=DevicePushState(install,"device-secret",ownerUserID="user_alice",activeUserID="user_alice",bindingID=binding,scopes=mapOf("user_alice" to listOf("workspace_alpha")))
 @Test fun opaqueMinimalPayloadIsAcceptedOnlyForActiveOptedInOwner(){assertTrue(JobPushRules.shouldDisplay(envelope,state,true,true));assertFalse(JobPushRules.shouldDisplay(envelope,state,false,true));assertFalse(JobPushRules.shouldDisplay(envelope,state,true,false));assertFalse(JobPushRules.shouldDisplay(envelope,state.copy(activeUserID="user_bob"),true,true));assertFalse(JobPushRules.shouldDisplay(envelope,state.copy(scopes=emptyMap()),true,true))}
 @Test fun staleBindingAndDuplicateEventCannotNotify(){assertFalse(JobPushRules.shouldDisplay(envelope.copy(binding_id=UUID.randomUUID().toString()),state,true,true));assertFalse(JobPushRules.shouldDisplay(envelope,state.copy(seen=listOf(event)),true,true))}
 @Test fun malformedOrPrivateURLIdentifiersAreRejected(){assertFalse(JobPushRules.valid(envelope.copy(job_id="https://private.example/download?token=secret")));assertFalse(JobPushRules.valid(envelope.copy(state="processing")));assertFalse(JobPushRules.valid(envelope.copy(version="2")))}
 @Test fun notificationDeepLinkRetainsExpectedAccountAndWorkspace(){val target=JobPushRules.target(envelope,state)!!;assertEquals(target,JobPushRules.parseLink(JobPushRules.link(target)));assertNull(JobPushRules.parseLink("tulshe://job/job_alpha?workspace_id=workspace_alpha&expected_user_id=user%2Falice"));assertNull(JobPushRules.target(envelope,state.copy(bindingID=UUID.randomUUID().toString())))}
 @Test fun registrationWireIncludesConsentAndPlatformWithoutDebugSecrets(){val request=DevicePushRequest(install,"device-secret",binding,"revoke-secret",3,app_id="com.tulshe.app",token="provider-token",workspace_ids=listOf("workspace_alpha"));val json=Json.parseToJsonElement(PushWire.registration(request)).jsonObject;assertEquals("android",json["platform"]?.jsonPrimitive?.content);assertEquals("granted",json["permission"]?.jsonPrimitive?.content);assertEquals("push-job-status-v1",json["consent_version"]?.jsonPrimitive?.content);assertFalse(request.toString().contains("provider-token"));assertFalse(request.toString().contains("device-secret"))}
 @Test fun revocationWireContainsOnlyScopedCredentialFields(){val ticket=DevicePushRevocation(install,binding,"revoke-secret",4);val json=Json.parseToJsonElement(PushWire.revocation(ticket)).jsonObject;assertEquals(setOf("binding_id","revocation_secret","client_revision"),json.keys);assertFalse(ticket.toString().contains("revoke-secret"))}
}
