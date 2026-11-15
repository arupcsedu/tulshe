import Foundation
@main struct PushSmoke {
 static func main() throws {
  let install=UUID().uuidString.lowercased(), binding=UUID().uuidString.lowercased(), event=UUID().uuidString.lowercased()
  let envelope=JobPushPayload(version:"1",event_id:event,installation_id:install,binding_id:binding,job_id:"job_alpha",workspace_id:"workspace_alpha",state:"completed")
  var state=NativePushDeviceState(installationID:install,deviceSecret:"private-device-secret")
  state.ownerUserID="user_alice";state.activeUserID="user_alice";state.bindingID=binding;state.scopes=["user_alice":["workspace_alpha"]]
  precondition(NativeJobPushRules.shouldDisplay(envelope,state:state,sessionPresent:true,permission:true))
  precondition(!NativeJobPushRules.shouldDisplay(envelope,state:state,sessionPresent:false,permission:true))
  precondition(!NativeJobPushRules.shouldDisplay(envelope,state:state,sessionPresent:true,permission:false))
  let target=NativeJobPushRules.target(envelope,state:state)!
  precondition(NativeJobPushRules.parseLink(NativeJobPushRules.link(target)!) == target)
  state.activeUserID="user_bob"
  precondition(!NativeJobPushRules.shouldDisplay(envelope,state:state,sessionPresent:true,permission:true))
  state.activeUserID="user_alice";state.seen=[event]
  precondition(!NativeJobPushRules.shouldDisplay(envelope,state:state,sessionPresent:true,permission:true))
  state.seen=[];state.bindingID=UUID().uuidString
  precondition(!NativeJobPushRules.shouldDisplay(envelope,state:state,sessionPresent:true,permission:true))
  precondition(!String(describing:state).contains("private-device-secret"))
  let ticket=NativePushRevocation(installation_id:install,binding_id:binding,revocation_secret:"private-revoke-secret",client_revision:2,workspace_id:nil)
  let wire=try JSONSerialization.jsonObject(with:JSONEncoder().encode(ticket.wire)) as! [String:Any]
  precondition(Set(wire.keys)==Set(["binding_id","revocation_secret","client_revision"]))
  precondition(!String(describing:ticket).contains("private-revoke-secret"))
  let privateLink=URL(string:"tulshe://job/job_alpha?workspace_id=workspace_alpha&expected_user_id=user%2Falice")!
  precondition(NativeJobPushRules.parseLink(privateLink)==nil)
  print("PASS: 11 portable Swift push privacy, account-binding, deduplication and wire checks; Apple SDK callbacks remain separate.")
 }
}
