import Foundation
@main struct LegacyContractVectors {
 static func main() throws {
  let root = URL(fileURLWithPath: CommandLine.arguments[1])
  let rows = (try JSONSerialization.jsonObject(with: Data(contentsOf: root.appendingPathComponent("contract-vectors.json"))) as! [String:Any])["snapshots"] as! [[String:Any]]
  let decoder=JSONDecoder(), encoder=JSONEncoder()
  func cycle<T:Codable>(_ type:T.Type,_ value:Any)throws->Any {
   let item=try decoder.decode(type,from:JSONSerialization.data(withJSONObject:value))
   return try JSONSerialization.jsonObject(with:encoder.encode(item))
  }
  var output:[String:Any]=[:]
  for row in rows {
   let value:Any
   switch row["schema"] as! String {
   case "ArtifactManifest": value=try cycle(ArtifactManifest.self,row["value"]!)
   case "Asset": value=try cycle(Asset.self,row["value"]!)
   case "Capabilities": value=try cycle(Capabilities.self,row["value"]!)
   case "CreditLot": value=try cycle(CreditLot.self,row["value"]!)
   case "Credits": value=try cycle(Credits.self,row["value"]!)
   case "ErrorResponse": value=try cycle(ErrorResponse.self,row["value"]!)
   case "Job": value=try cycle(Job.self,row["value"]!)
   case "JobEvent": value=try cycle(JobEvent.self,row["value"]!)
   case "Project": value=try cycle(Project.self,row["value"]!)
   case "ProjectList": value=try cycle(ProjectList.self,row["value"]!)
   case "Quote": value=try cycle(Quote.self,row["value"]!)
   case "ResearchReport": value=try cycle(ResearchReport.self,row["value"]!)
   case "Session": value=try cycle(Session.self,row["value"]!)
   case "Source": value=try cycle(Source.self,row["value"]!)
   case "UploadReservation": value=try cycle(UploadReservation.self,row["value"]!)
   case "Workspace": value=try cycle(Workspace.self,row["value"]!)
   default: continue
   }
   output[row["id"] as! String]=value
  }
  try JSONSerialization.data(withJSONObject:["language":"swift","snapshots":output],options:[.sortedKeys]).write(to:URL(fileURLWithPath:CommandLine.arguments[2]))
  print("PASS initial F0 Swift consumer: \(output.count) current snapshots decoded, additive fields ignored; historical encoder scope documented")
 }
}
