package com.tulshe.app

import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.net.URI
import java.util.UUID

@Serializable data class JobPushTarget(val job_id:String,val workspace_id:String,val expected_user_id:String)
@Serializable data class DevicePushRequest(val installation_id:String,val device_secret:String,val binding_id:String,val revocation_secret:String,val client_revision:Long,val platform:String="android",val app_id:String,val token:String,val workspace_ids:List<String>,val permission:String="granted",val consent_version:String="push-job-status-v1") { override fun toString()="DevicePushRequest(redacted)" }
@Serializable data class DevicePushRevocation(val installation_id:String,val binding_id:String,val revocation_secret:String,val client_revision:Long,val workspace_id:String?=null) { override fun toString()="DevicePushRevocation(redacted)" }
@Serializable data class DevicePushState(val installationID:String,val deviceSecret:String,val revision:Long=0,val ownerUserID:String?=null,val activeUserID:String?=null,val sessionFingerprint:String="",val bindingID:String="",val revocationSecret:String="",val token:String?=null,val scopes:Map<String,List<String>> = emptyMap(),val pending:DevicePushRequest?=null,val registration:DevicePushRegistration?=null,val revocations:List<DevicePushRevocation> = emptyList(),val seen:List<String> = emptyList(),val status:String="Notifications off") { override fun toString()="DevicePushState(redacted)" }
typealias JobPushEnvelope=com.tulshe.sdk.JobPushPayload
typealias NativePushConfig=com.tulshe.sdk.PushConfiguration
typealias DevicePushRegistration=com.tulshe.sdk.PushRegistration
object PushWire { val json=Json{ignoreUnknownKeys=true;encodeDefaults=true;explicitNulls=false};fun registration(value:DevicePushRequest)=json.encodeToString(com.tulshe.sdk.PushRegistrationRequest(value.installation_id,value.device_secret,value.binding_id,value.revocation_secret,value.client_revision,value.platform,value.app_id,value.token,value.workspace_ids,value.permission,value.consent_version));fun revocation(value:DevicePushRevocation)=json.encodeToString(com.tulshe.sdk.PushRevokeRequest(value.binding_id,value.revocation_secret,value.client_revision,value.workspace_id)) }
object JobPushRules {
 private val opaque=Regex("[A-Za-z0-9_-]{1,128}")
 private val states=setOf("completed","partial","failed","cancelled")
 fun uuid(value:String)=runCatching{UUID.fromString(value).toString()==value.lowercase()}.getOrDefault(false)
 fun valid(value:JobPushEnvelope)=value.version=="1"&&uuid(value.event_id)&&uuid(value.installation_id)&&uuid(value.binding_id)&&opaque.matches(value.job_id)&&opaque.matches(value.workspace_id)&&value.state in states
 fun parse(data:Map<String,String>):JobPushEnvelope?=runCatching{JobPushEnvelope(data.getValue("version"),data.getValue("event_id"),data.getValue("installation_id"),data.getValue("binding_id"),data.getValue("job_id"),data.getValue("workspace_id"),data.getValue("state"))}.getOrNull()?.takeIf(::valid)
 fun shouldDisplay(value:JobPushEnvelope,state:DevicePushState,sessionPresent:Boolean,permission:Boolean):Boolean=valid(value)&&permission&&sessionPresent&&state.activeUserID!=null&&state.ownerUserID==state.activeUserID&&value.installation_id.equals(state.installationID,true)&&value.binding_id.equals(state.bindingID,true)&&value.workspace_id in state.scopes[state.activeUserID].orEmpty()&&value.event_id !in state.seen
 fun target(value:JobPushEnvelope,state:DevicePushState):JobPushTarget?=if(valid(value)&&value.installation_id.equals(state.installationID,true)&&value.binding_id.equals(state.bindingID,true)&&state.ownerUserID!=null&&value.workspace_id in state.scopes[state.ownerUserID].orEmpty())JobPushTarget(value.job_id,value.workspace_id,state.ownerUserID)else null
 fun link(target:JobPushTarget)="tulshe://job/${target.job_id}?workspace_id=${target.workspace_id}&expected_user_id=${target.expected_user_id}"
 fun parseLink(raw:String):JobPushTarget?=runCatching{val uri=URI(raw);if(uri.scheme!="tulshe"||uri.host!="job"||uri.userInfo!=null)return null;val job=uri.path.removePrefix("/");val query=uri.rawQuery?.split('&')?.mapNotNull{part->part.split('=',limit=2).takeIf{it.size==2}?.let{it[0] to it[1]}}?.toMap().orEmpty();val workspace=query["workspace_id"]?:return null;val user=query["expected_user_id"]?:return null;if(listOf(job,workspace,user).any{!opaque.matches(it)})return null;JobPushTarget(job,workspace,user)}.getOrNull()
}
