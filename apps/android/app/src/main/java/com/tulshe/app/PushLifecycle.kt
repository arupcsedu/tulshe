package com.tulshe.app

import android.Manifest
import android.content.Context
import android.content.Intent
import android.app.NotificationManager
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.*
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.tulshe.sdk.SessionSnapshot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.UUID

object PushPreferences {
 private val json=Json{ignoreUnknownKeys=true;encodeDefaults=true;explicitNulls=false}
 private fun secret():String{val bytes=ByteArray(32);SecureRandom().nextBytes(bytes);return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)}
 @Synchronized fun read(context:Context):DevicePushState{val vault=SecureVault(context);return vault.get("push_device_v1")?.let{runCatching{json.decodeFromString<DevicePushState>(it)}.getOrNull()}?:DevicePushState(UUID.randomUUID().toString(),secret()).also{vault.put("push_device_v1",json.encodeToString(it))}}
 @Synchronized fun update(context:Context,transform:(DevicePushState)->DevicePushState):DevicePushState{val value=transform(read(context));SecureVault(context).put("push_device_v1",json.encodeToString(value));return value}
 fun permission(context:Context)=NotificationManagerCompat.from(context).areNotificationsEnabled()&&(Build.VERSION.SDK_INT<33||ContextCompat.checkSelfPermission(context,Manifest.permission.POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED)
 fun configured(context:Context)=BuildConfig.PUSH_ENABLED&&runCatching{FirebaseApp.getApps(context).isNotEmpty()||FirebaseApp.initializeApp(context)!=null}.getOrDefault(false)
 fun schedule(context:Context){val work=OneTimeWorkRequestBuilder<PushSyncWorker>().setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).setBackoffCriteria(BackoffPolicy.EXPONENTIAL,15,java.util.concurrent.TimeUnit.SECONDS).build();WorkManager.getInstance(context).enqueueUniqueWork("tulshe-push-sync",ExistingWorkPolicy.REPLACE,work)}
 private fun revoke(state:DevicePushState,revision:Long,workspace:String?=null):DevicePushRevocation?=state.registration?.let{DevicePushRevocation(it.installation_id,it.binding_id,state.revocationSecret,revision,workspace)}
 fun session(context:Context,userID:String?,sessionToken:String,authorized:List<String> = emptyList()){
  val fingerprint=if(sessionToken.isEmpty())"" else MessageDigest.getInstance("SHA-256").digest(sessionToken.toByteArray()).joinToString(""){"%02x".format(it)}
  val value=update(context){old->
   if(userID==null){val revision=old.revision+1;old.copy(revision=revision,activeUserID=null,sessionFingerprint="",pending=null,registration=null,revocations=old.revocations+listOfNotNull(revoke(old,revision)),status="Notifications off")}
   else{val scopes=old.scopes[userID].orEmpty().filter{it in authorized};val rebind=old.activeUserID!=userID;val disable=old.registration!=null&&(rebind||scopes.isEmpty());val changed=rebind||old.sessionFingerprint!=fingerprint||scopes!=old.scopes[userID].orEmpty();val revision=if(changed)old.revision+1 else old.revision;val ticket=if(disable)revoke(old,revision)else null;val binding=if(rebind||old.bindingID.isEmpty())UUID.randomUUID().toString()else old.bindingID;val key=if(rebind||old.revocationSecret.isEmpty())secret()else old.revocationSecret;old.copy(revision=if(ticket!=null)revision+1 else revision,ownerUserID=userID,activeUserID=userID,sessionFingerprint=fingerprint,bindingID=binding,revocationSecret=key,scopes=old.scopes+mapOf(userID to scopes),pending=null,registration=if(!disable&&old.ownerUserID==userID)old.registration else null,revocations=old.revocations+listOfNotNull(ticket),seen=if(old.ownerUserID==userID)old.seen else emptyList())}
  }
  if(userID==null){context.getSystemService(NotificationManager::class.java).cancelAll();if(configured(context)){val messaging=FirebaseMessaging.getInstance();messaging.isAutoInitEnabled=false;messaging.deleteToken()}}
  if(value.revocations.isNotEmpty()||userID!=null&&value.scopes[userID].orEmpty().isNotEmpty())schedule(context)
 }
 fun consent(context:Context,userID:String,workspace:String,enabled:Boolean){update(context){old->val revision=old.revision+1;val scopes=old.scopes[userID].orEmpty().toMutableSet().apply{if(enabled)add(workspace)else remove(workspace)}.toList();old.copy(revision=revision,scopes=old.scopes+mapOf(userID to scopes),pending=null,revocations=if(enabled)old.revocations else old.revocations+listOfNotNull(revoke(old,revision,workspace)),status=if(enabled)"Registration pending" else "Notifications off")};if(!enabled)context.getSystemService(NotificationManager::class.java).cancelAll();schedule(context)}
 fun token(context:Context,token:String,scheduleWork:Boolean=true){if(!BuildConfig.PUSH_ENABLED)return;val previous=read(context).token;update(context){old->if(old.token==token)old else old.copy(token=token,revision=old.revision+1,pending=null)};val state=read(context);if(scheduleWork&&previous!=token&&state.activeUserID!=null&&state.scopes[state.activeUserID].orEmpty().isNotEmpty())schedule(context)}
 @Synchronized fun present(context:Context,envelope:JobPushEnvelope,presenter:(JobPushTarget)->Unit){val state=read(context);if(!JobPushRules.shouldDisplay(envelope,state,SecureVault(context).get("session")!=null,permission(context)))return;val target=JobPushRules.target(envelope,state)?:return;update(context){it.copy(seen=(it.seen+envelope.event_id).takeLast(128))};presenter(target)}
 fun foreground(context:Context){val state=read(context);if(state.activeUserID==null)return;if(!permission(context)&&state.registration!=null){update(context){old->val revision=old.revision+1;old.copy(revision=revision,pending=null,registration=null,revocations=old.revocations+listOfNotNull(revoke(old,revision)),status="Notification permission is off")}};val current=read(context);if(current.revocations.isNotEmpty()||current.scopes[current.activeUserID].orEmpty().isNotEmpty())schedule(context)}
}

class PushSyncWorker(context:Context,parameters:WorkerParameters):CoroutineWorker(context,parameters){
 override suspend fun doWork():Result=withContext(Dispatchers.IO){
  val context=applicationContext;val api=TulsheAPI(SecureVault(context))
  try{
   for(ticket in PushPreferences.read(context).revocations){api.request<JsonObject>("/v1/push/installations/${ticket.installation_id}/revoke","POST",PushWire.revocation(ticket));PushPreferences.update(context){it.copy(revision=if(it.activeUserID!=null&&it.revision<=ticket.client_revision)ticket.client_revision+1 else it.revision,revocations=it.revocations.filter{value->value!=ticket})}}
   var state=PushPreferences.read(context);val owner=state.activeUserID
   if(owner==null||!PushPreferences.configured(context)||!PushPreferences.permission(context)||state.scopes[owner].orEmpty().isEmpty())return@withContext Result.success()
   val session=api.request<SessionSnapshot>("/v1/me");if(session.user.id!=owner)return@withContext Result.success()
   val config=api.request<NativePushConfig>("/v1/push/config");val platform=config.platforms.android
   if(config.consent_version!="push-job-status-v1"||!config.enabled||platform?.enabled!=true||BuildConfig.APPLICATION_ID !in platform.app_ids){PushPreferences.update(context){it.copy(status="Notifications unavailable in this environment")};return@withContext Result.success()}
   val scopes=state.scopes[owner].orEmpty().filter{id->session.workspaces.any{it.id==id}}
   if(scopes.isEmpty())return@withContext Result.success()
   val messaging=FirebaseMessaging.getInstance();messaging.isAutoInitEnabled=true
   val token=com.google.android.gms.tasks.Tasks.await(messaging.token,30,java.util.concurrent.TimeUnit.SECONDS)
   PushPreferences.token(context,token,false);state=PushPreferences.read(context)
   if(state.activeUserID!=owner||!PushPreferences.permission(context)||SecureVault(context).get("session")!=api.token)return@withContext Result.success()
   val latestScopes=state.scopes[owner].orEmpty().filter{id->session.workspaces.any{it.id==id}}
   if(latestScopes.isEmpty())return@withContext Result.success()
   if(latestScopes!=state.scopes[owner].orEmpty()){PushPreferences.update(context){if(it.activeUserID==owner)it.copy(revision=it.revision+1,scopes=it.scopes+mapOf(owner to latestScopes),pending=null)else it};state=PushPreferences.read(context)}
   val fingerprint=MessageDigest.getInstance("SHA-256").digest(api.token.toByteArray()).joinToString(""){"%02x".format(it)}
   if(state.sessionFingerprint!=fingerprint){PushPreferences.update(context){if(it.activeUserID==owner)it.copy(revision=it.revision+1,sessionFingerprint=fingerprint,pending=null)else it};state=PushPreferences.read(context)}
   val request=state.pending?:DevicePushRequest(state.installationID,state.deviceSecret,state.bindingID,state.revocationSecret,state.revision.coerceAtLeast(1),app_id=BuildConfig.APPLICATION_ID,token=token,workspace_ids=latestScopes)
   PushPreferences.update(context){if(it.revision==request.client_revision)it.copy(pending=request)else it}
   if(PushPreferences.read(context).revision!=request.client_revision)return@withContext Result.success()
   val registered=api.request<DevicePushRegistration>("/v1/push/installations","POST",PushWire.registration(request))
   PushPreferences.update(context){current->if(current.revision==request.client_revision&&current.activeUserID==owner)current.copy(registration=registered,pending=null,status="Job notifications on")else current}
   Result.success()
  }catch(error:Exception){if(error is ApiFailure&&error.status==401){PushPreferences.session(context,null,"");Result.success()}else if(error is ApiFailure&&error.status in setOf(400,403,404,409,422)){PushPreferences.update(context){it.copy(status="Notification registration needs refresh",pending=null)};Result.success()}else if(runAttemptCount<7)Result.retry()else Result.failure()}
 }
}

class TulsheMessagingService:com.google.firebase.messaging.FirebaseMessagingService(){
 override fun onNewToken(token:String){PushPreferences.token(this,token)}
 override fun onMessageReceived(message:com.google.firebase.messaging.RemoteMessage){
  if(!BuildConfig.PUSH_ENABLED)return
  val envelope=JobPushRules.parse(message.data)?:return
  if(!PushPreferences.permission(this)){PushPreferences.foreground(this);return}
  PushPreferences.present(this,envelope){target->
  val manager=getSystemService(NotificationManager::class.java)
  manager.createNotificationChannel(android.app.NotificationChannel("jobs","Creation updates",NotificationManager.IMPORTANCE_DEFAULT))
  val intent=Intent(this,MainActivity::class.java).setAction(Intent.ACTION_VIEW).setData(android.net.Uri.parse(JobPushRules.link(target)))
  val action=android.app.PendingIntent.getActivity(this,envelope.job_id.hashCode(),intent,android.app.PendingIntent.FLAG_UPDATE_CURRENT or android.app.PendingIntent.FLAG_IMMUTABLE)
  val notification=androidx.core.app.NotificationCompat.Builder(this,"jobs").setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle("Your creation has an update").setContentText("Open Tulshe to view it.").setVisibility(androidx.core.app.NotificationCompat.VISIBILITY_PRIVATE).setContentIntent(action).setAutoCancel(true).build()
  try{manager.notify(envelope.job_id.hashCode(),notification)}catch(_:SecurityException){PushPreferences.foreground(this)}
  }
 }
}
