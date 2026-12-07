import assert from 'node:assert/strict';
import {narratorInventory, resumeTarget, voiceGroups, lectureGenerations, LectureAudio, blockWindow, coversBlocks, preferredNarrator} from '../ailectures/static/lecture-audio.mjs';
import {Player} from '../ailectures/static/player.mjs';

const installed = {id:'other-recording',variant:'other',spoken_sha256:'spoken',complete:true,pages:['One.','Two.'],segments:[{index:0,duration:2},{index:1,duration:3}]};
const row = {id:'stories:001000',revision:'current',spoken_sha256:'spoken',recordings:[installed],title:'Story',origin:{release:'source'}};
const choice = {profile:'kokoro',voice:'af_alloy',speed:1,variant:'selected'};
assert.equal(resumeTarget(row,{spoken_sha256:'older',anchor_word:3},['One.','Two.']),null);
assert.equal(resumeTarget(row,{spoken_sha256:'spoken',anchor_word:3},['One two.','Three four.']).index,1);
const pending = {id:'job',lecture_id:row.id,revision:row.revision,spoken_sha256:row.spoken_sha256,state:'running',variant:'selected',speed:1,inventory:{states:['ready','rendering']}};
assert.deepEqual(narratorInventory(choice,row,[],['One.','Two.']).states,['missing','missing']);
assert.deepEqual(narratorInventory(choice,row,[{...pending,revision:'old'}],['One.','Two.']).states,['ready','rendering']);
assert.deepEqual(narratorInventory(choice,row,[pending],['One.','Two.']).states,['ready','rendering']);
assert.equal(narratorInventory({...choice,recording_id:installed.id},row,[pending],[]).recording,installed);

const elements = new Map();
const element = (id) => {
  if (!elements.has(id)) elements.set(id,{value:'1',textContent:'',hidden:false});
  return elements.get(id);
};
const audio = {
  currentTime:0,paused:true,src:null,
  pause(){this.paused=true;},load(){},
  removeAttribute(name){this[name]=null;},getAttribute(name){return this[name];},
  play(){this.paused=false;return Promise.resolve();},
};
elements.set('audio',audio);
globalThis.document = {getElementById:element,querySelector:()=>null};
globalThis.window = {addEventListener(){}};
globalThis.localStorage = {getItem:()=>null,setItem(){}};
const player = new Player({checkpoint(){},message(){},next(){}});
player.open(row,null,installed.id);
assert.equal(player.recording,installed);
// An explicit ungenerated selection must clear another available narrator.
player.open(row,null,false);
assert.equal(player.recording,null);
assert.equal(audio.src,null);
let requested = null;
player.requestMissing = (index,seconds) => {requested={index,seconds};};
player.play(0,0);
assert.deepEqual(requested,{index:0,seconds:0});
assert.equal(audio.paused,true);
const partial = {...installed,id:'selected-recording',complete:false,segments:[{index:0,duration:2,url:'/selected/0'}]};
requested = null;
player.open({...row,recordings:[partial]},{spoken_sha256:'spoken',recording_id:partial.id,segment:1,seconds:0.5},partial.id);
assert.equal(requested,null); // Opening a page is never an implicit generation request.
player.play(1,0.5);
assert.deepEqual(requested,{index:1,seconds:0.5});
assert.equal(audio.paused,true);
console.log('Voice-specific readiness, explicit selection, and missing-block requests passed');


// A discovered catalog should not flood the primary selector.
const catalogChoices = [
  {...choice,key:'kokoro-default',profile_default:true},
  {key:'prepared',label:'Prepared voice',recording_id:installed.id},
  ...Array.from({length:50},(_,index)=>({key:'extra-'+index,profile:'kokoro',variant:'extra-'+index})),
];
const shortlist = voiceGroups(catalogChoices,row,[],['One.','Two.'],'kokoro-default');
assert.deepEqual(shortlist.flatMap(group=>group.choices.map(choice=>choice.key)),['prepared','kokoro-default']);
assert.ok(voiceGroups(catalogChoices,row,[],['One.','Two.'],'extra-20').some(group=>group.choices.some(choice=>choice.key==='extra-20')));
const unrelated = {...pending,id:'unrelated',lecture_id:'another:001000',state:'running'};
const anotherVoice = {...pending,id:'another-voice',variant:'different',revision:'previous',state:'running'};
const stopped = {...pending,id:'stopped',state:'cancelled'};
assert.deepEqual(lectureGenerations([unrelated,anotherVoice,stopped],row.id).map(job=>job.id),['another-voice']);
assert.deepEqual(lectureGenerations([stopped],row.id,new Set(['stopped'])).map(job=>job.id),['stopped']);

// Stopping another voice must target its job without changing playback or pending play.
const controller = Object.create(LectureAudio.prototype);
Object.assign(controller,{row,choices:[{...choice,key:'selected'}],select:{value:'selected'},
  jobs:[anotherVoice],stopping:new Set(),recentlyStopped:new Set(),epoch:7,pending:{index:1},
  player:{audio:{pause(){throw new Error('Cancelling another voice paused playback');}}},
  render(){},generationList(){},async poll(){},message(){}});
let cancelledURL;
globalThis.fetch = async (url,options)=>{
  cancelledURL=url;
  assert.equal(options.method,'DELETE');
  return {ok:true,json:async()=>({id:anotherVoice.id,state:'cancelled'})};
};
await controller.cancel(anotherVoice);
assert.ok(cancelledURL.endsWith('/another-voice'));
assert.equal(controller.jobs[0].state,'cancelled');
assert.deepEqual(controller.pending,{index:1});
assert.equal(controller.epoch,7);
assert.ok(controller.recentlyStopped.has(anotherVoice.id));
console.log('Voice shortlist and cancellation independent of the selected voice passed');

assert.deepEqual(blockWindow(3,10),[3]);
assert.deepEqual(blockWindow(3,10,2),[3,4,5]);
assert.deepEqual(blockWindow(8,10,2),[8,9]);
assert.deepEqual(blockWindow(0,20,-1),[0]);
assert.ok(coversBlocks({state:'running',requested_blocks:[1,2]},[2]));
assert.ok(coversBlocks({state:'running',requested_blocks:null},[5]));
assert.equal(coversBlocks({state:'cancelled',requested_blocks:null},[5]),false);
assert.equal(coversBlocks({state:'ready',requested_blocks:[1]},[2]),false);
// The same end-of-block event composes with the continuation checkbox.
let playedNext=null;
player.save=()=>{};
player.play=(index)=>{playedNext=index;};
player.index=0;
player.continueBlocks=()=>false;
audio.onended();
assert.equal(playedNext,null);
player.continueBlocks=()=>true;
audio.onended();
assert.equal(playedNext,1);
console.log('Bounded lookahead and saved continuation choices passed');

const sparse={...installed,id:'sparse',complete:false,segments:[installed.segments[0]]};
assert.deepEqual(narratorInventory({...choice,recording_id:sparse.id},{...row,recordings:[sparse]},[{...pending,inventory:{states:['missing','ready']}}],['One.','Two.']).states,['ready','ready']);

// A new voice can submit while the previous voice's request is still returning.
const comparison = Object.create(LectureAudio.prototype);
const voices = [{...choice,key:'first'}, {...choice,key:'second',profile:'alternate',voice:'am_echo',variant:'alternate'}];
Object.assign(comparison,{row,choices:voices,select:{value:'first'},jobs:[],views:new Map(),epoch:0,
  data:{tools_available:true},pages:['One.','Two.'],cache:{},continueBlocks:{checked:false},
  player:{row:null,index:0,recording:null,open(next){this.row=next;},position(){return null;}},
  render(){},message(){}});
comparison.choose(false);
const replies=[];
globalThis.fetch = async (url,options)=>new Promise(resolve=>replies.push({resolve,payload:JSON.parse(options.body)}));
const firstRequest=comparison.prepare(false,[1]);
comparison.select.value='second';
comparison.choose();
const secondRequest=comparison.prepare(false,[1]);
assert.equal(replies.length,2);
const receipt=(id,selected)=>({id,lecture_id:row.id,revision:row.revision,spoken_sha256:row.spoken_sha256,variant:selected.variant,speed:1,state:'queued',requested_blocks:[1],inventory:{states:['missing','queued']}});
replies[0].resolve({ok:true,json:async()=>receipt('first',voices[0])});
await firstRequest;
assert.equal(comparison.submitting,true);
replies[1].resolve({ok:true,json:async()=>receipt('second',voices[1])});
await secondRequest;
assert.equal(comparison.submitting,false);
assert.equal(replies[1].payload.profile,'alternate');
console.log('Rapid voice switching keeps both scoped generation requests responsive');

const primary = {key:'preferred',profile:'preferred',profile_default:true,recording_id:'partial',aliases:['recording:old-import']};
const readyOther = {key:'other',profile:'other',profile_default:true,recording_id:'full',recording_complete:true};
assert.equal(preferredNarrator([readyOther,primary],{preferred_profile:'preferred',default_profile:'preferred'}).key,'other');
assert.equal(preferredNarrator([readyOther,primary],{preferred_profile:'preferred'},{remembered:'other'}).key,'other');
assert.equal(preferredNarrator([readyOther,primary],{preferred_profile:'preferred'},{remembered:'recording:old-import'}).key,'preferred');
assert.equal(preferredNarrator([primary,readyOther],{}).key,'other');
console.log('Prepared audio takes priority over unprepared defaults; explicit prepared choices are retained');

// Fully prepared lectures continue without granting permission to synthesize.
const preferences=new Map();
globalThis.localStorage={getItem:key=>preferences.get(key)??null,setItem:(key,value)=>preferences.set(key,value)};
const prepared=Object.create(LectureAudio.prototype);
const preparedChoice={...choice,key:'prepared',recording_id:installed.id};
const played=[];const notices=[];
Object.assign(prepared,{row,choices:[preparedChoice],select:{value:'prepared'},jobs:[],views:new Map(),epoch:0,
  pages:installed.pages,data:{tools_available:true},continueBlocks:{checked:false},ahead:{value:1},
  player:{row:null,index:0,recording:null,position(){return null;},open(value,progress,id){this.row=value;this.recording=value.recordings.find(r=>r.id===id);},play(...args){played.push(args);}},
  render(){},message:text=>notices.push(text),prepare(){throw Error('Prepared continuation requested generation');}});
prepared.choose(false);
assert.equal(prepared.continueBlocks.checked,true);
prepared.queueAhead(0);
prepared.playPrepared(0,0);assert.deepEqual(played,[[0,0]]);
preferences.set('ailectures:continue-blocks','false');
prepared.choose(false);assert.equal(prepared.continueBlocks.checked,false);
prepared.player.recording=null;
prepared.playPrepared();assert.equal(played.length,1);assert.equal(notices.length,1);
console.log('Prepared-lecture defaults respect single-block preferences and never request missing speech');

// Browsing a lecture whose options never take ownership leaves the playing
// lecture's continuation/polling controller alive.
let abandonedOptions;
globalThis.fetch=async()=>({ok:true,json:async()=>({jobs:[]})});
const owner=prepared.player.lectureController;
owner.dispose=()=>{owner.disposed=true;};
const abandoned=Object.create(LectureAudio.prototype);
Object.assign(abandoned,{player:prepared.player,active:()=>false,jobsURL:()=>'/jobs',
  loadOptions:()=>new Promise(resolve=>{abandonedOptions=resolve;})});
const initializing=abandoned.initialize();
assert.equal(prepared.player.lectureController,owner);assert.equal(owner.disposed,undefined);
abandonedOptions();await initializing;
assert.equal(prepared.player.lectureController,owner);assert.equal(owner.disposed,undefined);
const replacement=Object.create(LectureAudio.prototype);
Object.assign(replacement,{...prepared,player:prepared.player,continueBlocks:{checked:false}});
replacement.choose(false);
assert.equal(owner.disposed,true);assert.equal(prepared.player.lectureController,replacement);
console.log('Pending or abandoned lecture browsing preserves the playing controller until ownership transfers');

// Browsing and changing the preview voice cannot replace a playing lecture.
const preview=Object.create(LectureAudio.prototype);
const oldOwner={dispose(){throw Error('Browsing disposed the playing controller');}};
const oldPlayer={row:{id:'elsewhere:001000'},index:7,lectureController:oldOwner,
  open(){throw Error('Browsing opened another recording');}};
Object.assign(preview,{row,player:oldPlayer,choices:[preparedChoice],select:{value:'prepared'},
  epoch:0,pages:installed.pages,render(){},progress:null});
preview.choose(false);
preview.choose();
assert.equal(oldPlayer.lectureController,oldOwner);
assert.equal(oldPlayer.index,7);
oldPlayer.row = { ...row, revision: "earlier" };
preview.choose(false);
assert.equal(oldPlayer.lectureController,oldOwner);
assert.equal(oldPlayer.index,7);
let activation;
preview.choose=(remember,activate)=>{activation=activate;oldPlayer.lectureController=preview;oldPlayer.index=0;};
oldPlayer.play=(...args)=>{oldPlayer.played=args;};
preview.play();
assert.equal(activation,true);
assert.deepEqual(oldPlayer.played,[0,null]);
console.log('Lecture browsing preserves the active player until explicit playback takes ownership');

// Manual quick-select policies hide an unselected prepared voice, while More
// voices uses the original unfiltered catalog and the current choice stays visible.
const manualChoices=[{key:'hidden',recording_id:installed.id,quick_select:false},
  {key:'pinned',profile:'kokoro',quick_select:true}];
assert.deepEqual(voiceGroups(manualChoices,row,[],installed.pages,'pinned').flatMap(g=>g.choices.map(c=>c.key)),['pinned']);
assert.ok(voiceGroups(manualChoices,row,[],installed.pages,'hidden').some(g=>g.choices.some(c=>c.key==='hidden')));
assert.equal(preferredNarrator([{key:'prepared',recording_complete:true},{key:'default',server_default:true}],{}).key,'prepared');
assert.equal(preferredNarrator([{key:'prepared',recording_complete:true},{key:'default',server_default:true}],{},{remembered:'prepared'}).key,'prepared');
assert.equal(preferredNarrator([primary,readyOther],{},{remembered:'unknown-new-profile'}).key,'other');
assert.equal(preferredNarrator([primary,readyOther],{},{recordingId:'partial'}).key,'preferred');
assert.deepEqual(narratorInventory({...choice,recording_id:sparse.id},{...row,recordings:[sparse]},
  [{...pending,inventory:{states:['missing','missing','ready']}}],['One.','Two.']).states,['ready','missing']);

// Existing audio is ready before a slow or unavailable profile-discovery call.
const immediate=Object.create(LectureAudio.prototype);
let completeDiscovery, opened=false;
Object.assign(immediate,{row,select:{},progress:null,preparedOptions(){this.data={};this.choices=[{key:'prepared',recording_id:installed.id,recording_complete:true}];},
  choose(){opened=true;},initializeOptions(){return new Promise(resolve=>{completeDiscovery=resolve;});}});
await immediate.initialize();
assert.equal(opened,true);
assert.equal(immediate.select.value,'prepared');
completeDiscovery();await immediate.optionsReady;

const {matchesPreparation, audioPreparationCoverage}=await import('../ailectures/static/narration.mjs');
assert.ok(matchesPreparation({profile:'voice-one',profile_revision:'revision-a',voice:'reference-one',speed:1},{profile:'voice-one',profile_revision:'revision-a'}));
assert.equal(matchesPreparation({profile:'voice-one',profile_revision:'revision-b'},{profile:'voice-one',profile_revision:'revision-a'}),false);
assert.ok(matchesPreparation({profile:'legacy',voice:'af_alloy',speed:1},{profile:'legacy',voice:'af_alloy',speed:1}));
assert.equal(matchesPreparation({profile:'legacy',voice:'am_echo',speed:1},{profile:'legacy',voice:'af_alloy',speed:1}),false);
console.log('Collection generation tracks saved recipe revisions and legacy voice settings independently.');

const voice = {profile:'voice-one',profile_revision:'revision-a'};
const recorded = {complete:true,generator:voice,spoken_sha256:'spoken'};
const first = {...row,kind:'audio',recordings:[recorded,recorded]};
const second = {...first,id:'stories:002000',recordings:[recorded]};
const third = {...first,id:'stories:003000',recordings:[
  {...recorded,complete:false},
  {...recorded,generator:{...voice,profile_revision:'revision-b'}},
]};
const fourth = {...first,id:'stories:004000',recordings:[
  {...recorded,spoken_sha256:'earlier'},
]};
const presentation = {...first,id:'stories:005000',kind:'presentation',recordings:[]};
const matchingJob = {...voice,lecture_id:third.id,spoken_sha256:third.spoken_sha256};
const queued = {...matchingJob,id:'current',state:'queued',requested_blocks:null};
const extra = {...queued,id:'additional-blocks',state:'running',requested_blocks:[0]};
const jobHistory = [
  {...matchingJob,lecture_id:first.id,state:'ready'},
  {...matchingJob,lecture_id:second.id,state:'cancelled'},
  {...matchingJob,state:'running',spoken_sha256:'earlier'},
  {...matchingJob,state:'queued',profile_revision:'revision-b'},
];
const lectures = [first,first,second,third,fourth,presentation];
assert.deepEqual(audioPreparationCoverage(lectures,jobHistory,voice),
  {active:[],ready:2,total:4,partial:1,generating:0,missing:[third.id,fourth.id]});
assert.deepEqual(audioPreparationCoverage(lectures,[...jobHistory,extra],voice),
  {active:[extra],ready:2,total:4,partial:1,generating:0,missing:[third.id,fourth.id]});
assert.deepEqual(audioPreparationCoverage(lectures,[...jobHistory,queued,extra],voice),
  {active:[queued,extra],ready:2,total:4,partial:1,generating:1,missing:[fourth.id]});
assert.deepEqual(audioPreparationCoverage(lectures,[]),
  {active:[],ready:3,total:4,partial:0,generating:0,missing:[fourth.id]});
console.log('Bulk preparation counts current recordings and whole jobs by lecture and voice.');

// A metadata-only edit, historical cancellation, and all-rendered but not
// published job must not change the selected voice's published coverage.
const statusRow = {...row, recordings:[{...installed, spoken_sha256:row.spoken_sha256}]};
const running = {...pending, id:'active', revision:'previous-metadata', requested_blocks:null,
  updated_at:1, inventory:{states:['ready','ready'],ready:2,total:2}};
const cancelled = {...running,id:'cancelled',state:'cancelled',updated_at:2,inventory:{states:['missing','missing']}};
const obsolete = {...running,id:'obsolete',spoken_sha256:'earlier',updated_at:3};
const status = narratorInventory(choice,statusRow,[running,cancelled,obsolete],installed.pages);
assert.equal(status.job.id,'active');
assert.deepEqual(status.published,['missing','missing']);
assert.deepEqual(status.states,['ready','ready']);
const {inventoryLabel} = await import('../ailectures/static/lecture-audio.mjs');
assert.match(inventoryLabel(status),/0\/2 published.*Publishing/);
const history = narratorInventory(choice,statusRow,[{...running,state:'ready'}],installed.pages);
assert.deepEqual(history.states,['missing','missing']);
assert.equal(coversBlocks(history.job,[0]),false);
assert.equal(preferredNarrator([{...choice,key:'target'},readyOther],{}, {targetVariant:choice.variant}).key,'target');
const {audioAvailability} = await import('../ailectures/static/audio-status.mjs');
assert.equal(audioAvailability(statusRow),'complete');
assert.equal(audioAvailability({...statusRow,recordings:[{...installed,spoken_sha256:'earlier'}],earlier_audio_release:'previous'}),'stale');
assert.equal(audioAvailability({...statusRow,recordings:[{...installed,_job:true}]}),'missing');
assert.equal(audioAvailability({...statusRow,kind:'presentation'}),'not-applicable');

// Publication updates the inventory but must not reopen an immutable player.
const refreshController = Object.create(LectureAudio.prototype);
const newRecording = {...installed,id:'published-selected',variant:choice.variant,spoken_sha256:row.spoken_sha256};
const newRow = {...statusRow,origin:{release:'published'},recordings:[...statusRow.recordings,newRecording]};
const newChoice = {...choice,key:'target',recording_id:newRecording.id};
const refreshOpened=[]; const playedPublished=[];
Object.assign(refreshController,{row:statusRow,choices:[{...choice,key:'target'}],select:{value:'target'},
  data:{tools_available:false},speed:{value:'1'},jobs:[],pages:installed.pages,active:()=>true,
  player:{open(...args){refreshOpened.push(args);},play(...args){playedPublished.push(args);}},
  voiceOptions(key){this.select.value=key;},render(){}});
globalThis.fetch = async url=>({ok:true,json:async()=>url.includes('/narrators?')?
  {choices:[newChoice],pages:installed.pages,tools_available:false}:newRow});
await refreshController.refreshPublished();
assert.equal(refreshController.row.origin.release,'published');
assert.equal(refreshController.inventory.recording.id,newRecording.id);
assert.equal(refreshOpened.length,0);
await refreshController.require(1,0.25);
assert.equal(refreshOpened.length,1);
assert.deepEqual(playedPublished,[[1,0.25]]);
console.log('Shared freshness, published coverage, active-job precedence and noninterrupting publication refresh passed');

// A repair is an independent request, never ordinary missing-block production.
assert.equal(narratorInventory(choice,row,[{...pending,repair:{blocks:[0]}}],['One.','Two.']).job,undefined);
const locating = Object.create(LectureAudio.prototype);
const currentRecording = {...installed,id:'playing-older-recording'};
Object.assign(locating,{row,choices:[{...choice,key:'selected',recording_id:installed.id}],select:{value:'selected'},
  pages:installed.pages,epoch:0, data:{tools_available:true}, preservePlayback:true,
  player:{row,recording:currentRecording,audio:{paused:true},open(){throw new Error('Locate replaced playback');}},
  onChange(){},render(){}});
locating.choose(false);
assert.equal(locating.player.recording,currentRecording);
console.log('Returning to current text preserves the pinned recording; repair jobs are not playback jobs');
