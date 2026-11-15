package com.tulshe.app
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.*
import androidx.compose.runtime.*
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
@Composable internal fun ResourceReport(resourceID:String,model:WorkspaceViewModel){var open by remember{mutableStateOf(false)};var reason by remember(resourceID){mutableStateOf("")};var message by remember(resourceID){mutableStateOf("")};var busy by remember{mutableStateOf(false)};val coroutine=rememberCoroutineScope();Column{TextButton(onClick={open=!open}){Text("Report this result")};if(open){OutlinedTextField(reason,{reason=it},label={Text("Describe the issue")});Text("Include only details needed to review this result.");Button(enabled=!busy&&reason.isNotBlank()&&reason.length<=2000,onClick={coroutine.launch{busy=true;try{model.api.request<JsonObject>("/v1/reports","POST",buildJsonObject{put("resource_id",resourceID);put("reason",reason)}.toString());message="Report received. Your result remains available.";reason=""}catch(error:Exception){model.handleError(error)}finally{busy=false}}}){Text("Send report")};Text(message)}}}
