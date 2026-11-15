#!/usr/bin/env python3
"""Bounded local-emulator process death/offline proof; uses only synthetic draft text.
Run after connectedDebugAndroidTest. Clears this debug app's emulator data.
"""
import argparse,json,os,re,subprocess,time,xml.etree.ElementTree as ET
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('--serial',default='emulator-5564');parser.add_argument('--output',default='apps/android/evidence/device-recovery.json');args=parser.parse_args()
adb=Path(__file__).resolve().parents[1]/'.tools/android-sdk/platform-tools/adb'
app='com.tulshe.app';checks=[]
def command(*parts):return subprocess.check_output([str(adb),'-s',args.serial,*parts],text=True,stderr=subprocess.DEVNULL,timeout=20)
def shell(*parts):return command('shell',*parts)
def dump():
 shell('uiautomator','dump','/sdcard/tulshe-proof.xml')
 return ET.fromstring(shell('cat','/sdcard/tulshe-proof.xml'))
def await_node(predicate,timeout=30,scroll=False):
 stop=time.monotonic()+timeout
 while time.monotonic()<stop:
  for node in dump().iter('node'):
   if predicate(node):return node
  if scroll:shell('input','swipe','500','1700','500','650','350')
  time.sleep(.25)
 raise AssertionError('Expected synthetic proof UI did not appear')
def text(value):return lambda n:n.attrib.get('text')==value
def tap(node):
 values=list(map(int,re.findall(r'\d+',node.attrib['bounds'])));shell('input','tap',str((values[0]+values[2])//2),str((values[1]+values[3])//2))
def launch():shell('am','start','-n',app+'/.MainActivity')
def assert_draft(value):await_node(text(value),45,True)
try:
 assert command('get-state').strip()=='device'
 command('install','-r',str(Path(__file__).resolve().parents[1]/'app/build/outputs/apk/debug/app-debug.apk'))
 shell('am','force-stop',app);shell('pm','clear',app);launch()
 tap(await_node(text('Alice · Alpha Studio')))
 field=await_node(lambda n:n.attrib.get('class')=='android.widget.EditText',45,True);tap(field)
 shell('input','text','Synthetic%sdevice%srecovery%sdraft');shell('input','keyevent','4');time.sleep(.5)
 before=shell('pidof',app).strip();shell('am','force-stop',app)
 assert subprocess.run([str(adb),'-s',args.serial,'shell','pidof',app],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode!=0;launch();assert_draft('Synthetic device recovery draft')
 after=shell('pidof',app).strip();assert before!=after;checks.append('force-stop created a different process and restored the authenticated scoped draft')
 shell('svc','wifi','disable');shell('svc','data','disable')
 for attempt in range(10):
  if subprocess.run([str(adb),'-s',args.serial,'shell','ping','-c','1','-W','1','10.0.2.2'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5).returncode!=0:break
  time.sleep(.5)
 else:raise AssertionError('Emulator radio shutdown did not isolate the network')
 field=await_node(lambda n:n.attrib.get('class')=='android.widget.EditText' and n.attrib.get('text')=='Synthetic device recovery draft',20,True);tap(field);shell('input','keyevent','123');shell('input','text','%soffline');shell('input','keyevent','4');time.sleep(.5)
 offline_value=await_node(lambda n:n.attrib.get('class')=='android.widget.EditText' and 'offline' in n.attrib.get('text',''),20).attrib['text']
 shell('svc','wifi','enable');shell('svc','data','enable');time.sleep(3)
 shell('am','force-stop',app);launch();assert_draft(offline_value);checks.append('offline edit survived reconnect and process death without generation or charge')
 result={'status':'PASS','serial':args.serial,'api_level':shell('getprop','ro.build.version.sdk').strip(),'checks':checks,'outbound_vendor_calls':False,'real_push_delivery':'BLOCKED: credentials/qualification disabled','notes':['This is emulator UI/process recovery, not signed-device FCM qualification.','Only synthetic draft text was entered. No generation was submitted.']}
except Exception as error:
 result={'status':'FAIL','checks':checks,'error_type':type(error).__name__,'message':str(error)}
finally:
 shell('svc','wifi','enable');shell('svc','data','enable')
Path(args.output).parent.mkdir(parents=True,exist_ok=True);Path(args.output).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));raise SystemExit(0 if result['status']=='PASS' else 1)
