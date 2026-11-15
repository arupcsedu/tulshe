package com.tulshe.app

import android.Manifest
import android.os.Build
import android.content.Intent
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

@Composable internal fun JobNotificationSettings(state:StudioState,model:WorkspaceViewModel){
 val context=LocalContext.current;val coroutine=rememberCoroutineScope()
 var config by remember(state.session?.user?.id){mutableStateOf<NativePushConfig?>(null)}
 var preference by remember(state.session?.user?.id,state.workspaceID){mutableStateOf(PushPreferences.read(context))}
 val user=state.session?.user?.id?:return
 val ready=BuildConfig.PUSH_ENABLED&&config?.consent_version=="push-job-status-v1"&&config?.enabled==true&&config?.platforms?.android?.let{it.enabled&&BuildConfig.APPLICATION_ID in it.app_ids}==true&&PushPreferences.configured(context)
 fun update(allowed:Boolean){PushPreferences.consent(context,user,state.workspaceID,allowed);preference=PushPreferences.read(context)}
 val permission=rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()){granted->update(granted)}
 LaunchedEffect(user,state.workspaceID){config=runCatching{model.api.request<NativePushConfig>("/v1/push/config")}.getOrNull();preference=PushPreferences.read(context)}
 Column(verticalArrangement=Arrangement.spacedBy(10.dp)){
  Text("Job notifications",style=MaterialTheme.typography.titleLarge)
  Text("Get a generic alert when your jobs finish. Prompts, outputs and download links are never included.",style=MaterialTheme.typography.bodySmall)
  val checked=state.workspaceID in preference.scopes[user].orEmpty()
  Row{Switch(checked,onCheckedChange={enabled->if(!enabled)update(false)else if(PushPreferences.permission(context))update(true)else if(Build.VERSION.SDK_INT>=33)permission.launch(Manifest.permission.POST_NOTIFICATIONS)},enabled=ready||checked,modifier=Modifier.testTag("job-notifications-toggle"));Text("Notify me about this workspace")}
  if(!ready)Text("Notifications are unavailable in this build or environment.",style=MaterialTheme.typography.bodySmall)else Text(preference.status,style=MaterialTheme.typography.bodySmall)
  if(ready&&!PushPreferences.permission(context))TextButton(onClick={context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,context.packageName))}){Text("Open notification settings")}
  if(ready)TextButton(onClick={PushPreferences.foreground(context);preference=PushPreferences.read(context)}){Text("Refresh notification status")}
 }
}
